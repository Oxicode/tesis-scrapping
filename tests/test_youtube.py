import logging
from pathlib import Path

import pytest
from yt_dlp.utils import DownloadError

from audiencias import youtube
from audiencias.filtros import VideoPlano
from audiencias.youtube import (ErrorYoutube, YoutubeCliente, es_transitorio, leer_archive, opciones_base,
                                opciones_formato, tamano_estimado)

def test_opciones_base_fuerzan_espanol_y_node():
    o = opciones_base()
    assert o["extractor_args"]["youtube"]["lang"] == ["es"]
    assert "node" in o["js_runtimes"]
    assert "format" not in o and "merge_output_format" not in o

def test_opciones_formato():
    v = opciones_formato("video", 720)
    assert v["merge_output_format"] == "mp4"
    assert v["format"] == ("bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]"
                           "/bv*[height<=720]+ba/b[height<=720]")
    a = opciones_formato("audio", 720)
    assert a["format"] == "ba[ext=m4a]/ba"
    assert a["postprocessors"] == [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]
    assert "merge_output_format" not in a

def cliente_con(monkeypatch, tmp_path, tabs):
    c = YoutubeCliente("audio", 720, tmp_path / "a.txt")
    urls = []
    def fake(url):
        urls.append(url)
        r = tabs[url.rsplit("/", 1)[1]]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(c, "_extraer_flat", fake)
    return c, urls

def test_listar_canal_deduplica_y_mapea(monkeypatch, tmp_path):
    tabs = {"streams": {"entries": [{"id": "x", "title": "A", "duration": 100, "live_status": "was_live"}, None]},
            "videos": {"entries": [{"id": "x", "title": "A", "duration": 100},
                                   {"id": "z", "title": "A", "duration": 90}]}}   # mismo título, otro id: se conserva
    c, urls = cliente_con(monkeypatch, tmp_path, tabs)
    r = c.listar_canal("TC", "UCabc")
    assert urls == ["https://www.youtube.com/channel/UCabc/streams", "https://www.youtube.com/channel/UCabc/videos"]
    assert r == [VideoPlano("TC", "x", "A", 100, "was_live"), VideoPlano("TC", "z", "A", 90, None)]

def test_listar_canal_si_falla_una_pestana_sigue(monkeypatch, tmp_path):
    tabs = {"streams": ErrorYoutube("This channel does not have a streams tab"),
            "videos": {"entries": [{"id": "y", "title": "B", "duration": None}]}}
    c, _ = cliente_con(monkeypatch, tmp_path, tabs)
    assert [x.video_id for x in c.listar_canal("PJ", "UCabc")] == ["y"]

def test_listar_canal_si_fallan_ambas_lanza(monkeypatch, tmp_path):
    c, _ = cliente_con(monkeypatch, tmp_path, {"streams": ErrorYoutube("x"), "videos": ErrorYoutube("y")})
    with pytest.raises(ErrorYoutube) as e:
        c.listar_canal("PJ", "UCabc")
    assert e.value.transitorio is False

def test_listar_canal_bloqueado_es_transitorio(monkeypatch, tmp_path):
    bloqueo = ErrorYoutube("HTTP Error 429", transitorio=True)
    c, _ = cliente_con(monkeypatch, tmp_path, {"streams": ErrorYoutube("x"), "videos": bloqueo})
    with pytest.raises(ErrorYoutube) as e:
        c.listar_canal("PJ", "UCabc")
    assert e.value.transitorio is True

def test_leer_archive(tmp_path):
    (tmp_path / "a.txt").write_text("youtube abc\nyoutube def\n")
    assert leer_archive(tmp_path / "a.txt") == {"abc", "def"}
    assert leer_archive(tmp_path / "no.txt") == set()

def test_tamano_estimado():
    assert tamano_estimado({"filesize_approx": 10}, "video") == 10
    assert tamano_estimado({"requested_formats": [{"filesize": 3}, {"filesize_approx": 4}]}, "video") == 7

def test_tamano_estimado_por_formato():
    assert tamano_estimado({"duration": 10}, "audio") == 160_000
    assert tamano_estimado({"duration": 10}, "video") == 1_200_000

@pytest.mark.parametrize("msg,esperado", [
    ("HTTP Error 429: Too Many Requests", True),
    ("HTTP Error 503: Service Unavailable", True),
    ("Sign in to confirm you’re not a bot. Use --cookies", True),
    ("The read operation timed out", True),
    ("[Errno 104] Connection reset by peer", True),
    ("[Errno -3] Temporary failure in name resolution", True),
    ("This content isn't available, try again later. The current session has been rate-limited by YouTube", True),
    ("All player responses are invalid. Your IP is likely being blocked by Youtube", True),
    ("Failed to extract any player response; please report this issue", True),
    ("Private video. Sign in if you've been granted access to this video", False),
    ("Video unavailable", False),
    ("Join this channel to get access to members-only content", False),
    ("Sign in to confirm your age. This video may be inappropriate for some users.", False),
])
def test_es_transitorio(msg, esperado):
    assert es_transitorio(msg) is esperado

def test_error_youtube_str_es_solo_el_mensaje():
    e = ErrorYoutube("HTTP Error 429", transitorio=True)
    assert str(e) == "HTTP Error 429" and e.transitorio is True
    assert ErrorYoutube("x").transitorio is False

class _FakeYDL:
    def __init__(self, escribe, info, error, hooks=()):
        self.escribe, self.info, self.error, self.opciones = escribe, info, error, None
        self.hooks = list(hooks)

    def __call__(self, opciones):
        self.opciones = opciones
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        if self.error:
            raise self.error
        base = self.opciones["outtmpl"]["default"].replace(".%(ext)s", "")
        for sufijo in self.escribe:
            Path(base + sufijo).write_bytes(b"x")
        for estado in self.hooks:
            for hook in self.opciones.get("progress_hooks", []):
                hook(estado)
        return self.info

    def sanitize_info(self, info):
        return info

def instalar_fake(monkeypatch, escribe=(), info=None, error=None, hooks=()):
    fake = _FakeYDL(escribe, info or {}, error, hooks)
    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", fake)
    return fake

def test_bajar_subtitulos_opciones_y_ruta(monkeypatch, tmp_path):
    fake = instalar_fake(monkeypatch, escribe=[".es.srt"], info={"upload_date": "20261020", "description": "d"})
    ruta, info = YoutubeCliente("audio", 720, tmp_path / "a.txt").bajar_subtitulos("p1", tmp_path / "s" / "p1")
    assert ruta == tmp_path / "s" / "p1.es.srt" and info["upload_date"] == "20261020"
    o = fake.opciones
    assert (o["skip_download"], o["writesubtitles"], o["writeautomaticsub"]) == (True, True, True)
    assert o["subtitleslangs"] == ["es"] and o["subtitlesformat"] == "srt/best"
    assert o["outtmpl"] == {"default": f"{tmp_path / 's' / 'p1'}.%(ext)s"}
    assert "postprocessors" not in o and "download_archive" not in o
    # Con ignore_no_formats_error un bloqueo "not a bot" sería solo un warning y el video quedaría
    # no_disponible para siempre; sin él llega como excepción y se reintenta.
    assert "ignore_no_formats_error" not in o
    assert o["extractor_args"]["youtube"]["lang"] == ["es"]

def test_bajar_subtitulos_sin_subtitulos_devuelve_none(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, escribe=[], info={})
    assert YoutubeCliente("audio", 720, tmp_path / "a.txt").bajar_subtitulos("p1", tmp_path / "p1")[0] is None

def test_bajar_subtitulos_error_transitorio(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, error=DownloadError(
        "Unable to download video subtitles for 'es': HTTP Error 429: Too Many Requests"))
    with pytest.raises(ErrorYoutube) as e:
        YoutubeCliente("audio", 720, tmp_path / "a.txt").bajar_subtitulos("p1", tmp_path / "p1")
    assert e.value.transitorio is True

def test_envolver_quita_colores_y_prefijo(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, error=DownloadError(
        "\x1b[0;31mERROR:\x1b[0m Unable to download video subtitles for 'es': HTTP Error 429: Too Many Requests"))
    with pytest.raises(ErrorYoutube) as e:
        YoutubeCliente("audio", 720, tmp_path / "a.txt").bajar_subtitulos("p1", tmp_path / "p1")
    assert str(e.value) == "Unable to download video subtitles for 'es': HTTP Error 429: Too Many Requests"
    assert e.value.transitorio is True

def test_logger_ytdlp_quita_colores(caplog):
    with caplog.at_level(logging.WARNING, logger="audiencias.youtube"):
        youtube._LoggerYtdlp().warning("\x1b[0;33mWARNING:\x1b[0m algo raro")
    assert [r.getMessage() for r in caplog.records] == ["algo raro"]

def test_descargar_audio_devuelve_m4a(monkeypatch, tmp_path):
    fake = instalar_fake(monkeypatch, escribe=[".m4a"], info={})
    assert YoutubeCliente("audio", 720, tmp_path / "a.txt").descargar("a1", tmp_path / "a1") == tmp_path / "a1.m4a"
    assert fake.opciones["format"] == "ba[ext=m4a]/ba" and fake.opciones["writeinfojson"] is True
    assert "writesubtitles" not in fake.opciones   # los subtítulos van aparte: si fallan no se pierde el audio

def test_descargar_video_devuelve_mp4(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, escribe=[".mp4"], info={})
    assert YoutubeCliente("video", 720, tmp_path / "a.txt").descargar("a1", tmp_path / "a1") == tmp_path / "a1.mp4"

def test_descargar_sin_archivo_final_lanza(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, escribe=[".webm"], info={})
    with pytest.raises(ErrorYoutube, match="m4a"):
        YoutubeCliente("audio", 720, tmp_path / "a.txt").descargar("a1", tmp_path / "a1")

def test_descargar_reporta_bytes(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, escribe=[".m4a"], hooks=[
        {"status": "downloading", "downloaded_bytes": 5, "total_bytes": 10},
        {"status": "downloading", "downloaded_bytes": 6, "total_bytes": None, "total_bytes_estimate": 12},
        {"status": "finished", "downloaded_bytes": 12, "total_bytes": 12}])
    vistos = []
    YoutubeCliente("audio", 720, tmp_path / "a.txt").descargar("a1", tmp_path / "a1", lambda b, t: vistos.append((b, t)))
    assert vistos == [(5, 10), (6, 12)]

def test_descargar_sin_callback_no_agrega_hooks(monkeypatch, tmp_path):
    fake = instalar_fake(monkeypatch, escribe=[".m4a"])
    YoutubeCliente("audio", 720, tmp_path / "a.txt").descargar("a1", tmp_path / "a1")
    assert "progress_hooks" not in fake.opciones
