from pathlib import Path

import pytest

from audiencias.config import CANALES, ConfigError, cargar_config

REPO = Path(__file__).resolve().parent.parent
FUENTE_OK = "{activa: true, duracion_min_min: 10, duracion_max_min: 60, incluir: [a], excluir: []}"


def escribir(tmp_path, texto):
    p = tmp_path / "c.yaml"
    p.write_text(texto, encoding="utf-8")
    return p


def test_carga_config_del_repo():
    cfg = cargar_config(REPO / "config.yaml")
    assert cfg.anios == (2026,) and cfg.calidad_max == 720 and cfg.pausa_entre_descargas_seg == 5
    assert list(cfg.fuentes) == ["TC", "JNE", "PJ"]
    assert cfg.fuentes["TC"].excluir == ("Noticiero",)
    assert cfg.fuentes["PJ"].incluir[2] == "prisión preventiva"
    assert cfg.carpeta_salida == REPO / "data"


def test_canales():
    assert CANALES == {"TC": "UCsJUUlnSgzaIFeA_ZAyz4lA", "JNE": "UCxWXQ1Ma8gHkMRxtOMc6K_Q",
                       "PJ": "UCvCLoltBg5y32b0oBG8j0EQ"}


def test_fuente_desconocida(tmp_path):
    p = escribir(tmp_path, f"anios: [2026]\ncalidad_max: 720\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\nfuentes: {{XX: {FUENTE_OK}}}")
    with pytest.raises(ConfigError, match="XX"):
        cargar_config(p)


def test_clave_faltante(tmp_path):
    p = escribir(tmp_path, f"calidad_max: 720\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\nfuentes: {{TC: {FUENTE_OK}}}")
    with pytest.raises(ConfigError, match="anios"):
        cargar_config(p)


def test_min_mayor_que_max(tmp_path):
    malo = FUENTE_OK.replace("duracion_min_min: 10", "duracion_min_min: 90")
    p = escribir(tmp_path, f"anios: [2026]\ncalidad_max: 720\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\nfuentes: {{TC: {malo}}}")
    with pytest.raises(ConfigError, match="duracion"):
        cargar_config(p)
