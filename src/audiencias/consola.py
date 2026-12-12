"""Todo lo que se ve en la terminal: logs en color, spinner, barras de progreso y tablas.

Implementa el Progreso del runner con rich. El runner no importa este módulo.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from rich.console import Console, Group
from rich.live import Live
from rich.logging import RichHandler
from rich.progress import (BarColumn, DownloadColumn, MofNCompleteColumn, Progress, SpinnerColumn, TaskID,
                           TextColumn, TimeElapsedColumn, TimeRemainingColumn, TransferSpeedColumn)
from rich.table import Table
from rich.text import Text

from audiencias.config import Config
from audiencias.fechas import a_ddmmyyyy
from audiencias.runner import Pendiente, Resumen
from audiencias.youtube import AlAvanzar


def crear_consola() -> Console:
    return Console()


def configurar_logging(consola: Console) -> None:
    if consola.is_terminal:
        # markup=False: los títulos y errores de YouTube traen corchetes ("[youtube] ...") que no son markup.
        # Sin datefmt en el Formatter: RichHandler lo usaría en lugar de log_time_format.
        handler: logging.Handler = RichHandler(console=consola, show_path=False, markup=False,
                                               log_time_format="[%H:%M:%S]")
        handler.setFormatter(logging.Formatter("%(message)s"))
    else:
        # Redirigido a un archivo: una línea por mensaje, sin cortar al ancho de la consola.
        handler = logging.StreamHandler(consola.file)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def banner(config: Config, fuente: str | None, dry_run: bool) -> str:
    fuentes = [fuente] if fuente else [n for n, f in config.fuentes.items() if f.activa]
    texto = f"audiencias · {config.formato} · {config.carpeta_salida} · fuentes: {', '.join(fuentes)}"
    return texto + (" · dry-run" if dry_run else "")


def tabla_dry_run(pendientes: list[Pendiente]) -> Table:
    tabla = Table(title="Se descargaría")
    for columna in ("Fuente", "Fecha", "Duración", "Título"):
        tabla.add_column(columna)
    for p in pendientes:
        tabla.add_row(p.fuente, a_ddmmyyyy(p.fecha) or "sin fecha", f"{p.duracion_seg // 60} min", Text(p.titulo))
    return tabla


def tabla_resumen(r: Resumen) -> Table:
    tabla = Table(title="Resumen")
    tabla.add_column("")
    tabla.add_column("Cantidad", justify="right")
    for nombre, valor in (("Evaluados", r.evaluados), ("Descargados", r.descargados), ("Filtrados", r.filtrados),
                          ("Sin fecha", r.sin_fecha), ("Subtítulos", r.subtitulos), ("Bloqueos", r.bloqueos),
                          ("Errores", r.errores)):
        estilo = {"Errores": "red", "Bloqueos": "yellow"}.get(nombre) if valor else None
        tabla.add_row(nombre, str(valor), style=estilo)
    return tabla


class RichProgreso:
    """Una barra por fuente y, debajo, una por el archivo que se está bajando."""

    def __init__(self, consola: Console) -> None:
        self.consola = consola
        self._barra_fuente: Progress | None = None
        self._barra_archivo: Progress | None = None
        self._tarea: TaskID | None = None
        self._nombre_fuente = ""

    @contextmanager
    def listando(self, fuente: str) -> Iterator[None]:
        with self.consola.status(f"{fuente}: listando canal…"):
            yield

    @contextmanager
    def fuente(self, fuente: str, total: int) -> Iterator[None]:
        self._nombre_fuente = fuente
        self._barra_fuente = Progress(SpinnerColumn(), TextColumn("{task.description}"), BarColumn(),
                                      MofNCompleteColumn(), TimeElapsedColumn(), console=self.consola)
        self._barra_archivo = Progress(TextColumn("  ⬇ {task.description}"), BarColumn(), DownloadColumn(),
                                       TransferSpeedColumn(), TimeRemainingColumn(), console=self.consola)
        self._tarea = self._barra_fuente.add_task(fuente, total=total)
        try:
            # Sin terminal, rich imprime el último cuadro sin salto de línea y lo siguiente quedaría pegado.
            with Live(Group(self._barra_fuente, self._barra_archivo), console=self.consola, refresh_per_second=8,
                      transient=not self.consola.is_terminal):
                yield
        finally:
            self._barra_fuente = self._barra_archivo = self._tarea = None

    def avanzar(self, pasos: int = 1) -> None:
        if self._barra_fuente is not None and self._tarea is not None:
            self._barra_fuente.advance(self._tarea, pasos)

    def estado(self, texto: str) -> None:
        if self._barra_fuente is not None and self._tarea is not None:
            descripcion = f"{self._nombre_fuente} · {texto}" if texto else self._nombre_fuente
            self._barra_fuente.update(self._tarea, description=descripcion)

    @contextmanager
    def archivo(self, nombre: str) -> Iterator[AlAvanzar]:
        barra = self._barra_archivo
        if barra is None:
            yield lambda bajados, total: None
            return
        tarea = barra.add_task(nombre, total=None)

        def al_avanzar(bajados: int, total: int | None) -> None:
            barra.update(tarea, completed=bajados, total=total)

        try:
            yield al_avanzar
        finally:
            barra.remove_task(tarea)
