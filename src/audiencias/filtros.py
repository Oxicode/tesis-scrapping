"""Reglas de filtrado, aplicadas en el orden de la spec antes de descargar."""

from __future__ import annotations

from collections.abc import Callable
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


def evaluar(video: VideoPlano, cfg: FuenteConfig, anios: tuple[int, ...],
            fecha_publicacion: Callable[[], date | None]) -> Veredicto:
    if not cfg.activa:
        return Veredicto(False, "fuente inactiva", None)
    if motivo := _motivo_keywords(video.titulo, cfg):
        return Veredicto(False, motivo, None)
    if motivo := _motivo_transmision(video):
        return Veredicto(False, motivo, None)

    fecha = parse_fecha_titulo(video.titulo) or fecha_publicacion()
    if fecha is None:
        return Veredicto(False, "sin fecha", None)
    if fecha.year not in anios:
        return Veredicto(False, f"año {fecha.year} no está en anios", fecha)

    minutos = video.duracion_seg / 60
    if not cfg.duracion_min_min <= minutos <= cfg.duracion_max_min:
        rango = f"[{cfg.duracion_min_min:g}, {cfg.duracion_max_min:g}]"
        return Veredicto(False, f"duración {minutos:.1f} min fuera de {rango}", fecha)
    return Veredicto(True, "", fecha)
