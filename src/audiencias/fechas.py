"""Fecha de la audiencia y órgano a partir del título, y conversiones de fecha."""

from __future__ import annotations

import re
from datetime import date, datetime

from audiencias.texto import normalizar

_MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "setiembre": 9, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}
_TEXTUAL = re.compile(r"(?<!\d)(\d{1,2})\s+de\s+(" + "|".join(_MESES) + r")\s+(?:del?\s+)?(\d{4})(?!\d)")
_SEP = r"\s*[-/_.\s]\s*"
_NUM_4 = re.compile(r"(?<!\d)(\d{1,2})" + _SEP + r"(\d{1,2})" + _SEP + r"(\d{4})(?!\d)")
_NUM_2 = re.compile(r"(?<!\d)(\d{1,2})" + _SEP + r"(\d{1,2})" + _SEP + r"(\d{2})(?!\d)")

_ORGANOS_TC = (
    (re.compile(r"sala\s*(?:primera|1(?!\d))"), "Sala Primera"),
    (re.compile(r"sala\s*(?:segunda|2(?!\d))"), "Sala Segunda"),
    (re.compile(r"pleno"), "Pleno"),
)


def _fecha_valida(anio: int, mes: int, dia: int) -> date | None:
    try:
        return date(anio, mes, dia)
    except ValueError:
        return None


def parse_fecha_titulo(titulo: str) -> date | None:
    texto = normalizar(titulo)
    for m in _TEXTUAL.finditer(texto):
        if d := _fecha_valida(int(m[3]), _MESES[m[2]], int(m[1])):
            return d
    for m in _NUM_4.finditer(texto):
        if d := _fecha_valida(int(m[3]), int(m[2]), int(m[1])):
            return d
    for m in _NUM_2.finditer(texto):
        if d := _fecha_valida(2000 + int(m[3]), int(m[2]), int(m[1])):
            return d
    return None


def parse_organo(fuente: str, titulo: str) -> str:
    if fuente == "JNE":
        return "Pleno"
    if fuente != "TC":
        return ""
    texto = normalizar(titulo)
    for patron, organo in _ORGANOS_TC:
        if patron.search(texto):
            return organo
    return ""


def a_ddmmyyyy(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def desde_ddmmyyyy(s: str) -> date | None:
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except (TypeError, ValueError):
        return None


def desde_upload_date(s: str | None) -> date | None:
    try:
        return datetime.strptime(s, "%Y%m%d").date()
    except (TypeError, ValueError):
        return None
