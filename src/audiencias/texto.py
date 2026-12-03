"""Normalización de texto para comparar sin mayúsculas ni tildes."""

import re
import unicodedata


def normalizar(s: str) -> str:
    sin_marcas = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", sin_marcas.casefold()).strip()
