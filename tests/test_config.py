from pathlib import Path

import pytest

from audiencias.config import CANALES, ConfigError, cargar_config, verificar_carpeta_salida

REPO = Path(__file__).resolve().parent.parent
FUENTE_OK = "{activa: true, duracion_min_min: 10, duracion_max_min: 60, incluir: [a], excluir: []}"
BASE = "anios: [2026]\nformato: audio\ncalidad_max: 720\nsubtitulos_youtube: false\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\n"


def escribir(tmp_path, texto):
    p = tmp_path / "c.yaml"
    p.write_text(texto, encoding="utf-8")
    return p


def test_carga_config_del_repo():
    cfg = cargar_config(REPO / "config.yaml")
    assert cfg.anios == (2026,) and cfg.calidad_max == 720 and cfg.pausa_entre_descargas_seg == 15
    assert list(cfg.fuentes) == ["TC", "JNE", "PJ"]
    assert cfg.fuentes["TC"].excluir == ("Noticiero",)
    assert cfg.fuentes["TC"].incluir == ("Audiencia",)
    assert {"prisión preventiva", "#EnVivo", "control de acusación"} <= set(cfg.fuentes["PJ"].incluir)
    assert cfg.fuentes["PJ"].excluir == ("Poder Judicial Responde", "Plataforma Judicial")
    assert "Sesión de deliberación" in cfg.fuentes["JNE"].incluir
    assert cfg.formato == "audio" and cfg.subtitulos_youtube is False
    assert cfg.carpeta_salida == Path("/mnt/e/audiencias")


def test_config_prueba_va_a_subcarpeta_de_e():
    prueba = cargar_config(REPO / "config.prueba.yaml")
    assert prueba.carpeta_salida == Path("/mnt/e/audiencias/prueba") and prueba.subtitulos_youtube is False


def test_canales():
    assert CANALES == {"TC": "UCsJUUlnSgzaIFeA_ZAyz4lA", "JNE": "UCxWXQ1Ma8gHkMRxtOMc6K_Q",
                       "PJ": "UCvCLoltBg5y32b0oBG8j0EQ"}


def test_fuente_desconocida(tmp_path):
    p = escribir(tmp_path, BASE + f"fuentes: {{XX: {FUENTE_OK}}}")
    with pytest.raises(ConfigError, match="XX"):
        cargar_config(p)


def test_clave_faltante(tmp_path):
    p = escribir(tmp_path, f"calidad_max: 720\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\nfuentes: {{TC: {FUENTE_OK}}}")
    with pytest.raises(ConfigError, match="anios"):
        cargar_config(p)


def test_min_mayor_que_max(tmp_path):
    malo = FUENTE_OK.replace("duracion_min_min: 10", "duracion_min_min: 90")
    p = escribir(tmp_path, BASE + f"fuentes: {{TC: {malo}}}")
    with pytest.raises(ConfigError, match="duracion"):
        cargar_config(p)


def test_formato_invalido(tmp_path):
    with pytest.raises(ConfigError, match="formato"):
        cargar_config(escribir(tmp_path, BASE.replace("formato: audio", "formato: mp3") + f"fuentes: {{TC: {FUENTE_OK}}}"))


def test_formato_faltante(tmp_path):
    with pytest.raises(ConfigError, match="formato"):
        cargar_config(escribir(tmp_path, BASE.replace("formato: audio\n", "") + f"fuentes: {{TC: {FUENTE_OK}}}"))


def test_subtitulos_youtube_debe_ser_booleano(tmp_path):
    with pytest.raises(ConfigError, match="subtitulos_youtube"):
        cargar_config(escribir(tmp_path, BASE.replace("subtitulos_youtube: false", "subtitulos_youtube: si")
                                + f"fuentes: {{TC: {FUENTE_OK}}}"))


def test_clave_vieja_subtitulos_sin_fecha_nombra_la_nueva(tmp_path):
    vieja = BASE.replace("subtitulos_youtube: false", "subtitulos_sin_fecha: true") + f"fuentes: {{TC: {FUENTE_OK}}}"
    with pytest.raises(ConfigError, match="subtitulos_sin_fecha se reemplazó por subtitulos_youtube"):
        cargar_config(escribir(tmp_path, vieja))


def test_verificar_carpeta_salida(tmp_path):
    cfg = cargar_config(escribir(tmp_path, BASE + f"fuentes: {{TC: {FUENTE_OK}}}"))   # carpeta_salida: d
    # Primero el disco: con E: desconectado, crear la carpeta escribiría en el disco de WSL.
    with pytest.raises(ConfigError, match=r"^no existe carpeta_salida .*\. Revisa que el disco esté conectado"):
        verificar_carpeta_salida(cfg)
    (tmp_path / "d").mkdir()
    assert verificar_carpeta_salida(cfg) is None
