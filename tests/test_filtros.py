from dataclasses import replace
from datetime import date

import pytest

from audiencias.config import FuenteConfig
from audiencias.filtros import Veredicto, VideoPlano, evaluar

TC = FuenteConfig(True, 10, 60, ("Audiencia Pública",), ("Noticiero",))
PJ = FuenteConfig(True, 10, 60, ("juicio oral", "audiencia", "prisión preventiva", "investigación preparatoria",
                                 "apelación", "casación", "lectura de sentencia"), ("Poder Judicial Responde",))
OK = "Audiencia Pública de Pleno, Lima 24 de noviembre de 2026"


def v(titulo, dur=1800, live=None):
    return VideoPlano("TC", "id1", titulo, dur, live)


def test_pasa_con_fecha_del_titulo():
    assert evaluar(v(OK), TC, (2026,)) == Veredicto(True, "", date(2026, 11, 24))


def test_noticiero_excluido():
    r = evaluar(v("Transmisión | Programa # 47 | 🎥📡📶 Noticiero Constitucional 30-11-2026"), TC, (2026,))
    assert r.motivo == "título con keyword excluida: Noticiero"


def test_pj_responde_excluido():
    r = evaluar(v("🔴#EnVivo | Poder Judicial Responde Tema: Derechos laborales."), PJ, (2026,))
    assert r.motivo == "título con keyword excluida: Poder Judicial Responde"


def test_sin_keyword():
    assert evaluar(v("Mensaje presidencial"), TC, (2026,)).motivo == "título sin keyword de inclusión"


def test_keywords_ignoran_mayusculas_y_tildes():
    assert evaluar(v("AUDIENCIA PUBLICA 24 de noviembre de 2026"), TC, (2026,)).pasa


def test_fuente_inactiva():
    assert evaluar(v(OK), replace(TC, activa=False), (2026,)).motivo == "fuente inactiva"


@pytest.mark.parametrize("live,dur,motivo", [
    ("is_live", None, "transmisión en vivo"), ("post_live", None, "transmisión en vivo"),
    ("is_upcoming", None, "transmisión programada"), (None, 0, "duración 0 o desconocida"),
    (None, None, "duración 0 o desconocida")])
def test_vivo_programado_sin_duracion(live, dur, motivo):
    assert evaluar(v(OK, dur, live), TC, (2026,)).motivo == motivo


def test_regla_2_antes_que_regla_3():
    assert evaluar(v("Noticiero 30-11-2026", 0), TC, (2026,)).motivo.startswith("título con keyword")


def test_anio_fuera():
    r = evaluar(v("Audiencia Pública, Lima 18 de setiembre de 2024"), TC, (2026,))
    assert r.motivo == "año 2024 no está en anios"


def test_usa_fecha_conocida_si_el_titulo_no_trae_fecha():
    r = evaluar(v("🔴#EnVivo | JUICIO ORAL CONTRA X"), PJ, (2026,), fecha_conocida=date(2026, 3, 1))
    assert r == Veredicto(True, "", date(2026, 3, 1))


def test_fecha_del_titulo_gana_a_fecha_conocida():
    assert evaluar(v(OK), TC, (2026,), fecha_conocida=date(2020, 1, 1)).fecha_efectiva == date(2026, 11, 24)


def test_sin_fecha_queda_marcado():
    r = evaluar(v("🔴#EnVivo | JUICIO ORAL CONTRA X"), PJ, (2026,))
    assert r == Veredicto(False, "sin fecha en el título", None, sin_fecha=True)


def test_sin_fecha_pero_duracion_fuera_se_filtra():
    r = evaluar(v("JUICIO ORAL CONTRA X", 258), PJ, (2026,))
    assert (r.sin_fecha, r.motivo) == (False, "duración 4.3 min fuera de [10, 60]")


@pytest.mark.parametrize("dur,pasa", [(599, False), (600, True), (3600, True), (3601, False)])
def test_limites_de_duracion_inclusivos(dur, pasa):
    assert evaluar(v(OK, dur), TC, (2026,)).pasa is pasa


def test_motivo_duracion():
    assert evaluar(v(OK, 258), TC, (2026,)).motivo == "duración 4.3 min fuera de [10, 60]"
