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
        return Resumen(sin_fecha=7, pendientes=[Pendiente("TC", "a1", date(2026, 11, 24), "Audiencia Pública de Pleno", 1800, 500_000_000)])
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", fake_ejecutar)
    assert cli.main(["--config", str(REPO / "config.yaml"), "--dry-run", "--fuente", "TC"]) == 0
    assert capturado == {"fuente": "TC", "dry_run": True}
    out = capsys.readouterr().out
    assert "TC\t24/11/2026\t30 min\tAudiencia Pública de Pleno" in out
    assert "Total: 1 videos | 0.5 horas | 0.50 GB estimados" in out
    assert "Sin fecha en el título: 7" in out

def test_corrida_real_imprime_resumen(monkeypatch, capsys):
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", lambda c, cl, **kw: Resumen(evaluados=5, filtrados=2, descargados=2, sin_fecha=1))
    assert cli.main(["--config", str(REPO / "config.yaml")]) == 0
    assert "Evaluados: 5 | Descargados: 2 | Filtrados: 2 | Sin fecha: 1 | Errores: 0" in capsys.readouterr().out

def test_config_invalida_devuelve_2(tmp_path, capsys):
    p = tmp_path / "c.yaml"
    p.write_text("calidad_max: 720\n", encoding="utf-8")
    assert cli.main(["--config", str(p)]) == 2
    assert "anios" in capsys.readouterr().err

def test_fuente_invalida():
    with pytest.raises(SystemExit) as e:
        cli.main(["--fuente", "XX"])
    assert e.value.code == 2
