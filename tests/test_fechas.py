from datetime import date

import pytest

from audiencias.fechas import (a_ddmmyyyy, desde_ddmmyyyy, desde_upload_date,
                               parse_fecha_titulo, parse_organo)
from audiencias.texto import normalizar

SPEC = [
    ("Transmisión | 🎥📡📶 Audiencia Pública de Sala Primera, Lima 01 de diciembre de 2026 🎥📡📶 | 9:00 A. M.", "TC", "01/12/2026", "Sala Primera"),
    ("Transmisión | 🎥📡📶 Audiencia Pública de Pleno, Lima 24 de noviembre de 2026 🎥📡📶 | 9:15 A. M.", "TC", "24/11/2026", "Pleno"),
    ("Transmisión | 🎥📡📶 Audiencia Pública de Sala Segunda, Lima 4 de noviembre de 2026 🎥📡📶 | 9:15 A. M", "TC", "04/11/2026", "Sala Segunda"),
    ("18 de Agosto 2026 _Audiencia Pública 9:30 AM", "JNE", "18/08/2026", "Pleno"),
    ("🔴#EnVivo | JUICIO ORAL CONTRA <NOMBRE> Y OTROS", "PJ", "", ""),
]
# Títulos reales de los canales, en formatos que la spec no lista
REALES = [
    ("Transmisión | 🎥📶 Audiencia Pública de Pleno, Lima 16 de setiembre de 2026 🎥📡📶 | 2do Turno", "TC", "16/09/2026", "Pleno"),
    ("Transmisión | 🎥📡📶Audiencia Pública unipersonal de Sala Primera, Lima 09 de julio de 2026🗓️", "TC", "09/07/2026", "Sala Primera"),
    ("04 de Octubre del 2021 Audiencia Pública", "JNE", "04/10/2021", "Pleno"),
    ("23 de Septiembre del 2021 Audiencia Pública", "JNE", "23/09/2021", "Pleno"),
    ("Audiencia Pública del Tribunal Constitucional de Sala1 01-09-2014", "TC", "01/09/2014", "Sala Primera"),
    ("Audiencia Pública de Sala 2 - 02-12-2015", "TC", "02/12/2015", "Sala Segunda"),
    ("Audiencia Pública de Sala 1_Lima_ 10-07-2019", "TC", "10/07/2019", "Sala Primera"),
    ("🎥 Audiencia Pública Remota de Sala Segunda 05 10 2022", "TC", "05/10/2022", "Sala Segunda"),
    ("27/07/18 Audiencia Pública- HD - 11:00 a.m.", "JNE", "27/07/2018", "Pleno"),
    ("05_ 08 _21 AUDIENCIA PÚBLICA", "JNE", "05/08/2021", "Pleno"),
    ("23 _07 _21 AUDIENCIA PÚBLICA", "JNE", "23/07/2021", "Pleno"),
    ("PLENO DEL TC SESIONARÁ EN AUDIENCIA PÚBLICA EL JUEVES 1 DE JUNIO Y VERÁ", "TC", "", "Pleno"),
]


@pytest.mark.parametrize("titulo,fuente,fecha,organo", SPEC + REALES)
def test_fecha_y_organo(titulo, fuente, fecha, organo):
    assert a_ddmmyyyy(parse_fecha_titulo(titulo)) == fecha
    assert parse_organo(fuente, titulo) == organo


def test_fecha_imposible_se_ignora():
    assert parse_fecha_titulo("Audiencia 31 de febrero de 2026") is None


def test_normalizar():
    assert normalizar("  AUDIENCIA   PÙBLICA de Prisión ") == "audiencia publica de prision"


def test_conversiones():
    assert desde_upload_date("20261201") == date(2026, 12, 1)
    assert desde_upload_date(None) is None
    assert desde_ddmmyyyy("24/11/2026") == date(2026, 11, 24)
    assert desde_ddmmyyyy("") is None
    assert a_ddmmyyyy(None) == ""
