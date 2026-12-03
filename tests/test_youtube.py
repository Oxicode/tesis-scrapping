import pytest
from audiencias.filtros import VideoPlano
from audiencias.youtube import ErrorYoutube, YoutubeCliente, leer_archive, opciones_base, tamano_estimado

def test_opciones_base_fuerzan_espanol_y_node():
    o = opciones_base(720)
    assert o["extractor_args"]["youtube"]["lang"] == ["es"]
    assert "node" in o["js_runtimes"]
    assert o["merge_output_format"] == "mp4"
    assert o["format"] == ("bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]"
                           "/bv*[height<=720]+ba/b[height<=720]")

def cliente_con(monkeypatch, tmp_path, tabs):
    c = YoutubeCliente(720, tmp_path / "a.txt")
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
    with pytest.raises(ErrorYoutube):
        c.listar_canal("PJ", "UCabc")

def test_leer_archive(tmp_path):
    (tmp_path / "a.txt").write_text("youtube abc\nyoutube def\n")
    assert leer_archive(tmp_path / "a.txt") == {"abc", "def"}
    assert leer_archive(tmp_path / "no.txt") == set()

def test_tamano_estimado():
    assert tamano_estimado({"filesize_approx": 10}) == 10
    assert tamano_estimado({"requested_formats": [{"filesize": 3}, {"filesize_approx": 4}]}) == 7
    assert tamano_estimado({"duration": 10}) == 1_200_000
