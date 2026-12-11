"""Acceso a YouTube a través de yt-dlp. Es el único módulo que usa red."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path

import yt_dlp
from yt_dlp.utils import YoutubeDLError

from audiencias.config import FORMATOS
from audiencias.filtros import VideoPlano

log = logging.getLogger(__name__)

PESTANAS = ("streams", "videos")
AlAvanzar = Callable[[int, int | None], None]   # (bytes bajados, total o None si no se sabe)
BYTES_POR_SEG: dict[str, int] = {"audio": 16_000, "video": 120_000}   # audio m4a 128 kbps, video 720p
FORMATO_AUDIO = "ba[ext=m4a]/ba"
# Fallos que se arreglan solos esperando: bloqueo de YouTube o red caída.
_TRANSITORIOS = re.compile(r"http error (429|5\d\d)|not a bot|timed out|connection|temporary failure"
                           r"|network is unreachable|try again later|rate-limited|being blocked|player response",
                           re.IGNORECASE)


_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_PREFIJO = re.compile(r"^(ERROR|WARNING):\s*")


def limpiar_mensaje(mensaje: str) -> str:
    """Quita los colores ANSI que yt-dlp agrega en una terminal y su prefijo ERROR:/WARNING:."""
    return _PREFIJO.sub("", _ANSI.sub("", mensaje))


def es_transitorio(mensaje: str) -> bool:
    return bool(_TRANSITORIOS.search(mensaje))


class ErrorYoutube(Exception):
    def __init__(self, mensaje: str, transitorio: bool = False) -> None:
        super().__init__(mensaje)
        self.transitorio = transitorio


def _envolver(e: YoutubeDLError) -> ErrorYoutube:
    mensaje = limpiar_mensaje(str(e))
    return ErrorYoutube(mensaje, transitorio=es_transitorio(mensaje))


class _LoggerYtdlp:
    """Manda los mensajes de yt-dlp a logging y descarta el aviso repetido de lang=es."""

    def debug(self, msg: str) -> None:
        log.debug(msg)

    def info(self, msg: str) -> None:
        log.debug(msg)

    def warning(self, msg: str) -> None:
        if "translated fields" not in msg:
            log.warning(limpiar_mensaje(msg))

    def error(self, msg: str) -> None:
        log.debug(msg)  # el error llega igual como excepción y se registra en el CSV


def formato(calidad_max: int) -> str:
    h = calidad_max
    return f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/b[height<={h}][ext=mp4]/bv*[height<={h}]+ba/b[height<={h}]"


def opciones_base() -> dict:
    return {
        "quiet": True,
        "noprogress": True,
        "logger": _LoggerYtdlp(),
        # Sin lang=es YouTube devuelve algunos títulos traducidos al inglés y el filtro de keywords falla.
        "extractor_args": {"youtube": {"lang": ["es"]}},
        "js_runtimes": {"node": {}},
    }


def opciones_formato(formato_salida: str, calidad_max: int) -> dict:
    if formato_salida == "audio":
        return {"format": FORMATO_AUDIO,
                "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]}
    return {"format": formato(calidad_max), "merge_output_format": "mp4"}


def leer_archive(ruta: Path) -> set[str]:
    if not ruta.exists():
        return set()
    ids = set()
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        partes = linea.split()
        if len(partes) == 2 and partes[0] == "youtube":
            ids.add(partes[1])
    return ids


def tamano_estimado(info: dict, formato_salida: str) -> int:
    if tamano := info.get("filesize") or info.get("filesize_approx"):
        return int(tamano)
    suma = sum(f.get("filesize") or f.get("filesize_approx") or 0 for f in info.get("requested_formats") or ())
    if suma:
        return int(suma)
    return int((info.get("duration") or 0) * BYTES_POR_SEG[formato_salida])


class YoutubeCliente:
    def __init__(self, formato_salida: str, calidad_max: int, archivo_descargas: Path) -> None:
        self.formato_salida = formato_salida
        self.calidad_max = calidad_max
        self.archivo_descargas = Path(archivo_descargas)

    def _opciones_media(self) -> dict:
        return opciones_base() | opciones_formato(self.formato_salida, self.calidad_max)

    def _extraer_flat(self, url: str) -> dict:
        opciones = opciones_base() | {"extract_flat": "in_playlist", "skip_download": True}
        try:
            with yt_dlp.YoutubeDL(opciones) as ydl:
                return ydl.extract_info(url, download=False) or {}
        except YoutubeDLError as e:
            raise _envolver(e) from e

    def listar_canal(self, fuente: str, channel_id: str) -> list[VideoPlano]:
        videos: dict[str, VideoPlano] = {}
        fallas: list[ErrorYoutube] = []
        for pestana in PESTANAS:
            url = f"https://www.youtube.com/channel/{channel_id}/{pestana}"
            try:
                info = self._extraer_flat(url)
            except ErrorYoutube as e:
                fallas.append(e)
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
        if len(fallas) == len(PESTANAS):
            raise ErrorYoutube(f"no se pudo listar ninguna pestaña del canal {channel_id}",
                               transitorio=any(f.transitorio for f in fallas))
        return list(videos.values())

    def extraer_info(self, video_id: str) -> dict:
        try:
            with yt_dlp.YoutubeDL(self._opciones_media()) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
                return ydl.sanitize_info(info)
        except YoutubeDLError as e:
            raise _envolver(e) from e

    def descargar(self, video_id: str, destino_sin_ext: Path, al_avanzar: AlAvanzar | None = None) -> Path:
        destino_sin_ext.parent.mkdir(parents=True, exist_ok=True)
        opciones = self._opciones_media() | {
            "outtmpl": {"default": f"{destino_sin_ext}.%(ext)s"},
            "writeinfojson": True,
            "download_archive": str(self.archivo_descargas),
        }
        if al_avanzar:
            def hook(d: dict) -> None:
                if d.get("status") == "downloading":
                    al_avanzar(d.get("downloaded_bytes") or 0, d.get("total_bytes") or d.get("total_bytes_estimate"))
            opciones["progress_hooks"] = [hook]
        try:
            with yt_dlp.YoutubeDL(opciones) as ydl:
                ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
        except YoutubeDLError as e:
            raise _envolver(e) from e
        ext = FORMATOS[self.formato_salida][1]
        archivo = Path(f"{destino_sin_ext}.{ext}")
        if not archivo.exists():
            raise ErrorYoutube(f"no se generó el {ext}")
        return archivo

    def bajar_subtitulos(self, video_id: str, destino_sin_ext: Path) -> tuple[Path | None, dict]:
        """Subtítulos en español sin bajar la media. Devuelve (None, info) si el video no los tiene."""
        destino_sin_ext.parent.mkdir(parents=True, exist_ok=True)
        opciones = opciones_base() | {
            "skip_download": True,
            "writesubtitles": True,       # si el canal subió subtítulos en español, ganan sobre los automáticos
            "writeautomaticsub": True,
            "subtitleslangs": ["es"],
            "subtitlesformat": "srt/best",
            "outtmpl": {"default": f"{destino_sin_ext}.%(ext)s"},
        }
        try:
            with yt_dlp.YoutubeDL(opciones) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
                info = ydl.sanitize_info(info) or {}
        except YoutubeDLError as e:
            raise _envolver(e) from e
        srt = Path(f"{destino_sin_ext}.es.srt")
        return (srt if srt.exists() else None), info
