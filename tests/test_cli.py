from datetime import date
from pathlib import Path
import pytest
from audiencias import cli
from audiencias.consola import RichProgreso
from audiencias.runner import Pendiente, Resumen

REPO = Path(__file__).resolve().parent.parent

def test_dry_run_imprime_lista_y_totales(monkeypatch, capsys):
    capturado = {}
    def fake_ejecutar(config, cliente, **kw):
        capturado.update(kw)
        return Resumen(sin_fecha=7, subtitulos_pendientes=8, pendientes=[Pendiente("TC", "a1", date(2026, 11, 24), "Audiencia Pública de Pleno", 1800, 500_000_000)])
    monkeypatch.setattr(cli, "verificar_carpeta_salida", lambda c: None)
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", fake_ejecutar)
    assert cli.main(["--config", str(REPO / "config.yaml"), "--dry-run", "--fuente", "TC"]) == 0
    assert capturado["fuente"] == "TC" and capturado["dry_run"] is True
    assert isinstance(capturado["progreso"], RichProgreso)
    out = capsys.readouterr().out
    assert "audiencias · audio · /mnt/e/audiencias · fuentes: TC · dry-run" in out
    assert "24/11/2026" in out and "30 min" in out and "Audiencia Pública de Pleno" in out
    assert "Total: 1 videos | 0.5 horas | 0.50 GB estimados" in out
    assert "Sin fecha en el título: 7 (se bajan a audios/<FUENTE>/sin_fecha/)" in out
    assert "Subtítulos de YouTube: apagados (subtitulos_youtube: false)" in out and "consultas" not in out

def test_dry_run_con_subtitulos_youtube_cuenta_consultas(monkeypatch, capsys, tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text((REPO / "config.yaml").read_text(encoding="utf-8")
                 .replace("subtitulos_youtube: false", "subtitulos_youtube: true")
                 .replace("carpeta_salida: /mnt/e/audiencias", f"carpeta_salida: {tmp_path}"), encoding="utf-8")
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", lambda c, cl, **kw: Resumen(subtitulos_pendientes=8))
    assert cli.main(["--config", str(p), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Subtítulos pendientes: 8 consultas (~8 MB)" in out and "apagados" not in out

def test_corrida_real_imprime_resumen(monkeypatch, capsys):
    monkeypatch.setattr(cli, "verificar_carpeta_salida", lambda c: None)
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", lambda c, cl, **kw: Resumen(evaluados=5, filtrados=2, descargados=2,
                                                                     sin_fecha=1, subtitulos=3))
    assert cli.main(["--config", str(REPO / "config.yaml")]) == 0
    lineas = capsys.readouterr().out.splitlines()
    assert any("Descargados" in l and " 2 " in l for l in lineas)
    assert any("Subtítulos" in l and " 3 " in l for l in lineas)
    assert any("Errores" in l and " 0 " in l for l in lineas)

def test_carpeta_salida_inexistente_devuelve_2(monkeypatch, tmp_path, capsys):
    # Sin red aunque el chequeo falle: este test no debe llegar nunca a YouTube.
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", lambda c, cl, **kw: pytest.fail("no debió ejecutar"))
    p = tmp_path / "c.yaml"
    p.write_text((REPO / "config.yaml").read_text(encoding="utf-8")
                 .replace("carpeta_salida: /mnt/e/audiencias", f"carpeta_salida: {tmp_path / 'no'}"), encoding="utf-8")
    assert cli.main(["--config", str(p), "--dry-run"]) == 2
    assert "disco" in capsys.readouterr().err

def test_config_invalida_devuelve_2(tmp_path, capsys):
    p = tmp_path / "c.yaml"
    p.write_text("calidad_max: 720\n", encoding="utf-8")
    assert cli.main(["--config", str(p)]) == 2
    assert "anios" in capsys.readouterr().err

def test_fuente_invalida():
    with pytest.raises(SystemExit) as e:
        cli.main(["--fuente", "XX"])
    assert e.value.code == 2
