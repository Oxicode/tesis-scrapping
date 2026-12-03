"""Reglas de filtrado, aplicadas en el orden de la spec antes de descargar."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from audiencias.config import FuenteConfig
from audiencias.fechas import parse_fecha_titulo
from audiencias.texto import normalizar


@dataclass(frozen=True)
class VideoPlano:
    fuente: str
    video_id: str
    titulo: str
    duracion_seg: int | None
    live_status: str | None


@dataclass(frozen=True)
class Veredicto:
    pasa: bool
    motivo: str
    fecha_efectiva: date | None
    sin_fecha: bool = False  # pasaría los filtros, pero falta la fecha; queda marcado en el CSV


def _motivo_keywords(titulo: str, cfg: FuenteConfig) -> str:
    texto = normalizar(titulo)
    for kw in cfg.excluir:
        if normalizar(kw) in texto:
            return f"título con keyword excluida: {kw}"
    if cfg.incluir and not any(normalizar(kw) in texto for kw in cfg.incluir):
        return "título sin keyword de inclusión"
    return ""


def _motivo_transmision(video: VideoPlano) -> str:
    if video.live_status in ("is_live", "post_live"):
        return "transmisión en vivo"
    if video.live_status == "is_upcoming":
        return "transmisión programada"
    if not video.duracion_seg:
        return "duración 0 o desconocida"
    return ""


def _motivo_duracion(video: VideoPlano, cfg: FuenteConfig) -> str:
    minutos = video.duracion_seg / 60
    if cfg.duracion_min_min <= minutos <= cfg.duracion_max_min:
        return ""
    return f"duración {minutos:.1f} min fuera de [{cfg.duracion_min_min:g}, {cfg.duracion_max_min:g}]"


def evaluar(video: VideoPlano, cfg: FuenteConfig, anios: tuple[int, ...],
            fecha_conocida: date | None = None) -> Veredicto:
    """Aplica las reglas en orden. `fecha_conocida` es la fecha_audiencia ya registrada (p. ej. la que
    llenó otro proceso) y solo se usa si el título no trae fecha."""
    if not cfg.activa:
        return Veredicto(False, "fuente inactiva", None)
    if motivo := _motivo_keywords(video.titulo, cfg):
        return Veredicto(False, motivo, None)
    if motivo := _motivo_transmision(video):
        return Veredicto(False, motivo, None)

    fecha = parse_fecha_titulo(video.titulo) or fecha_conocida
    if fecha is None:
        if motivo := _motivo_duracion(video, cfg):
            return Veredicto(False, motivo, None)
        return Veredicto(False, "sin fecha en el título", None, sin_fecha=True)
    if fecha.year not in anios:
        return Veredicto(False, f"año {fecha.year} no está en anios", fecha)
    if motivo := _motivo_duracion(video, cfg):
        return Veredicto(False, motivo, fecha)
    return Veredicto(True, "", fecha)
