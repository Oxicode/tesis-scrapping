import logging
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from audiencias.config import Config, FuenteConfig
from audiencias.csv_store import MetadataStore
from audiencias.filtros import VideoPlano
from audiencias.runner import ejecutar, nota_subtitulos, ruta_media, unir_motivo
from audiencias.youtube import ErrorYoutube

VIDEOS = {
    "TC": [VideoPlano("TC", "a1", "Audiencia Pública de Pleno, Lima 24 de noviembre de 2026", 1800, "was_live"),
           VideoPlano("TC", "a2", "Noticiero Constitucional 30-11-2026", 1200, None),
           VideoPlano("TC", "a3", "Audiencia Pública de Sala Primera, Lima 01 de diciembre de 2026", 18583, "was_live")],
    "PJ": [VideoPlano("PJ", "p1", "🔴#EnVivo | JUICIO ORAL CONTRA X Y OTROS", 1800, "was_live"),
           VideoPlano("PJ", "p2", "Juicio oral contra Y, Lima 15 de octubre de 2026", 1800, "was_live")],
}
INFOS = {vid: {"upload_date": ud, "description": f"desc {vid}", "duration": dur, "filesize_approx": 500_000_000}
         for vid, ud, dur in [("a1", "20261124", 1800), ("a3", "20261201", 18583),
                              ("p1", "20261020", 1800), ("p2", "20261015", 1800)]}


class FakeCliente:
    def __init__(self, fallar=(), interrumpir_en=None, sin_subs=(), fallar_subs=None, temporales=None):
        self.fallar, self.interrumpir_en = set(fallar), interrumpir_en
        self.sin_subs, self.fallar_subs = set(sin_subs), dict(fallar_subs or {})
        self.temporales = dict(temporales or {})   # {(tipo, clave): veces que YouTube bloquea antes de responder}
        self.extracciones, self.descargas, self.subtitulos = [], [], []

    def _bloquear_si_toca(self, tipo, clave):
        if self.temporales.get((tipo, clave)):
            self.temporales[(tipo, clave)] -= 1
            raise ErrorYoutube("HTTP Error 429", transitorio=True)

    def listar_canal(self, fuente, channel_id):
        self._bloquear_si_toca("lista", fuente)
        return VIDEOS.get(fuente, [])

    def extraer_info(self, video_id):
        self.extracciones.append(video_id)
        if video_id in self.fallar:
            raise ErrorYoutube("Video unavailable")
        return INFOS[video_id]

    def descargar(self, video_id, destino_sin_ext, al_avanzar=None):
        self._bloquear_si_toca("audio", video_id)
        if len(self.descargas) + 1 == self.interrumpir_en:
            raise KeyboardInterrupt
        self.descargas.append(video_id)
        if al_avanzar:
            al_avanzar(1, 1)
        m4a = Path(f"{destino_sin_ext}.m4a")
        m4a.parent.mkdir(parents=True, exist_ok=True)
        m4a.write_bytes(b"x")
        with (destino_sin_ext.parents[3] / "download_archive.txt").open("a") as f:   # como yt-dlp
            f.write(f"youtube {video_id}\n")
        return m4a

    def bajar_subtitulos(self, video_id, destino_sin_ext):
        self.subtitulos.append(video_id)
        self._bloquear_si_toca("subs", video_id)
        if video_id in self.fallar_subs:
            raise self.fallar_subs[video_id]
        if video_id in self.sin_subs:
            return None, INFOS[video_id]
        srt = Path(f"{destino_sin_ext}.es.srt")
        srt.parent.mkdir(parents=True, exist_ok=True)
        srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhola\n")
        return srt, INFOS[video_id]


@pytest.fixture
def cfg(tmp_path):
    return Config(anios=(2026,), calidad_max=720, pausa_entre_descargas_seg=5, carpeta_salida=tmp_path / "data",
                  fuentes={"TC": FuenteConfig(True, 10, 60, ("Audiencia Pública",), ("Noticiero",)),
                           "PJ": FuenteConfig(True, 10, 60, ("juicio oral",), ())},
                  formato="audio", subtitulos_youtube=True)


def correr(cfg, cliente, **kw):
    pausas = []
    r = ejecutar(cfg, cliente, dormir=pausas.append, ahora=lambda: datetime(2026, 12, 2, 10, 0), **kw)
    return r, pausas, MetadataStore(cfg.carpeta_salida / "metadata.csv")


def marcar(cfg, video_id, **cambios):
    """Edita una fila del CSV como lo haría el usuario o la otra IA."""
    csv = MetadataStore(cfg.carpeta_salida / "metadata.csv")
    csv.upsert(csv.get(video_id) | cambios)
    csv.guardar()


def test_corrida_completa(cfg):
    fake = FakeCliente()
    r, pausas, csv = correr(cfg, fake)
    assert fake.descargas == ["a1", "p1", "p2"] and r.descargados == 3 and r.filtrados == 2 and len(csv) == 5
    a1 = csv.get("a1")
    assert (a1["estado"], a1["ruta_archivo"], a1["fecha_audiencia"], a1["organo"]) == (
        "descargado", "audios/TC/2026/2026-11-24_Pleno_a1.m4a", "24/11/2026", "Pleno")
    assert (a1["url"], a1["fecha_descarga"], a1["fecha_publicacion"], a1["descripcion"], a1["duracion_seg"]) == (
        "https://www.youtube.com/watch?v=a1", "02/12/2026 10:00", "24/11/2026", "desc a1", "1800")
    assert csv.get("p2")["ruta_archivo"] == "audios/PJ/2026/2026-10-15_p2.m4a"
    assert csv.get("a2")["motivo"] == "título con keyword excluida: Noticiero"
    assert csv.get("a3")["motivo"] == "duración 309.7 min fuera de [10, 60]"
    assert fake.extracciones == ["a1", "p1", "p2"]   # solo se pide metadata de lo que se descarga
    # bajar a1, subtítulos a1 | bajar p1, bajar p2, subtítulos p1, subtítulos p2: pausa antes de cada request
    # menos el primero
    assert fake.subtitulos == ["a1", "p1", "p2"]
    assert pausas == [5, 5, 5, 5, 5]


def test_formato_video_guarda_mp4_en_videos(cfg):
    class FakeVideo(FakeCliente):
        def descargar(self, video_id, destino_sin_ext, al_avanzar=None):
            mp4 = Path(f"{destino_sin_ext}.mp4")
            mp4.parent.mkdir(parents=True, exist_ok=True)
            mp4.write_bytes(b"x")
            return mp4
    _, _, csv = correr(replace(cfg, formato="video"), FakeVideo())
    assert csv.get("a1")["ruta_archivo"] == "videos/TC/2026/2026-11-24_Pleno_a1.mp4"
    assert csv.get("a1")["ruta_subtitulos"] == "videos/TC/2026/2026-11-24_Pleno_a1.es.srt"


def test_sin_fecha_se_baja_a_su_carpeta(cfg):
    fake = FakeCliente()
    r, _, csv = correr(replace(cfg, subtitulos_youtube=False), fake)
    p1 = csv.get("p1")
    assert "p1" in fake.descargas and "p1" in fake.extracciones
    assert (cfg.carpeta_salida / "audios/PJ/sin_fecha/p1.m4a").exists()
    assert (p1["estado"], p1["motivo"], p1["fecha_audiencia"], p1["ruta_archivo"]) == (
        "sin_fecha", "sin fecha en el título", "", "audios/PJ/sin_fecha/p1.m4a")
    assert (p1["fecha_descarga"], p1["fecha_publicacion"], p1["descripcion"]) == (
        "02/12/2026 10:00", "20/10/2026", "desc p1")
    assert r.sin_fecha == 1 and r.descargados == 3


def test_sin_fecha_ya_bajado_no_se_vuelve_a_bajar(cfg):
    correr(cfg, FakeCliente())
    fake2 = FakeCliente()
    r, _, csv = correr(cfg, fake2)
    p1 = csv.get("p1")
    assert fake2.descargas == [] and fake2.extracciones == [] and r.sin_fecha == 1
    assert (p1["estado"], p1["ruta_archivo"], p1["fecha_descarga"], p1["fecha_publicacion"]) == (
        "sin_fecha", "audios/PJ/sin_fecha/p1.m4a", "02/12/2026 10:00", "20/10/2026")


def test_sin_fecha_en_archive_sin_archivo_no_se_intenta(cfg):
    # yt-dlp saltaría la descarga por el archive y el video quedaría como error en cada corrida.
    cfg.carpeta_salida.mkdir(parents=True)
    (cfg.carpeta_salida / "download_archive.txt").write_text("youtube p1\n")
    fake = FakeCliente()
    r, _, csv = correr(cfg, fake)
    assert "p1" not in fake.descargas and "p1" not in fake.subtitulos and r.errores == 0
    assert (csv.get("p1")["estado"], csv.get("p1")["ruta_archivo"]) == ("sin_fecha", "")


def test_sin_fecha_con_subtitulos_pide_el_srt_junto_al_audio(cfg):
    fake = FakeCliente()
    _, _, csv = correr(cfg, fake)
    assert "p1" in fake.subtitulos and csv.get("p1")["ruta_subtitulos"] == "audios/PJ/sin_fecha/p1.es.srt"
    assert not (cfg.carpeta_salida / "subtitulos_sin_fecha").exists()


def test_sin_fecha_que_recibe_fecha_se_mueve_sin_rebajar(cfg):
    correr(cfg, FakeCliente())
    (cfg.carpeta_salida / "audios/PJ/sin_fecha/p1.info.json").write_text("{}")
    marcar(cfg, "p1", fecha_audiencia="20/10/2026")   # lo que haría la otra IA o Whisper
    fake2 = FakeCliente()
    _, _, csv2 = correr(cfg, fake2)
    p1 = csv2.get("p1")
    assert fake2.descargas == [] and fake2.subtitulos == []
    assert (p1["estado"], p1["fecha_audiencia"], p1["ruta_archivo"], p1["ruta_subtitulos"], p1["fecha_descarga"]) == (
        "descargado", "20/10/2026", "audios/PJ/2026/2026-10-20_p1.m4a", "audios/PJ/2026/2026-10-20_p1.es.srt",
        "02/12/2026 10:00")
    movidos = sorted(f.name for f in (cfg.carpeta_salida / "audios/PJ/2026").glob("2026-10-20_p1*"))
    assert movidos == ["2026-10-20_p1.es.srt", "2026-10-20_p1.info.json", "2026-10-20_p1.m4a"]
    assert list((cfg.carpeta_salida / "audios/PJ/sin_fecha").glob("p1*")) == []


def test_dry_run_no_mueve_el_audio_sin_fecha(cfg):
    correr(cfg, FakeCliente())
    marcar(cfg, "p1", fecha_audiencia="20/10/2026")
    correr(cfg, FakeCliente(), dry_run=True)
    sin_fecha = cfg.carpeta_salida / "audios/PJ/sin_fecha"
    assert sorted(f.name for f in sin_fecha.glob("p1*")) == ["p1.es.srt", "p1.m4a"]
    assert list((cfg.carpeta_salida / "audios/PJ/2026").glob("*p1*")) == []
    _, _, csv = correr(cfg, FakeCliente())   # la corrida real sí lo mueve, sin perder datos
    p1 = csv.get("p1")
    assert (p1["estado"], p1["ruta_archivo"], p1["ruta_subtitulos"], p1["fecha_descarga"]) == (
        "descargado", "audios/PJ/2026/2026-10-20_p1.m4a", "audios/PJ/2026/2026-10-20_p1.es.srt", "02/12/2026 10:00")


def test_mover_que_falla_no_corta_la_corrida(cfg, monkeypatch, caplog):
    correr(cfg, FakeCliente())
    marcar(cfg, "p1", fecha_audiencia="20/10/2026")
    rename = Path.rename

    def rename_bloqueado(self, destino):
        if self.suffix == ".m4a":
            raise PermissionError("el archivo está abierto en Windows")
        return rename(self, destino)
    monkeypatch.setattr(Path, "rename", rename_bloqueado)
    with caplog.at_level(logging.WARNING, logger="audiencias.runner"):
        r, _, csv = correr(cfg, FakeCliente())
    p1 = csv.get("p1")
    assert (p1["estado"], p1["ruta_archivo"], p1["ruta_subtitulos"]) == (
        "sin_fecha", "audios/PJ/sin_fecha/p1.m4a", "audios/PJ/sin_fecha/p1.es.srt")
    assert p1["motivo"] == "no se pudo mover a la carpeta con fecha: PermissionError: el archivo está abierto en Windows"
    assert sorted(f.name for f in (cfg.carpeta_salida / "audios/PJ/sin_fecha").glob("p1*")) == ["p1.es.srt", "p1.m4a"]
    assert r.errores == 1 and any("✗ p1: no se pudo mover" in m.getMessage() for m in caplog.records)
    monkeypatch.setattr(Path, "rename", rename)
    _, _, csv = correr(cfg, FakeCliente())
    assert (csv.get("p1")["estado"], csv.get("p1")["ruta_subtitulos"]) == (
        "descargado", "audios/PJ/2026/2026-10-20_p1.es.srt")


def test_mover_no_pisa_archivos_que_ya_existen(cfg):
    correr(cfg, FakeCliente())
    (cfg.carpeta_salida / "audios/PJ/sin_fecha/p1.info.json").write_text("nuevo")
    fechada = cfg.carpeta_salida / "audios/PJ/2026"
    fechada.mkdir(parents=True, exist_ok=True)
    (fechada / "2026-10-20_p1.info.json").write_text("viejo")
    marcar(cfg, "p1", fecha_audiencia="20/10/2026")
    _, _, csv = correr(cfg, FakeCliente())
    assert csv.get("p1")["ruta_archivo"] == "audios/PJ/2026/2026-10-20_p1.m4a"
    assert (fechada / "2026-10-20_p1.info.json").read_text() == "viejo"
    assert (cfg.carpeta_salida / "audios/PJ/sin_fecha/p1.info.json").read_text() == "nuevo"


def test_sin_fecha_que_recibe_fecha_de_otro_anio_queda_filtrado_con_su_audio(cfg):
    correr(cfg, FakeCliente())
    marcar(cfg, "p1", fecha_audiencia="20/10/2019")
    fake2 = FakeCliente()
    _, _, csv2 = correr(cfg, fake2)
    p1 = csv2.get("p1")
    assert fake2.descargas == []
    assert (p1["estado"], p1["motivo"], p1["ruta_archivo"], p1["fecha_descarga"]) == (
        "filtrado", "año 2019 no está en anios", "audios/PJ/sin_fecha/p1.m4a", "02/12/2026 10:00")
    assert (cfg.carpeta_salida / "audios/PJ/sin_fecha/p1.m4a").exists()


def test_subtitulos_de_audio_y_de_sin_fecha(cfg):
    r, _, csv = correr(cfg, FakeCliente())
    a1, p1 = csv.get("a1"), csv.get("p1")
    assert (a1["subtitulos"], a1["ruta_subtitulos"]) == ("descargado", "audios/TC/2026/2026-11-24_Pleno_a1.es.srt")
    assert (p1["estado"], p1["subtitulos"], p1["ruta_subtitulos"], p1["motivo"]) == (
        "sin_fecha", "descargado", "audios/PJ/sin_fecha/p1.es.srt", "sin fecha en el título")
    assert (p1["fecha_publicacion"], p1["descripcion"], p1["fecha_audiencia"]) == ("20/10/2026", "desc p1", "")
    assert r.subtitulos == 3


def test_sin_subtitulos_youtube_no_pide_ninguno(cfg):
    fake = FakeCliente()
    r, _, csv = correr(replace(cfg, subtitulos_youtube=False), fake)
    assert fake.subtitulos == [] and r.subtitulos == 0
    assert (csv.get("a1")["subtitulos"], csv.get("p1")["subtitulos"]) == ("", "")


def test_sin_subtitulos_youtube_cada_audio_es_un_paso(cfg):
    p = FakeProgreso()
    ejecutar(replace(cfg, subtitulos_youtube=False), FakeCliente(fallar={"a1"}), dormir=lambda s: None, progreso=p)
    assert sin_estados(p.eventos)[:4] == [("listando", "TC"), ("fuente", "TC", 1), ("avanzar", 1), ("fin", "TC")]


def test_segunda_corrida_no_repide_subtitulos(cfg):
    correr(cfg, FakeCliente())
    fake2 = FakeCliente()
    correr(cfg, fake2)
    assert fake2.subtitulos == []


def test_no_disponible_no_se_reintenta_y_conserva_la_nota(cfg):
    correr(cfg, FakeCliente(sin_subs={"p1"}))
    fake2 = FakeCliente()
    _, _, csv = correr(cfg, fake2)
    assert "p1" not in fake2.subtitulos
    assert (csv.get("p1")["subtitulos"], csv.get("p1")["motivo"]) == (
        "no_disponible", "sin fecha en el título | subtítulos: sin subtítulos en español")


def test_borrar_la_celda_fuerza_reintento(cfg):
    correr(cfg, FakeCliente(sin_subs={"p1"}))
    marcar(cfg, "p1", subtitulos="")
    fake2 = FakeCliente()
    _, _, csv = correr(cfg, fake2)
    assert "p1" in fake2.subtitulos
    assert (csv.get("p1")["subtitulos"], csv.get("p1")["motivo"]) == ("descargado", "sin fecha en el título")


def test_error_transitorio_se_reintenta_y_no_pierde_el_audio(cfg):
    r, _, csv = correr(cfg, FakeCliente(
        fallar_subs={"a1": ErrorYoutube("HTTP Error 429: Too Many Requests", transitorio=True)}))
    a1 = csv.get("a1")
    assert (a1["estado"], a1["ruta_archivo"], a1["subtitulos"]) == (
        "descargado", "audios/TC/2026/2026-11-24_Pleno_a1.m4a", "error")
    assert a1["motivo"] == "subtítulos: ErrorYoutube: HTTP Error 429: Too Many Requests" and r.errores == 1
    fake2 = FakeCliente()
    _, _, csv2 = correr(cfg, fake2)
    assert fake2.descargas == [] and "a1" in fake2.subtitulos
    assert (csv2.get("a1")["subtitulos"], csv2.get("a1")["motivo"]) == ("descargado", "")


def test_error_inesperado_cuenta_como_error(cfg):
    r, _, csv = correr(cfg, FakeCliente(fallar_subs={"p1": OSError("disco lleno")}))
    assert (csv.get("p1")["subtitulos"], csv.get("p1")["motivo"]) == (
        "error", "sin fecha en el título | subtítulos: OSError: disco lleno")
    assert r.errores == 1


def test_error_permanente_queda_no_disponible(cfg):
    r, _, csv = correr(cfg, FakeCliente(fallar_subs={"p1": ErrorYoutube("Private video", transitorio=False)}))
    assert csv.get("p1")["subtitulos"] == "no_disponible" and r.errores == 0


def test_srt_borrado_se_vuelve_a_pedir(cfg):
    correr(cfg, FakeCliente())
    (cfg.carpeta_salida / "audios/TC/2026/2026-11-24_Pleno_a1.es.srt").unlink()
    fake2 = FakeCliente()
    correr(cfg, fake2)
    assert fake2.subtitulos == ["a1"] and fake2.descargas == []


def test_srt_se_pide_junto_a_un_mp4_viejo(cfg):
    cfg.carpeta_salida.mkdir(parents=True)
    csv = MetadataStore(cfg.carpeta_salida / "metadata.csv")
    csv.upsert({"fuente": "TC", "video_id": "a1", "estado": "descargado",
                "ruta_archivo": "videos/TC/2026/2026-11-24_Pleno_a1.mp4"})
    csv.guardar()
    fake = FakeCliente()
    _, _, csv2 = correr(cfg, fake)
    assert "a1" in fake.subtitulos and "a1" not in fake.descargas
    assert csv2.get("a1")["ruta_subtitulos"] == "videos/TC/2026/2026-11-24_Pleno_a1.es.srt"


def test_segunda_corrida_no_descarga_ni_duplica(cfg):
    correr(cfg, FakeCliente())
    fake2 = FakeCliente()
    r, _, csv = correr(cfg, fake2)
    assert fake2.descargas == [] and r.descargados == 0 and len(csv) == 5


def test_error_no_detiene_la_corrida(cfg):
    fake = FakeCliente(fallar={"a1"})
    r, _, csv = correr(cfg, fake)
    assert (csv.get("a1")["estado"], csv.get("a1")["motivo"]) == ("error", "ErrorYoutube: Video unavailable")
    assert csv.get("p2")["estado"] == "descargado" and r.errores == 1
    assert "a1" not in fake.subtitulos


def test_dry_run_no_escribe_ni_pide_metadata(cfg):
    fake = FakeCliente()
    r, _, _ = correr(cfg, fake, dry_run=True)
    assert [(p.video_id, p.fecha) for p in r.pendientes] == [
        ("a1", date(2026, 11, 24)), ("p1", None), ("p2", date(2026, 10, 15))]
    assert r.horas == 1.5 and r.gb == pytest.approx(0.0864)   # 5400 s de audio a 16 000 B/s
    assert r.sin_fecha == 1 and r.subtitulos_pendientes == 3
    assert fake.descargas == [] and fake.extracciones == [] and fake.subtitulos == []
    assert not cfg.carpeta_salida.exists()


def test_reevalua_filtrados_si_cambia_la_config(cfg):
    correr(cfg, FakeCliente())
    cfg2 = replace(cfg, fuentes={**cfg.fuentes, "TC": replace(cfg.fuentes["TC"], duracion_max_min=400)})
    fake2 = FakeCliente()
    _, _, csv = correr(cfg2, fake2)
    assert fake2.descargas == ["a3"] and len(csv) == 5


def test_interrupcion_conserva_lo_ya_descargado(cfg):
    with pytest.raises(KeyboardInterrupt):
        correr(cfg, FakeCliente(interrumpir_en=2))
    a1 = MetadataStore(cfg.carpeta_salida / "metadata.csv").get("a1")
    assert (a1["estado"], a1["subtitulos"]) == ("descargado", "descargado")


def test_fuente_unica(cfg):
    _, _, csv = correr(cfg, FakeCliente(), fuente="PJ")
    assert len(csv) == 2 and csv.get("a1") is None


def test_video_en_archive_se_marca_sin_descargar(cfg):
    cfg.carpeta_salida.mkdir(parents=True)
    (cfg.carpeta_salida / "download_archive.txt").write_text("youtube a1\n")
    fake = FakeCliente()
    _, _, csv = correr(cfg, fake)
    assert "a1" not in fake.descargas and "a1" in fake.subtitulos
    assert (csv.get("a1")["estado"], csv.get("a1")["ruta_archivo"], csv.get("a1")["ruta_subtitulos"]) == (
        "descargado", "audios/TC/2026/2026-11-24_Pleno_a1.m4a", "audios/TC/2026/2026-11-24_Pleno_a1.es.srt")


def test_ruta_media():
    assert ruta_media(Path("/d"), "audio", "TC", date(2026, 11, 24), "Sala Primera", "abc") == \
        Path("/d/audios/TC/2026/2026-11-24_Sala-Primera_abc")
    assert ruta_media(Path("/d"), "video", "PJ", date(2025, 10, 24), "", "xyz") == Path("/d/videos/PJ/2025/2025-10-24_xyz")


@pytest.mark.parametrize("motivo,nota,esperado", [
    ("sin fecha en el título", "subtítulos: x", "sin fecha en el título | subtítulos: x"),
    ("", "subtítulos: x", "subtítulos: x"),
    ("a | subtítulos: viejo", "subtítulos: nuevo", "a | subtítulos: nuevo"),
    ("a | subtítulos: viejo", "", "a"),
    ("subtítulos: viejo", "", ""),
    ("a", "", "a"),
])
def test_unir_motivo(motivo, nota, esperado):
    assert unir_motivo(motivo, nota) == esperado


def test_nota_subtitulos():
    assert nota_subtitulos("a | subtítulos: x") == "subtítulos: x"
    assert nota_subtitulos("subtítulos: x") == "subtítulos: x"
    assert nota_subtitulos("a") == ""


class FakeProgreso:
    def __init__(self):
        self.eventos = []

    @contextmanager
    def listando(self, fuente):
        self.eventos.append(("listando", fuente))
        yield

    @contextmanager
    def fuente(self, fuente, total):
        self.eventos.append(("fuente", fuente, total))
        yield
        self.eventos.append(("fin", fuente))

    def avanzar(self, pasos=1):
        self.eventos.append(("avanzar", pasos))

    def estado(self, texto):
        if texto:
            self.eventos.append(("estado", texto))

    @contextmanager
    def archivo(self, nombre):
        self.eventos.append(("archivo", nombre))
        yield lambda b, t: self.eventos.append(("bytes", b, t))


def sin_estados(eventos):
    return [e for e in eventos if e[0] != "estado"]


def test_progreso_de_una_corrida(cfg):
    p = FakeProgreso()
    ejecutar(cfg, FakeCliente(), dormir=lambda s: None, progreso=p)
    assert sin_estados(p.eventos) == [
        ("listando", "TC"), ("fuente", "TC", 2), ("archivo", "2026-11-24_Pleno_a1.m4a"), ("bytes", 1, 1),
        ("avanzar", 1), ("avanzar", 1), ("fin", "TC"),
        ("listando", "PJ"), ("fuente", "PJ", 4), ("archivo", "p1.m4a"), ("bytes", 1, 1), ("avanzar", 1),
        ("archivo", "2026-10-15_p2.m4a"), ("bytes", 1, 1), ("avanzar", 1), ("avanzar", 1), ("avanzar", 1),
        ("fin", "PJ")]
    assert ("estado", "esperando 5 s") in p.eventos and ("estado", "subtítulos p1") in p.eventos


def test_descarga_fallida_avanza_dos(cfg):
    p = FakeProgreso()
    ejecutar(cfg, FakeCliente(fallar={"a1"}), dormir=lambda s: None, progreso=p)
    assert sin_estados(p.eventos)[:4] == [("listando", "TC"), ("fuente", "TC", 2), ("avanzar", 2), ("fin", "TC")]


def test_sin_tareas_no_abre_barra(cfg):
    correr(cfg, FakeCliente())
    p = FakeProgreso()
    ejecutar(cfg, FakeCliente(), dormir=lambda s: None, progreso=p)
    assert p.eventos == [("listando", "TC"), ("listando", "PJ")]


def test_dry_run_solo_lista(cfg):
    p = FakeProgreso()
    ejecutar(cfg, FakeCliente(), dry_run=True, progreso=p)
    assert p.eventos == [("listando", "TC"), ("listando", "PJ")]


def test_mensajes(cfg, caplog):
    with caplog.at_level(logging.INFO, logger="audiencias.runner"):
        correr(cfg, FakeCliente(sin_subs={"p1"}, fallar_subs={"p2": ErrorYoutube("HTTP Error 429", transitorio=True)}))
    msgs = [r.getMessage() for r in caplog.records]
    assert "TC: 3 videos → 1 para bajar (0 sin fecha) · 2 filtrados · 0 ya bajados" in msgs
    assert "PJ: 2 videos → 2 para bajar (1 sin fecha) · 0 filtrados · 0 ya bajados" in msgs
    assert "✓ audio p1.m4a (0.0 MB)" in msgs
    assert "✓ audio 2026-11-24_Pleno_a1.m4a (0.0 MB)" in msgs and "✓ srt 2026-11-24_Pleno_a1.es.srt" in msgs
    assert "– srt p1: sin subtítulos en español" in msgs and "✗ srt p2: ErrorYoutube: HTTP Error 429" in msgs


def test_mensaje_ya_bajados(cfg, caplog):
    correr(cfg, FakeCliente())
    with caplog.at_level(logging.INFO, logger="audiencias.runner"):
        correr(cfg, FakeCliente())
    assert "PJ: 2 videos → 0 para bajar (0 sin fecha) · 0 filtrados · 2 ya bajados" in [r.getMessage() for r in caplog.records]


def test_mensaje_de_audio_fallido(cfg, caplog):
    with caplog.at_level(logging.INFO, logger="audiencias.runner"):
        correr(cfg, FakeCliente(fallar={"a1"}))
    assert "✗ audio a1: ErrorYoutube: Video unavailable" in [r.getMessage() for r in caplog.records]


def esperas(pausas):
    """Las esperas por bloqueo, sin la pausa normal entre requests (5 s en el fixture)."""
    return [p for p in pausas if p != 5]


BLOQUEO = ErrorYoutube("HTTP Error 429", transitorio=True)


def test_bloqueo_espera_y_reintenta_el_mismo_video(cfg):
    fake = FakeCliente(temporales={("subs", "a1"): 2})
    r, pausas, csv = correr(cfg, fake)
    assert esperas(pausas) == [120, 300] and fake.subtitulos.count("a1") == 3
    assert csv.get("a1")["subtitulos"] == "descargado" and r.errores == 0 and r.bloqueos == 2


def test_subtitulos_bloqueados_quedan_para_la_proxima_corrida(cfg):
    fake = FakeCliente(fallar_subs={"p1": BLOQUEO, "p2": BLOQUEO})
    r, pausas, csv = correr(cfg, fake)
    # p1 agota sus 4 reintentos; YouTube sigue bloqueando los subtítulos y p2 ya no se pide.
    assert esperas(pausas) == [120, 300, 900, 1800]
    assert fake.subtitulos.count("p1") == 5 and "p2" not in fake.subtitulos
    assert (csv.get("p1")["subtitulos"], csv.get("p2")["subtitulos"]) == ("error", "")
    assert csv.get("p2")["estado"] == "descargado" and r.errores == 1 and r.bloqueos == 4
    fake2 = FakeCliente()
    _, _, csv2 = correr(cfg, fake2)
    assert fake2.descargas == [] and {"p1", "p2"} <= set(fake2.subtitulos)
    assert csv2.get("p2")["subtitulos"] == "descargado"


def test_subtitulos_bloqueados_no_frenan_el_audio_de_otra_fuente(cfg):
    p, pausas, fake = FakeProgreso(), [], FakeCliente(fallar_subs={"a1": BLOQUEO})
    ejecutar(cfg, fake, dormir=pausas.append, ahora=lambda: datetime(2026, 12, 2, 10, 0), progreso=p)
    assert esperas(pausas) == [120, 300, 900, 1800]
    assert fake.descargas == ["a1", "p1", "p2"] and fake.subtitulos == ["a1"] * 5
    pj = p.eventos[p.eventos.index(("fuente", "PJ", 4)):]
    assert sum(e[1] for e in pj if e[0] == "avanzar") == 4 and pj[-1] == ("fin", "PJ")


def test_la_espera_sigue_en_el_nivel_alcanzado(cfg):
    _, pausas, _ = correr(cfg, FakeCliente(fallar_subs={"a1": BLOQUEO}, temporales={("lista", "PJ"): 1}))
    assert esperas(pausas) == [120, 300, 900, 1800, 1800]


def test_exito_reinicia_la_espera(cfg):
    _, pausas, _ = correr(cfg, FakeCliente(temporales={("subs", "p1"): 1, ("subs", "p2"): 1}))
    assert esperas(pausas) == [120, 120]


def test_bloqueo_en_descarga_reintenta(cfg):
    p, pausas, fake = FakeProgreso(), [], FakeCliente(temporales={("audio", "a1"): 1})
    r = ejecutar(cfg, fake, dormir=pausas.append, ahora=lambda: datetime(2026, 12, 2, 10, 0), progreso=p)
    assert esperas(pausas) == [120] and fake.descargas.count("a1") == 1 and r.errores == 0
    assert p.eventos.count(("archivo", "2026-11-24_Pleno_a1.m4a")) == 1
    assert MetadataStore(cfg.carpeta_salida / "metadata.csv").get("a1")["estado"] == "descargado"


def test_listado_bloqueado_reintenta(cfg):
    fake = FakeCliente(temporales={("lista", "TC"): 1})
    r, pausas, _ = correr(cfg, fake)
    assert esperas(pausas) == [120] and "a1" in fake.descargas and r.errores == 0


def test_error_permanente_no_espera(cfg):
    r, pausas, _ = correr(cfg, FakeCliente(fallar={"a1"}))
    assert esperas(pausas) == [] and r.bloqueos == 0 and r.errores == 1


def test_mensaje_de_bloqueo(cfg, caplog):
    p = FakeProgreso()
    with caplog.at_level(logging.INFO, logger="audiencias.runner"):
        ejecutar(cfg, FakeCliente(temporales={("subs", "a1"): 1, ("lista", "PJ"): 1}), dormir=lambda s: None,
                 ahora=lambda: datetime(2026, 12, 2, 10, 0), progreso=p)
    avisos = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert "⏸ srt a1: ErrorYoutube: HTTP Error 429 → reintento 1/4 a las 10:02" in avisos
    assert "⏸ lista PJ: ErrorYoutube: HTTP Error 429 → reintento 1/4 a las 10:02" in avisos
    assert ("estado", "YouTube bloqueó: reintento a las 10:02") in p.eventos
