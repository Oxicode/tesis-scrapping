from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from audiencias.config import Config, FuenteConfig
from audiencias.csv_store import MetadataStore
from audiencias.filtros import VideoPlano
from audiencias.runner import ejecutar, ruta_video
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
    def __init__(self, fallar=(), interrumpir_en=None):
        self.fallar, self.interrumpir_en = set(fallar), interrumpir_en
        self.extracciones, self.descargas = [], []

    def listar_canal(self, fuente, channel_id):
        return VIDEOS.get(fuente, [])

    def extraer_info(self, video_id):
        self.extracciones.append(video_id)
        if video_id in self.fallar:
            raise ErrorYoutube("Video unavailable")
        return INFOS[video_id]

    def descargar(self, video_id, destino_sin_ext):
        if len(self.descargas) + 1 == self.interrumpir_en:
            raise KeyboardInterrupt
        self.descargas.append(video_id)
        mp4 = Path(f"{destino_sin_ext}.mp4")
        mp4.parent.mkdir(parents=True, exist_ok=True)
        mp4.write_bytes(b"x")
        return mp4


@pytest.fixture
def cfg(tmp_path):
    return Config(anios=(2026,), calidad_max=720, pausa_entre_descargas_seg=5, carpeta_salida=tmp_path / "data",
                  fuentes={"TC": FuenteConfig(True, 10, 60, ("Audiencia Pública",), ("Noticiero",)),
                           "PJ": FuenteConfig(True, 10, 60, ("juicio oral",), ())},
                  formato="video", subtitulos_sin_fecha=False)


def correr(cfg, cliente, **kw):
    pausas = []
    r = ejecutar(cfg, cliente, dormir=pausas.append, ahora=lambda: datetime(2026, 12, 2, 10, 0), **kw)
    return r, pausas, MetadataStore(cfg.carpeta_salida / "metadata.csv")


def test_corrida_completa(cfg):
    fake = FakeCliente()
    r, pausas, csv = correr(cfg, fake)
    assert fake.descargas == ["a1", "p2"] and r.descargados == 2 and r.filtrados == 2 and len(csv) == 5
    a1 = csv.get("a1")
    assert (a1["estado"], a1["ruta_archivo"], a1["fecha_audiencia"], a1["organo"]) == (
        "descargado", "videos/TC/2026/2026-11-24_Pleno_a1.mp4", "24/11/2026", "Pleno")
    assert (a1["url"], a1["fecha_descarga"], a1["fecha_publicacion"], a1["descripcion"], a1["duracion_seg"]) == (
        "https://www.youtube.com/watch?v=a1", "02/12/2026 10:00", "24/11/2026", "desc a1", "1800")
    assert csv.get("p2")["ruta_archivo"] == "videos/PJ/2026/2026-10-15_p2.mp4"
    assert csv.get("a2")["motivo"] == "título con keyword excluida: Noticiero"
    assert csv.get("a3")["motivo"] == "duración 309.7 min fuera de [10, 60]"
    assert fake.extracciones == ["a1", "p2"]   # solo se pide metadata de lo que se descarga
    assert pausas == [5]


def test_sin_fecha_queda_marcado_sin_pedir_metadata(cfg):
    fake = FakeCliente()
    r, _, csv = correr(cfg, fake)
    p1 = csv.get("p1")
    assert (p1["estado"], p1["motivo"], p1["fecha_audiencia"], p1["ruta_archivo"]) == (
        "sin_fecha", "sin fecha en el título", "", "")
    assert "p1" not in fake.extracciones and r.sin_fecha == 1


def test_fecha_completada_por_otro_proceso_se_usa(cfg):
    correr(cfg, FakeCliente())
    csv = MetadataStore(cfg.carpeta_salida / "metadata.csv")
    csv.upsert(csv.get("p1") | {"fecha_audiencia": "20/10/2026"})   # lo que haría la otra IA
    csv.guardar()
    fake2 = FakeCliente()
    _, _, csv2 = correr(cfg, fake2)
    p1 = csv2.get("p1")
    assert fake2.descargas == ["p1"]
    assert (p1["estado"], p1["fecha_audiencia"], p1["ruta_archivo"]) == (
        "descargado", "20/10/2026", "videos/PJ/2026/2026-10-20_p1.mp4")


def test_segunda_corrida_no_descarga_ni_duplica(cfg):
    correr(cfg, FakeCliente())
    fake2 = FakeCliente()
    r, _, csv = correr(cfg, fake2)
    assert fake2.descargas == [] and r.descargados == 0 and len(csv) == 5


def test_error_no_detiene_la_corrida(cfg):
    r, _, csv = correr(cfg, FakeCliente(fallar={"a1"}))
    assert (csv.get("a1")["estado"], csv.get("a1")["motivo"]) == ("error", "ErrorYoutube: Video unavailable")
    assert csv.get("p2")["estado"] == "descargado" and r.errores == 1


def test_dry_run_no_escribe_ni_pide_metadata(cfg):
    fake = FakeCliente()
    r, _, _ = correr(cfg, fake, dry_run=True)
    assert [p.video_id for p in r.pendientes] == ["a1", "p2"]
    assert r.horas == 1.0 and r.gb == pytest.approx(0.432)   # 3600 s a 120 KB/s
    assert r.sin_fecha == 1
    assert fake.descargas == [] and fake.extracciones == [] and not cfg.carpeta_salida.exists()


def test_reevalua_filtrados_si_cambia_la_config(cfg):
    correr(cfg, FakeCliente())
    cfg2 = replace(cfg, fuentes={**cfg.fuentes, "TC": replace(cfg.fuentes["TC"], duracion_max_min=400)})
    fake2 = FakeCliente()
    _, _, csv = correr(cfg2, fake2)
    assert fake2.descargas == ["a3"] and len(csv) == 5


def test_interrupcion_conserva_lo_ya_descargado(cfg):
    with pytest.raises(KeyboardInterrupt):
        correr(cfg, FakeCliente(interrumpir_en=2))
    assert MetadataStore(cfg.carpeta_salida / "metadata.csv").get("a1")["estado"] == "descargado"


def test_fuente_unica(cfg):
    _, _, csv = correr(cfg, FakeCliente(), fuente="PJ")
    assert len(csv) == 2 and csv.get("a1") is None


def test_video_en_archive_se_marca_sin_descargar(cfg):
    cfg.carpeta_salida.mkdir(parents=True)
    (cfg.carpeta_salida / "download_archive.txt").write_text("youtube a1\n")
    fake = FakeCliente()
    _, _, csv = correr(cfg, fake)
    assert "a1" not in fake.descargas
    assert (csv.get("a1")["estado"], csv.get("a1")["ruta_archivo"]) == (
        "descargado", "videos/TC/2026/2026-11-24_Pleno_a1.mp4")


def test_ruta_video():
    assert ruta_video(Path("/d"), "TC", date(2026, 11, 24), "Sala Primera", "abc") == \
        Path("/d/videos/TC/2026/2026-11-24_Sala-Primera_abc")
    assert ruta_video(Path("/d"), "PJ", date(2025, 10, 24), "", "xyz") == Path("/d/videos/PJ/2025/2025-10-24_xyz")
