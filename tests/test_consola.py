import io
import re
import logging
from datetime import date
from pathlib import Path

import pytest
from rich.console import Console

from audiencias.config import cargar_config
from audiencias.consola import RichProgreso, banner, configurar_logging, tabla_dry_run, tabla_resumen
from audiencias.runner import Pendiente, Resumen

REPO = Path(__file__).resolve().parent.parent


def consola_falsa(terminal=True):
    return Console(file=io.StringIO(), force_terminal=terminal, width=120)


def test_banner():
    cfg = cargar_config(REPO / "config.yaml")
    assert banner(cfg, None, False) == "audiencias · audio · /mnt/e/audiencias · fuentes: TC, JNE, PJ"
    assert banner(cfg, "PJ", True) == "audiencias · audio · /mnt/e/audiencias · fuentes: PJ · dry-run"


def test_tabla_dry_run_no_interpreta_markup():
    c = consola_falsa(terminal=False)
    c.print(tabla_dry_run([Pendiente("PJ", "x", date(2026, 1, 9), "[EN VIVO] Audiencia [/b]", 1800, 1)]))
    out = c.file.getvalue()
    assert "[EN VIVO] Audiencia [/b]" in out and "09/01/2026" in out and "30 min" in out


def test_tabla_dry_run_sin_fecha():
    c = consola_falsa(terminal=False)
    c.print(tabla_dry_run([Pendiente("PJ", "x", None, "Juicio oral", 1800, 1)]))
    assert "sin fecha" in c.file.getvalue()


def test_tabla_resumen():
    c = consola_falsa(terminal=False)
    c.print(tabla_resumen(Resumen(evaluados=5, descargados=2, subtitulos=3, bloqueos=4)))
    lineas = c.file.getvalue().splitlines()
    assert any("Descargados" in l and " 2 " in l for l in lineas)
    assert any("Bloqueos" in l and " 4 " in l for l in lineas)
    assert any("Subtítulos" in l and " 3 " in l for l in lineas)


@pytest.mark.parametrize("terminal", [True, False])
def test_logging_no_interpreta_markup(terminal):
    c = consola_falsa(terminal=terminal)
    configurar_logging(c)
    logging.getLogger("audiencias.x").error("✗ audio a1: ErrorYoutube: [youtube] a1: Video unavailable")
    assert "[youtube] a1: Video unavailable" in sin_ansi(c.file.getvalue())   # el resaltado no es markup


def test_rich_progreso_recorre_todo():
    c = consola_falsa()
    p = RichProgreso(c)
    with p.listando("JNE"):
        pass
    with p.fuente("JNE", 2):
        p.estado("esperando 5 s")
        with p.archivo("x.m4a") as al_avanzar:
            al_avanzar(5, None)
            al_avanzar(10, 10)
        p.avanzar(2)
        p.estado("")
    assert "JNE" in c.file.getvalue()


def test_rich_progreso_sin_terminal():
    p = RichProgreso(consola_falsa(terminal=False))
    with p.fuente("PJ", 1):
        with p.archivo("y.m4a") as al_avanzar:
            al_avanzar(1, 2)
        p.avanzar()


def test_archivo_fuera_de_fuente_no_falla():
    p = RichProgreso(consola_falsa())
    with p.archivo("z.m4a") as al_avanzar:
        al_avanzar(1, 1)
    p.avanzar()
    p.estado("x")


def test_fuente_se_cierra_aunque_haya_excepcion():
    c = consola_falsa()
    p = RichProgreso(c)
    with pytest.raises(KeyboardInterrupt):
        with p.fuente("TC", 1):
            raise KeyboardInterrupt
    assert c._live_stack == []   # el Live se cerró (rich 15 permite anidar, así que no lanzaría error)
    with p.fuente("TC", 1):
        p.avanzar()


def sin_ansi(texto):
    return re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", texto)


def test_logging_en_terminal_muestra_solo_la_hora():
    # La fecha por defecto de rich sale en formato de EE.UU. (12/11/26) y le quita ancho al mensaje.
    c = consola_falsa(terminal=True)
    configurar_logging(c)
    logging.getLogger("audiencias.x").info("hola")
    assert re.match(r"^\[\d\d:\d\d:\d\d\] ", sin_ansi(c.file.getvalue()))


def test_logging_sin_terminal_es_texto_plano_en_una_linea():
    # Redirigido a un archivo: una línea por mensaje, sin cortar errores largos ni URLs.
    c = consola_falsa(terminal=False)
    configurar_logging(c)
    largo = "✗ srt p1: ErrorYoutube: " + "x" * 200
    logging.getLogger("audiencias.x").warning(largo)
    lineas = c.file.getvalue().splitlines()
    assert len(lineas) == 1 and re.match(r"^\d\d:\d\d:\d\d WARNING ", lineas[0]) and lineas[0].endswith(largo)


def test_sin_terminal_lo_siguiente_a_la_barra_va_en_su_linea():
    c = consola_falsa(terminal=False)
    configurar_logging(c)
    p = RichProgreso(c)
    with p.fuente("JNE", 1):
        p.avanzar()
    logging.getLogger("audiencias.x").info("PJ: listo")
    out = c.file.getvalue()
    assert "\x1b" not in out
    assert any(l.endswith("PJ: listo") and "JNE" not in l for l in out.splitlines())
