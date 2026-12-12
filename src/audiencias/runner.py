"""Orquestación: listar, filtrar, descargar y registrar en el CSV."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol, TypeVar

from audiencias.config import CANALES, FORMATOS, Config, ConfigError
from audiencias.csv_store import MetadataStore
from audiencias.fechas import (a_ddmmyyyy, desde_ddmmyyyy, desde_upload_date,
                               parse_fecha_titulo, parse_organo)
from audiencias.filtros import Veredicto, VideoPlano, evaluar
from audiencias.youtube import AlAvanzar, ErrorYoutube, leer_archive, tamano_estimado

log = logging.getLogger(__name__)

PREFIJO_NOTA = "subtítulos: "
SEPARADOR = " | "
SIN_SUBTITULOS = PREFIJO_NOTA + "sin subtítulos en español"


class Cliente(Protocol):
    def listar_canal(self, fuente: str, channel_id: str) -> list[VideoPlano]: ...
    def extraer_info(self, video_id: str) -> dict: ...
    def descargar(self, video_id: str, destino_sin_ext: Path, al_avanzar: AlAvanzar | None = None) -> Path: ...
    def bajar_subtitulos(self, video_id: str, destino_sin_ext: Path) -> tuple[Path | None, dict]: ...


class Progreso(Protocol):
    """Lo que el runner avisa mientras trabaja. La CLI lo dibuja; el runner no sabe cómo."""

    def listando(self, fuente: str) -> AbstractContextManager[None]: ...
    def fuente(self, fuente: str, total: int) -> AbstractContextManager[None]: ...
    def avanzar(self, pasos: int = 1) -> None: ...
    def estado(self, texto: str) -> None: ...   # "" limpia el estado
    def archivo(self, nombre: str) -> AbstractContextManager[AlAvanzar]: ...


class SinProgreso:
    def listando(self, fuente: str) -> AbstractContextManager[None]:
        return nullcontext()

    def fuente(self, fuente: str, total: int) -> AbstractContextManager[None]:
        return nullcontext()

    def avanzar(self, pasos: int = 1) -> None:
        pass

    def estado(self, texto: str) -> None:
        pass

    def archivo(self, nombre: str) -> AbstractContextManager[AlAvanzar]:
        return nullcontext(lambda bajados, total: None)


T = TypeVar("T")
# Ante un bloqueo de YouTube (429, "not a bot") o red caída: esperar 2, 5, 15 y 30 min y reintentar.
ESPERAS_BLOQUEO_SEG: tuple[int, ...] = (120, 300, 900, 1800)


@dataclass(frozen=True)
class Pendiente:
    fuente: str
    video_id: str
    fecha: date | None   # None: sin fecha en el título
    titulo: str
    duracion_seg: int
    bytes_estimados: int


@dataclass
class Resumen:
    evaluados: int = 0
    filtrados: int = 0
    descargados: int = 0
    sin_fecha: int = 0
    subtitulos: int = 0
    subtitulos_pendientes: int = 0   # solo en dry-run
    errores: int = 0
    bloqueos: int = 0   # esperas por bloqueo de YouTube
    pendientes: list[Pendiente] = field(default_factory=list)

    @property
    def horas(self) -> float:
        return sum(p.duracion_seg for p in self.pendientes) / 3600

    @property
    def gb(self) -> float:
        return sum(p.bytes_estimados for p in self.pendientes) / 1e9


def ruta_media(carpeta_salida: Path, formato: str, fuente: str, fecha: date, organo: str, video_id: str) -> Path:
    partes = [fecha.strftime("%Y-%m-%d")]
    if organo:
        partes.append(organo.replace(" ", "-"))
    partes.append(video_id)
    return carpeta_salida / FORMATOS[formato][0] / fuente / str(fecha.year) / "_".join(partes)


def ruta_media_sin_fecha(carpeta_salida: Path, formato: str, fuente: str, video_id: str) -> Path:
    """Audio de un video sin fecha en el título; se mueve a ruta_media cuando aparece la fecha."""
    return carpeta_salida / FORMATOS[formato][0] / fuente / "sin_fecha" / video_id


def necesita_subtitulos(fila: dict[str, str], carpeta_salida: Path) -> bool:
    """No se repiten consultas resueltas: no_disponible queda así hasta que el usuario borre la celda."""
    if fila.get("subtitulos") == "no_disponible":
        return False
    if fila.get("subtitulos") == "descargado" and fila.get("ruta_subtitulos"):
        return not (carpeta_salida / fila["ruta_subtitulos"]).exists()
    return True


def _partir_motivo(motivo: str) -> tuple[str, str]:
    """Separa el motivo de la fila de la nota de subtítulos, que siempre va al final."""
    if motivo.startswith(PREFIJO_NOTA):
        return "", motivo
    i = motivo.find(SEPARADOR + PREFIJO_NOTA)
    if i == -1:
        return motivo, ""
    return motivo[:i], motivo[i + len(SEPARADOR):]


def nota_subtitulos(motivo: str) -> str:
    return _partir_motivo(motivo)[1]


def unir_motivo(motivo: str, nota: str) -> str:
    """Pone `nota` como nota de subtítulos del motivo, reemplazando la anterior."""
    return SEPARADOR.join(x for x in (_partir_motivo(motivo)[0], nota) if x)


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
        # Si el título no trae fecha se conserva la que haya llenado otro proceso en el CSV.
        "fecha_audiencia": a_ddmmyyyy(parse_fecha_titulo(video.titulo)) or previa.get("fecha_audiencia", ""),
        "fecha_publicacion": (a_ddmmyyyy(desde_upload_date(info.get("upload_date"))) if info
                              else previa.get("fecha_publicacion", "")),
        "organo": parse_organo(video.fuente, video.titulo),
        "duracion_seg": str(int(duracion)) if duracion else "",
        "descripcion": (info.get("description") or "") if info else previa.get("descripcion", ""),
        "subtitulos": previa.get("subtitulos", ""),
        "ruta_subtitulos": previa.get("ruta_subtitulos", ""),
    }


@dataclass
class _Candidato:
    video: VideoPlano
    veredicto: Veredicto


class _Corrida:
    def __init__(self, config: Config, cliente: Cliente, dry_run: bool,
                 dormir: Callable[[float], None], ahora: Callable[[], datetime], progreso: Progreso) -> None:
        self.config = config
        self.progreso = progreso
        self.cliente = cliente
        self.dry_run = dry_run
        self.dormir = dormir
        self.ahora = ahora
        self.store = MetadataStore(config.carpeta_salida / "metadata.csv")
        self.archivados = leer_archive(config.carpeta_salida / "download_archive.txt")
        self.resumen = Resumen()
        self.intentos = 0
        self.nivel_bloqueo = 0   # índice de la próxima espera; un pedido exitoso lo vuelve a 0
        # Si los subtítulos siguen bloqueados tras los reintentos, el resto queda para la próxima corrida:
        # esperarlos de a uno frenaría el audio de las fuentes que vienen después.
        self.subtitulos_bloqueados = False
        self.cola_subtitulos: list[tuple[str, Path]] = []

    def _registrar(self, fila: dict[str, str]) -> None:
        if not self.dry_run:
            self.store.upsert(fila)

    def _guardar(self) -> None:
        if not self.dry_run:
            self.store.guardar()

    def _ruta_relativa(self, archivo: Path) -> str:
        return archivo.relative_to(self.config.carpeta_salida).as_posix()

    def _pausar(self) -> None:
        """Pausa antes de cada request a YouTube (descarga o subtítulos), salvo el primero."""
        if self.intentos:
            self.progreso.estado(f"esperando {self.config.pausa_entre_descargas_seg:g} s")
            self.dormir(self.config.pausa_entre_descargas_seg)
            self.progreso.estado("")
        self.intentos += 1

    def _con_reintentos(self, accion: Callable[[], T], que: str) -> T:
        """Si YouTube bloquea o se cae la red, espera cada vez más y reintenta el mismo pedido."""
        reintentos = 0
        while True:
            try:
                resultado = accion()
            except ErrorYoutube as e:
                if not e.transitorio or reintentos == len(ESPERAS_BLOQUEO_SEG):
                    raise
                reintentos += 1
                espera = ESPERAS_BLOQUEO_SEG[min(self.nivel_bloqueo, len(ESPERAS_BLOQUEO_SEG) - 1)]
                self.nivel_bloqueo += 1
                self.resumen.bloqueos += 1
                hora = (self.ahora() + timedelta(seconds=espera)).strftime("%H:%M")
                log.warning("⏸ %s: %s → reintento %d/%d a las %s", que, _motivo_error(e), reintentos,
                            len(ESPERAS_BLOQUEO_SEG), hora)
                self.progreso.estado(f"YouTube bloqueó: reintento a las {hora}")
                self.dormir(espera)
                self.progreso.estado("")
            else:
                self.nivel_bloqueo = 0
                return resultado

    def _encolar_si_faltan_subtitulos(self, fila: dict[str, str]) -> None:
        """Para filas descargado: el .srt va junto al audio o video ya bajado."""
        if (self.config.subtitulos_youtube and fila["ruta_archivo"]
                and necesita_subtitulos(fila, self.config.carpeta_salida)):
            destino = self.config.carpeta_salida / Path(fila["ruta_archivo"]).with_suffix("")
            self.cola_subtitulos.append((fila["video_id"], destino))

    def procesar_fuente(self, fuente: str) -> None:
        try:
            with self.progreso.listando(fuente):
                videos = self._con_reintentos(lambda: self.cliente.listar_canal(fuente, CANALES[fuente]),
                                              f"lista {fuente}")
        except Exception as e:
            log.error("%s: no se pudo listar el canal: %s", fuente, e)
            self.resumen.errores += 1
            return
        self.cola_subtitulos = []
        filtrados_antes = self.resumen.filtrados
        candidatos = [c for v in videos if (c := self._evaluar(v))]
        self._guardar()
        filtrados = self.resumen.filtrados - filtrados_antes
        sin_fecha = sum(1 for c in candidatos if c.veredicto.fecha_efectiva is None)
        log.info("%s: %d videos → %d para bajar (%d sin fecha) · %d filtrados · %d ya bajados", fuente, len(videos),
                 len(candidatos), sin_fecha, filtrados, len(videos) - len(candidatos) - filtrados)
        if self.dry_run:
            for candidato in candidatos:
                self._procesar_candidato(candidato)
            self.resumen.subtitulos_pendientes += len(self.cola_subtitulos)
            return
        total = self._pasos_por_audio() * len(candidatos) + len(self.cola_subtitulos)
        if not total:
            return
        with self.progreso.fuente(fuente, total):
            for candidato in candidatos:
                self._procesar_candidato(candidato)
            for video_id, destino in self.cola_subtitulos:
                if self.subtitulos_bloqueados:
                    self.progreso.avanzar()   # la fila queda sin tocar y se pide en la próxima corrida
                    continue
                self._procesar_subtitulos(video_id, destino)

    def _pasos_por_audio(self) -> int:
        """Cada audio cuenta 2 tareas en la barra (descarga y subtítulos), o 1 sin subtítulos de YouTube."""
        return 2 if self.config.subtitulos_youtube else 1

    def _evaluar(self, video: VideoPlano) -> _Candidato | None:
        self.resumen.evaluados += 1
        previa = self.store.get(video.video_id)
        if previa and previa["estado"] == "descargado":
            self._encolar_si_faltan_subtitulos(previa)
            return None

        fecha_conocida = desde_ddmmyyyy(previa["fecha_audiencia"]) if previa else None
        veredicto = evaluar(video, self.config.fuentes[video.fuente], self.config.anios, fecha_conocida)
        fila = _fila_base(video, previa, None) | self._audio_sin_fecha(video, previa)
        nota = nota_subtitulos(previa["motivo"]) if previa else ""
        if veredicto.sin_fecha:
            self.resumen.sin_fecha += 1
            fila |= {"estado": "sin_fecha", "motivo": unir_motivo(veredicto.motivo, nota)}
            self._registrar(fila)
            if fila["ruta_archivo"]:
                self._encolar_si_faltan_subtitulos(fila)
                return None
            if video.video_id in self.archivados:
                return None   # bajado en otra ruta: yt-dlp saltaría la descarga y quedaría como error
            return _Candidato(video, veredicto)
        if not veredicto.pasa:
            self.resumen.filtrados += 1
            self._registrar(fila | {"estado": "filtrado", "motivo": unir_motivo(veredicto.motivo, nota)})
            return None
        if video.video_id in self.archivados:
            destino = ruta_media(self.config.carpeta_salida, self.config.formato, video.fuente,
                                 veredicto.fecha_efectiva, fila["organo"], video.video_id)
            archivo = Path(f"{destino}.{FORMATOS[self.config.formato][1]}")
            if fila["ruta_archivo"] and not archivo.exists() and not self.dry_run:   # el dry-run no toca archivos
                try:
                    fila |= self._mover_desde_sin_fecha(video, fila, destino)
                except OSError as e:
                    # Por ejemplo, el audio abierto en Windows: queda en sin_fecha/ y se reintenta la próxima corrida.
                    log.warning("✗ %s: no se pudo mover a la carpeta con fecha: %s", video.video_id, _motivo_error(e))
                    self.resumen.errores += 1
                    self._registrar(fila | {"estado": "sin_fecha", "motivo": unir_motivo(
                        f"no se pudo mover a la carpeta con fecha: {_motivo_error(e)}", nota)})
                    return None
            fila |= {"ruta_archivo": self._ruta_relativa(archivo), "estado": "descargado",
                     "motivo": unir_motivo("", nota)}
            self._registrar(fila)
            self._encolar_si_faltan_subtitulos(fila)
            return None
        return _Candidato(video, veredicto)

    def _audio_sin_fecha(self, video: VideoPlano, previa: dict[str, str] | None) -> dict[str, str]:
        """Ruta y fecha de descarga del audio bajado sin fecha, si el archivo está en disco."""
        destino = ruta_media_sin_fecha(self.config.carpeta_salida, self.config.formato, video.fuente, video.video_id)
        archivo = Path(f"{destino}.{FORMATOS[self.config.formato][1]}")
        if not archivo.exists():
            return {"ruta_archivo": "", "fecha_descarga": ""}
        return {"ruta_archivo": self._ruta_relativa(archivo),
                "fecha_descarga": (previa or {}).get("fecha_descarga", "")}

    def _mover_desde_sin_fecha(self, video: VideoPlano, fila: dict[str, str], destino: Path) -> dict[str, str]:
        """Mueve el audio bajado sin fecha y sus hermanos (.info.json, .es.srt) a la ruta con fecha.

        Primero el audio: si falla, lanza OSError sin haber movido nada. Nunca pisa un archivo que ya existe."""
        origen = ruta_media_sin_fecha(self.config.carpeta_salida, self.config.formato, video.fuente, video.video_id)
        ext = FORMATOS[self.config.formato][1]
        destino.parent.mkdir(parents=True, exist_ok=True)
        Path(f"{origen}.{ext}").rename(f"{destino}.{ext}")
        for archivo in sorted(origen.parent.glob(f"{origen.name}.*")):
            nuevo = destino.parent / f"{destino.name}{archivo.name[len(origen.name):]}"
            if nuevo.exists():
                log.warning("– %s: ya existe %s, %s queda en sin_fecha/", video.video_id, nuevo.name, archivo.name)
                continue
            try:
                archivo.rename(nuevo)
            except OSError as e:
                log.warning("– %s: no se pudo mover %s: %s", video.video_id, archivo.name, _motivo_error(e))
        cambios: dict[str, str] = {}
        viejo = f"{self._ruta_relativa(origen)}."
        if fila.get("ruta_subtitulos", "").startswith(viejo):
            nueva = f"{self._ruta_relativa(destino)}.{fila['ruta_subtitulos'][len(viejo):]}"
            if (self.config.carpeta_salida / nueva).exists():
                cambios["ruta_subtitulos"] = nueva
        log.info("→ %s ya tiene fecha: movido a %s", video.video_id, self._ruta_relativa(destino.parent))
        return cambios

    def _procesar_candidato(self, candidato: _Candidato) -> None:
        video, veredicto = candidato.video, candidato.veredicto
        previa = self.store.get(video.video_id)
        duracion = video.duracion_seg or 0
        if self.dry_run:
            if self.config.subtitulos_youtube:
                self.resumen.subtitulos_pendientes += 1   # cada audio que se baje pide sus subtítulos
            # Sin requests extra: el tamaño se estima con la duración.
            self.resumen.pendientes.append(Pendiente(
                fuente=video.fuente, video_id=video.video_id, fecha=veredicto.fecha_efectiva,
                titulo=video.titulo, duracion_seg=duracion,
                bytes_estimados=tamano_estimado({"duration": duracion}, self.config.formato)))
            return
        self._pausar()
        info: dict | None = None
        try:
            info = self._con_reintentos(lambda: self.cliente.extraer_info(video.video_id), f"audio {video.video_id}")
            self.resumen.pendientes.append(Pendiente(
                fuente=video.fuente, video_id=video.video_id, fecha=veredicto.fecha_efectiva,
                titulo=video.titulo, duracion_seg=duracion, bytes_estimados=tamano_estimado(info, self.config.formato)))
            fila = _fila_base(video, previa, info)
            fecha = veredicto.fecha_efectiva
            if fecha is None:
                destino = ruta_media_sin_fecha(self.config.carpeta_salida, self.config.formato, video.fuente,
                                               video.video_id)
            else:
                destino = ruta_media(self.config.carpeta_salida, self.config.formato, video.fuente, fecha,
                                     fila["organo"], video.video_id)
            nombre = f"{destino.name}.{FORMATOS[self.config.formato][1]}"
            with self.progreso.archivo(nombre) as al_avanzar:
                archivo = self._con_reintentos(lambda: self.cliente.descargar(video.video_id, destino, al_avanzar),
                                               f"audio {video.video_id}")
            fila |= {
                "ruta_archivo": self._ruta_relativa(archivo),
                "fecha_descarga": self.ahora().strftime("%d/%m/%Y %H:%M"),
                "estado": "descargado" if fecha else "sin_fecha",
                "motivo": "" if fecha else veredicto.motivo,
            }
            self.resumen.descargados += 1
            log.info("✓ audio %s (%.1f MB)", archivo.name, archivo.stat().st_size / 1e6)
            self.progreso.avanzar()
            if self.config.subtitulos_youtube:
                # Siempre, aunque la fila dijera no_disponible: el .srt queda junto al archivo nuevo.
                self.cola_subtitulos.append((video.video_id, destino))
        except Exception as e:
            log.error("✗ audio %s: %s", video.video_id, _motivo_error(e))
            self.resumen.errores += 1
            self.progreso.avanzar(self._pasos_por_audio())   # sus subtítulos ya no se piden
            nota = nota_subtitulos(previa["motivo"]) if previa else ""
            fila = _fila_base(video, previa, info) | {
                "estado": "error", "motivo": unir_motivo(_motivo_error(e), nota)}
        self._registrar(fila)
        self._guardar()

    def _procesar_subtitulos(self, video_id: str, destino_sin_ext: Path) -> None:
        self._pausar()
        self.progreso.estado(f"subtítulos {video_id}")
        fila = self.store.get(video_id)
        try:
            srt, info = self._con_reintentos(lambda: self.cliente.bajar_subtitulos(video_id, destino_sin_ext),
                                             f"srt {video_id}")
        except Exception as e:
            transitorio = e.transitorio if isinstance(e, ErrorYoutube) else True
            nota = f"{PREFIJO_NOTA}{_motivo_error(e)}"
            cambios = {"subtitulos": "error" if transitorio else "no_disponible"}
            if transitorio:
                self.resumen.errores += 1
                log.warning("✗ srt %s: %s", video_id, _motivo_error(e))
                if isinstance(e, ErrorYoutube) and not self.subtitulos_bloqueados:
                    self.subtitulos_bloqueados = True
                    log.warning("⏸ YouTube sigue bloqueando los subtítulos: "
                                "los que faltan quedan para la próxima corrida")
            else:
                log.info("– srt %s: %s", video_id, _motivo_error(e))
        else:
            if srt:
                nota, cambios = "", {"subtitulos": "descargado", "ruta_subtitulos": self._ruta_relativa(srt)}
                self.resumen.subtitulos += 1
                log.info("✓ srt %s", srt.name)
            else:
                nota, cambios = SIN_SUBTITULOS, {"subtitulos": "no_disponible", "ruta_subtitulos": ""}
                log.info("– srt %s: %s", video_id, SIN_SUBTITULOS.removeprefix(PREFIJO_NOTA))
            if fecha := a_ddmmyyyy(desde_upload_date(info.get("upload_date"))):
                cambios["fecha_publicacion"] = fecha
            if info.get("description"):
                cambios["descripcion"] = info["description"]
        self.store.upsert(fila | cambios | {"motivo": unir_motivo(fila["motivo"], nota)})
        self.store.guardar()
        self.progreso.avanzar()
        self.progreso.estado("")


def ejecutar(config: Config, cliente: Cliente, *, fuente: str | None = None, dry_run: bool = False,
             dormir: Callable[[float], None] = time.sleep,
             ahora: Callable[[], datetime] = datetime.now, progreso: Progreso | None = None) -> Resumen:
    if fuente is not None and fuente not in config.fuentes:
        raise ConfigError(f"la fuente {fuente} no está en la config")
    corrida = _Corrida(config, cliente, dry_run, dormir, ahora, progreso or SinProgreso())
    for nombre in [fuente] if fuente else list(config.fuentes):
        if not config.fuentes[nombre].activa:
            log.info("%s: fuente inactiva, se omite", nombre)
            continue
        corrida.procesar_fuente(nombre)
    return corrida.resumen
