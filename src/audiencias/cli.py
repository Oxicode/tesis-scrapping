"""Línea de comandos: audiencias [--config X] [--fuente TC|JNE|PJ] [--dry-run]."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console

from audiencias.config import CANALES, FORMATOS, Config, ConfigError, cargar_config, verificar_carpeta_salida
from audiencias.consola import (RichProgreso, banner, configurar_logging, crear_consola, tabla_dry_run,
                                tabla_resumen)
from audiencias.runner import Resumen, ejecutar
from audiencias.youtube import YoutubeCliente


def construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="audiencias",
                                description="Descarga videos de audiencias públicas del TC, JNE y PJ desde YouTube.")
    p.add_argument("--config", type=Path, default=Path("config.yaml"), help="archivo de configuración")
    p.add_argument("--fuente", choices=list(CANALES), help="correr una sola fuente")
    p.add_argument("--dry-run", action="store_true", help="listar qué se descargaría, sin descargar ni escribir nada")
    return p


MB_POR_CONSULTA_SUBTITULOS = 1


def _imprimir_dry_run(consola: Console, r: Resumen, config: Config) -> None:
    if r.pendientes:
        consola.print(tabla_dry_run(r.pendientes))

    def escribir(texto: str) -> None:
        consola.print(texto, markup=False, highlight=False, soft_wrap=True)

    escribir(f"Total: {len(r.pendientes)} videos | {r.horas:.1f} horas | {r.gb:.2f} GB estimados")
    escribir(f"Sin fecha en el título: {r.sin_fecha} (se bajan a {FORMATOS[config.formato][0]}/<FUENTE>/sin_fecha/)")
    if config.subtitulos_youtube:
        n = r.subtitulos_pendientes
        escribir(f"Subtítulos pendientes: {n} consultas (~{n * MB_POR_CONSULTA_SUBTITULOS} MB)")
    else:
        escribir("Subtítulos de YouTube: apagados (subtitulos_youtube: false)")


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    consola = crear_consola()
    configurar_logging(consola)
    try:
        config = cargar_config(args.config)
        # También en dry-run: con el disco desconectado mostraría todo como pendiente.
        verificar_carpeta_salida(config)
        consola.print(banner(config, args.fuente, args.dry_run), style="bold", markup=False, highlight=False,
                      soft_wrap=True)
        cliente = YoutubeCliente(config.formato, config.calidad_max, config.carpeta_salida / "download_archive.txt")
        resumen = ejecutar(config, cliente, fuente=args.fuente, dry_run=args.dry_run,
                           progreso=RichProgreso(consola))
    except ConfigError as e:
        print(f"Error de configuración: {e}", file=sys.stderr)
        return 2
    if args.dry_run:
        _imprimir_dry_run(consola, resumen, config)
    else:
        consola.print(tabla_resumen(resumen))
    return 0
