"""Acceso a YouTube a través de yt-dlp. Es el único módulo que usa red."""

from __future__ import annotations

import logging
from pathlib import Path

import yt_dlp
from yt_dlp.utils import YoutubeDLError

from audiencias.filtros import VideoPlano

log = logging.getLogger(__name__)

PESTANAS = ("streams", "videos")
BYTES_POR_SEG_720P = 120_000


class ErrorYoutube(Exception):
    pass


class _LoggerYtdlp:
    """Manda los mensajes de yt-dlp a logging y descarta el aviso repetido de lang=es."""

    def debug(self, msg: str) -> None:
        log.debug(msg)

    def info(self, msg: str) -> None:
        log.debug(msg)

    def warning(self, msg: str) -> None:
        if "translated fields" not in msg:
            log.warning(msg)

    def error(self, msg: str) -> None:
        log.debug(msg)  # el error llega igual como excepción y se registra en el CSV


def formato(calidad_max: int) -> str:
    h = calidad_max
    return f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/b[height<={h}][ext=mp4]/bv*[height<={h}]+ba/b[height<={h}]"


def opciones_base(calidad_max: int) -> dict:
    return {
        "quiet": True,
        "noprogress": True,
        "logger": _LoggerYtdlp(),
        # Sin lang=es YouTube devuelve algunos títulos traducidos al inglés y el filtro de keywords falla.
        "extractor_args": {"youtube": {"lang": ["es"]}},
        "js_runtimes": {"node": {}},
        "format": formato(calidad_max),
        "merge_output_format": "mp4",
    }


def leer_archive(ruta: Path) -> set[str]:
    if not ruta.exists():
        return set()
    ids = set()
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        partes = linea.split()
        if len(partes) == 2 and partes[0] == "youtube":
            ids.add(partes[1])
    return ids


def tamano_estimado(info: dict) -> int:
    if tamano := info.get("filesize") or info.get("filesize_approx"):
        return int(tamano)
    suma = sum(f.get("filesize") or f.get("filesize_approx") or 0 for f in info.get("requested_formats") or ())
    if suma:
        return int(suma)
    return int((info.get("duration") or 0) * BYTES_POR_SEG_720P)


class YoutubeCliente:
    def __init__(self, calidad_max: int, archivo_descargas: Path) -> None:
        self.calidad_max = calidad_max
        self.archivo_descargas = Path(archivo_descargas)

    def _extraer_flat(self, url: str) -> dict:
        opciones = opciones_base(self.calidad_max) | {"extract_flat": "in_playlist", "skip_download": True}
        try:
            with yt_dlp.YoutubeDL(opciones) as ydl:
                return ydl.extract_info(url, download=False) or {}
        except YoutubeDLError as e:
            raise ErrorYoutube(str(e)) from e

    def listar_canal(self, fuente: str, channel_id: str) -> list[VideoPlano]:
        videos: dict[str, VideoPlano] = {}
        fallas = 0
        for pestana in PESTANAS:
            url = f"https://www.youtube.com/channel/{channel_id}/{pestana}"
            try:
                info = self._extraer_flat(url)
            except ErrorYoutube as e:
                fallas += 1
                log.warning("%s: no se pudo listar %s: %s", fuente, url, e)
                continue
            for e in info.get("entries") or ():
                if not e or e.get("id") in videos:
                    continue
                duracion = e.get("duration")
                videos[e["id"]] = VideoPlano(
                    fuente=fuente,
                    video_id=e["id"],
                    titulo=e.get("title") or "",
                    duracion_seg=int(duracion) if duracion is not None else None,
                    live_status=e.get("live_status"),
                )
        if fallas == len(PESTANAS):
            raise ErrorYoutube(f"no se pudo listar ninguna pestaña del canal {channel_id}")
        return list(videos.values())

    def extraer_info(self, video_id: str) -> dict:
        try:
            with yt_dlp.YoutubeDL(opciones_base(self.calidad_max)) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
                return ydl.sanitize_info(info)
        except YoutubeDLError as e:
            raise ErrorYoutube(str(e)) from e

    def descargar(self, video_id: str, destino_sin_ext: Path) -> Path:
        destino_sin_ext.parent.mkdir(parents=True, exist_ok=True)
        opciones = opciones_base(self.calidad_max) | {
            "outtmpl": {"default": f"{destino_sin_ext}.%(ext)s"},
            "writeinfojson": True,
            "download_archive": str(self.archivo_descargas),
        }
        try:
            with yt_dlp.YoutubeDL(opciones) as ydl:
                ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
        except YoutubeDLError as e:
            raise ErrorYoutube(str(e)) from e
        mp4 = Path(f"{destino_sin_ext}.mp4")
        if not mp4.exists():
            raise ErrorYoutube("no se generó el mp4")
        return mp4
