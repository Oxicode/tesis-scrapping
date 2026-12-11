from datetime import date
from pathlib import Path
import pytest
from audiencias import cli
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
    assert capturado == {"fuente": "TC", "dry_run": True}
    out = capsys.readouterr().out
    assert "TC\t24/11/2026\t30 min\tAudiencia Pública de Pleno" in out
    assert "Total: 1 videos | 0.5 horas | 0.50 GB estimados" in out
    assert "Sin fecha en el título: 7" in out
    assert "Subtítulos pendientes: 8 consultas (~8 MB)" in out

def test_dry_run_avisa_si_subtitulos_sin_fecha_apagado(monkeypatch, capsys, tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text((REPO / "config.yaml").read_text(encoding="utf-8")
                 .replace("subtitulos_sin_fecha: true", "subtitulos_sin_fecha: false")
                 .replace("carpeta_salida: /mnt/e/audiencias", f"carpeta_salida: {tmp_path}"), encoding="utf-8")
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", lambda c, cl, **kw: Resumen())
    assert cli.main(["--config", str(p), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Subtítulos pendientes: 0 consultas (~0 MB). subtitulos_sin_fecha: false, no incluye los sin fecha" in out

def test_corrida_real_imprime_resumen(monkeypatch, capsys):
    monkeypatch.setattr(cli, "verificar_carpeta_salida", lambda c: None)
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", lambda c, cl, **kw: Resumen(evaluados=5, filtrados=2, descargados=2,
                                                                     sin_fecha=1, subtitulos=3))
    assert cli.main(["--config", str(REPO / "config.yaml")]) == 0
    assert ("Evaluados: 5 | Descargados: 2 | Filtrados: 2 | Sin fecha: 1 | Subtítulos: 3 | Errores: 0"
            in capsys.readouterr().out)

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
