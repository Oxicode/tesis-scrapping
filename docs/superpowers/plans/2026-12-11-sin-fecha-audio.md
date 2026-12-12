# Audio sin fecha Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bajar el audio de los videos sin fecha y poder apagar los subtítulos de YouTube.

**Architecture:** `config.py` cambia la clave; `runner.py` trata al sin fecha como candidato con destino `sin_fecha/` y mueve sus archivos cuando aparece la fecha; `cli.py`/`consola.py` ajustan textos.

**Tech Stack:** Python 3.12, pytest.

**Spec:** docs/superpowers/specs/2026-12-11-sin-fecha-audio-design.md

## Global Constraints

- Ruta sin fecha: `<carpeta_salida>/<FORMATOS[formato][0]>/<FUENTE>/sin_fecha/<video_id>.<ext>`.
- Nunca borrar archivos. Los tests nunca tocan la red.
- Clave `subtitulos_youtube` obligatoria y booleana; la vieja `subtitulos_sin_fecha` da un error que nombra la nueva.

## Review Focus

1. Sin fecha que ya está en el download archive sin archivo en `sin_fecha/`: no debe intentar bajarse (yt-dlp lo saltaría y quedaría error).
2. Movimiento con fecha: también `.info.json` y `.es.srt`; `ruta_subtitulos` debe apuntar a la ruta nueva.
3. Sin fecha que recibe fecha de otro año: `filtrado` conservando `ruta_archivo`, archivo intacto.
4. Barra de progreso: con subtítulos apagados cada audio es 1 paso (también al fallar).
5. Filas viejas `sin_fecha` con `.srt` en `subtitulos_sin_fecha/`: no se re-piden ni se rompen.

---

### Task 1: `subtitulos_youtube` reemplaza a `subtitulos_sin_fecha`

**Files:** `src/audiencias/config.py`, `src/audiencias/runner.py`, `src/audiencias/cli.py`, `config.yaml`, `config.prueba.yaml`; tests `tests/test_config.py`, `tests/test_runner.py`, `tests/test_cli.py`

- [ ] Tests (fallan): clave nueva obligatoria y booleana; clave vieja → `ConfigError` que menciona `subtitulos_youtube`; config del repo con `subtitulos_youtube is False`; `test_sin_subtitulos_youtube_no_pide_ninguno` (cero pedidos, barra TC total 1, descarga fallida avanza 1); dry-run de la CLI imprime `Subtítulos de YouTube: apagados (subtitulos_youtube: false)` y, encendidos, `Subtítulos pendientes: N consultas (~N MB)`.
- [ ] Implementar; suite verde; commit `feat: subtitulos_youtube apaga todos los pedidos de subtítulos`.

### Task 2: bajar el audio de los sin fecha

**Files:** `src/audiencias/runner.py`, `src/audiencias/consola.py`, `src/audiencias/cli.py`; tests `tests/test_runner.py`, `tests/test_consola.py`, `tests/test_cli.py`

**Interfaces:** `ruta_media_sin_fecha(carpeta_salida, formato, fuente, video_id) -> Path`; `Pendiente.fecha: date | None`.

- [ ] Tests (fallan):
  - `test_sin_fecha_se_baja_a_su_carpeta`: `audios/PJ/sin_fecha/p1.m4a`, fila `sin_fecha` con ruta, `fecha_descarga`, `fecha_publicacion`.
  - `test_sin_fecha_ya_bajado_no_se_vuelve_a_bajar`.
  - `test_sin_fecha_en_archive_sin_archivo_no_se_intenta`.
  - `test_sin_fecha_con_subtitulos_pide_el_srt_junto_al_audio`.
  - `test_sin_fecha_que_recibe_fecha_se_mueve_sin_rebajar` (m4a, info.json y srt; `ruta_subtitulos` nueva; `fecha_descarga` conservada).
  - `test_sin_fecha_que_recibe_fecha_de_otro_anio_queda_filtrado_con_su_audio`.
  - mensajes: `PJ: 2 videos → 2 para bajar (1 sin fecha) · 0 filtrados · 0 ya bajados`; dry-run con `Pendiente` sin fecha y tabla con `sin fecha`.
- [ ] Implementar (quitar `ruta_subtitulos_sin_fecha`); actualizar los tests existentes que asumían que el sin fecha no se baja; suite verde; commit `feat: los videos sin fecha se bajan a su carpeta y se mueven cuando aparece la fecha`.

### Task 3: README

- [ ] Config (`subtitulos_youtube`), árbol de salida, sección de sin fecha reescrita, sección "Tarea pendiente: transcribir con Whisper", re-ejecución. `uv run audiencias --dry-run` real → exit 0. Commit `docs: README de audio sin fecha y tarea de Whisper`.
