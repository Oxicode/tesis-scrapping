"""Orquestación: listar, filtrar, descargar y registrar en el CSV."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

from audiencias.config import CANALES, Config, ConfigError
from audiencias.csv_store import MetadataStore
from audiencias.fechas import (a_ddmmyyyy, desde_ddmmyyyy, desde_upload_date,
                               parse_fecha_titulo, parse_organo)
from audiencias.filtros import Veredicto, VideoPlano, evaluar
from audiencias.youtube import leer_archive, tamano_estimado

log = logging.getLogger(__name__)


class Cliente(Protocol):
    def listar_canal(self, fuente: str, channel_id: str) -> list[VideoPlano]: ...
    def extraer_info(self, video_id: str) -> dict: ...
    def descargar(self, video_id: str, destino_sin_ext: Path) -> Path: ...


@dataclass(frozen=True)
class Pendiente:
    fuente: str
    video_id: str
    fecha: date
    titulo: str
    duracion_seg: int
    bytes_estimados: int


@dataclass
class Resumen:
    evaluados: int = 0
    filtrados: int = 0
    descargados: int = 0
    errores: int = 0
    pendientes: list[Pendiente] = field(default_factory=list)

    @property
    def horas(self) -> float:
        return sum(p.duracion_seg for p in self.pendientes) / 3600

    @property
    def gb(self) -> float:
        return sum(p.bytes_estimados for p in self.pendientes) / 1e9


def ruta_video(carpeta_salida: Path, fuente: str, fecha: date, organo: str, video_id: str) -> Path:
    partes = [fecha.strftime("%Y-%m-%d")]
    if organo:
        partes.append(organo.replace(" ", "-"))
    partes.append(video_id)
    return carpeta_salida / "videos" / fuente / str(fecha.year) / "_".join(partes)


def _motivo_error(e: Exception) -> str:
    return f"{type(e).__name__}: {e}"


def _fila_base(video: VideoPlano, previa: dict[str, str] | None, info: dict | None) -> dict[str, str]:
    previa = previa or {}
    duracion = (info or {}).get("duration") or video.duracion_seg
    return {
        "fuente": video.fuente,
        "video_id": video.video_id,
        "url": f"https://www.youtube.com/watch?v={video.video_id}",
        "titulo": video.titulo,
        "fecha_audiencia": a_ddmmyyyy(parse_fecha_titulo(video.titulo)),
        "fecha_publicacion": (a_ddmmyyyy(desde_upload_date(info.get("upload_date"))) if info
                              else previa.get("fecha_publicacion", "")),
        "organo": parse_organo(video.fuente, video.titulo),
        "duracion_seg": str(int(duracion)) if duracion else "",
        "descripcion": (info.get("description") or "") if info else previa.get("descripcion", ""),
    }


@dataclass
class _Candidato:
    video: VideoPlano
    veredicto: Veredicto


class _Corrida:
    def __init__(self, config: Config, cliente: Cliente, dry_run: bool,
                 dormir: Callable[[float], None], ahora: Callable[[], datetime]) -> None:
        self.config = config
        self.cliente = cliente
        self.dry_run = dry_run
        self.dormir = dormir
        self.ahora = ahora
        self.store = MetadataStore(config.carpeta_salida / "metadata.csv")
        self.archivados = leer_archive(config.carpeta_salida / "download_archive.txt")
        self.infos: dict[str, dict] = {}
        self.resumen = Resumen()
        self.intentos = 0

    def _registrar(self, fila: dict[str, str]) -> None:
        if not self.dry_run:
            self.store.upsert(fila)

    def _guardar(self) -> None:
        if not self.dry_run:
            self.store.guardar()

    def _ruta_relativa(self, mp4: Path) -> str:
        return mp4.relative_to(self.config.carpeta_salida).as_posix()

    def _info(self, video_id: str) -> dict:
        if video_id not in self.infos:
            self.infos[video_id] = self.cliente.extraer_info(video_id)
        return self.infos[video_id]

    def procesar_fuente(self, fuente: str) -> None:
        try:
            videos = self.cliente.listar_canal(fuente, CANALES[fuente])
        except Exception as e:
            log.error("%s: no se pudo listar el canal: %s", fuente, e)
            self.resumen.errores += 1
            return
        log.info("%s: %d videos listados", fuente, len(videos))
        candidatos = [c for v in videos if (c := self._evaluar(v))]
        self._guardar()
        for candidato in candidatos:
            self._procesar_candidato(candidato)

    def _evaluar(self, video: VideoPlano) -> _Candidato | None:
        self.resumen.evaluados += 1
        previa = self.store.get(video.video_id)
        if previa and previa["estado"] == "descargado":
            return None

        def fecha_publicacion() -> date | None:
            if previa and previa["fecha_publicacion"]:
                return desde_ddmmyyyy(previa["fecha_publicacion"])
            log.info("%s: fecha de publicación de %s", video.fuente, video.video_id)
            return desde_upload_date(self._info(video.video_id).get("upload_date"))

        try:
            veredicto = evaluar(video, self.config.fuentes[video.fuente], self.config.anios, fecha_publicacion)
        except Exception as e:
            log.error("%s: error al evaluar %s: %s", video.fuente, video.video_id, e)
            self.resumen.errores += 1
            fila = _fila_base(video, previa, None) | {"estado": "error", "motivo": _motivo_error(e)}
            self._registrar(fila)
            return None

        fila = _fila_base(video, previa, self.infos.get(video.video_id))
        if not veredicto.pasa:
            self.resumen.filtrados += 1
            self._registrar(fila | {"estado": "filtrado", "motivo": veredicto.motivo})
            return None
        if video.video_id in self.archivados:
            destino = ruta_video(self.config.carpeta_salida, video.fuente, veredicto.fecha_efectiva,
                                 fila["organo"], video.video_id)
            ruta = self._ruta_relativa(Path(f"{destino}.mp4"))
            self._registrar(fila | {"ruta_archivo": ruta, "estado": "descargado", "motivo": ""})
            return None
        return _Candidato(video, veredicto)

    def _procesar_candidato(self, candidato: _Candidato) -> None:
        video, veredicto = candidato.video, candidato.veredicto
        if not self.dry_run and self.intentos:
            self.dormir(self.config.pausa_entre_descargas_seg)
        self.intentos += 1
        previa = self.store.get(video.video_id)
        try:
            info = self._info(video.video_id)
            self.resumen.pendientes.append(Pendiente(
                fuente=video.fuente, video_id=video.video_id, fecha=veredicto.fecha_efectiva,
                titulo=video.titulo, duracion_seg=video.duracion_seg or 0,
                bytes_estimados=tamano_estimado(info)))
            if self.dry_run:
                return
            fila = _fila_base(video, previa, info)
            destino = ruta_video(self.config.carpeta_salida, video.fuente, veredicto.fecha_efectiva,
                                 fila["organo"], video.video_id)
            log.info("%s: descargando %s (%s)", video.fuente, video.video_id, video.titulo)
            mp4 = self.cliente.descargar(video.video_id, destino)
            fila |= {
                "ruta_archivo": self._ruta_relativa(mp4),
                "fecha_descarga": self.ahora().strftime("%d/%m/%Y %H:%M"),
                "estado": "descargado",
                "motivo": "",
            }
            self.resumen.descargados += 1
            log.info("%s: descargado %s", video.fuente, mp4)
        except Exception as e:
            log.error("%s: error con %s: %s", video.fuente, video.video_id, e)
            self.resumen.errores += 1
            fila = _fila_base(video, previa, self.infos.get(video.video_id)) | {
                "estado": "error", "motivo": _motivo_error(e)}
        self._registrar(fila)
        self._guardar()


def ejecutar(config: Config, cliente: Cliente, *, fuente: str | None = None, dry_run: bool = False,
             dormir: Callable[[float], None] = time.sleep,
             ahora: Callable[[], datetime] = datetime.now) -> Resumen:
    if fuente is not None and fuente not in config.fuentes:
        raise ConfigError(f"la fuente {fuente} no está en la config")
    corrida = _Corrida(config, cliente, dry_run, dormir, ahora)
    for nombre in [fuente] if fuente else list(config.fuentes):
        if not config.fuentes[nombre].activa:
            log.info("%s: fuente inactiva, se omite", nombre)
            continue
        corrida.procesar_fuente(nombre)
    return corrida.resumen
