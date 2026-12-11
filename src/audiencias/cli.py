"""Línea de comandos: audiencias [--config X] [--fuente TC|JNE|PJ] [--dry-run]."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from audiencias.config import CANALES, Config, ConfigError, cargar_config, verificar_carpeta_salida
from audiencias.fechas import a_ddmmyyyy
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


def _imprimir_dry_run(r: Resumen, config: Config) -> None:
    for p in r.pendientes:
        print(f"{p.fuente}\t{a_ddmmyyyy(p.fecha)}\t{p.duracion_seg // 60} min\t{p.titulo}")
    print(f"Total: {len(r.pendientes)} videos | {r.horas:.1f} horas | {r.gb:.2f} GB estimados")
    print(f"Sin fecha en el título: {r.sin_fecha} (la corrida real los marca en el CSV como sin_fecha)")
    n = r.subtitulos_pendientes
    linea = f"Subtítulos pendientes: {n} consultas (~{n * MB_POR_CONSULTA_SUBTITULOS} MB)"
    if not config.subtitulos_sin_fecha:
        linea += ". subtitulos_sin_fecha: false, no incluye los sin fecha"
    print(linea)


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        config = cargar_config(args.config)
        # También en dry-run: con el disco desconectado mostraría todo como pendiente.
        verificar_carpeta_salida(config)
        cliente = YoutubeCliente(config.formato, config.calidad_max, config.carpeta_salida / "download_archive.txt")
        resumen = ejecutar(config, cliente, fuente=args.fuente, dry_run=args.dry_run)
    except ConfigError as e:
        print(f"Error de configuración: {e}", file=sys.stderr)
        return 2
    if args.dry_run:
        _imprimir_dry_run(resumen, config)
    else:
        print(f"Evaluados: {resumen.evaluados} | Descargados: {resumen.descargados} | "
              f"Filtrados: {resumen.filtrados} | Sin fecha: {resumen.sin_fecha} | "
              f"Subtítulos: {resumen.subtitulos} | Errores: {resumen.errores}")
    return 0
