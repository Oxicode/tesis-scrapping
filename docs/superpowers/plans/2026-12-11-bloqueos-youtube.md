# Bloqueos de YouTube Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que una corrida nocturna espere y reintente cuando YouTube bloquea (429), en vez de quemar la cola en errores, y que los mensajes de yt-dlp salgan sin códigos de color.

**Architecture:** `youtube.py` limpia los mensajes y marca como transitorio el listado bloqueado. `runner.py` envuelve cada pedido al cliente en `_con_reintentos`, con un nivel de espera por corrida que crece y se reinicia con cada éxito. `consola.py` muestra los bloqueos en la tabla final.

**Tech Stack:** Python 3.12, yt-dlp, rich, pytest.

**Spec:** docs/superpowers/specs/2026-12-11-bloqueos-youtube-design.md

## Global Constraints

- `ESPERAS_BLOQUEO_SEG = (120, 300, 900, 1800)`; hasta 4 reintentos por pedido; nivel por corrida con tope en el último valor; un éxito lo vuelve a 0.
- Solo `ErrorYoutube` con `transitorio=True` se reintenta.
- Log: `⏸ {que}: {motivo} → reintento {n}/4 a las {HH:MM}`; estado: `YouTube bloqueó: reintento a las {HH:MM}`; la hora sale de `ahora() + espera`.
- Los tests nunca tocan la red.

## Review Focus

1. Ctrl+C durante una espera larga: debe cortar como hoy (el `dormir` real es `time.sleep`).
2. Descarga que falla a medias y se reintenta: la barra de archivo no debe quedar abierta ni duplicada.
3. Un bloqueo que no cede en toda la noche: cada video espera como máximo 4 × 30 min y no se cuenta doble como error.
4. El dry-run solo lista: el listado también reintenta, pero no hay otros pedidos.
5. Mensajes de error ya guardados en el CSV con ANSI: se reemplazan cuando el pedido vuelva a correr.

---

### Task 1: Mensajes limpios y listado transitorio (`youtube.py`)

**Files:** Modify `src/audiencias/youtube.py`; Test `tests/test_youtube.py`

**Interfaces:** Produces `limpiar_mensaje(msg: str) -> str`; `listar_canal` lanza `ErrorYoutube(..., transitorio=any(fallas transitorias))`.

- [ ] Step 1: tests (fallan):
  - `test_envolver_quita_colores_y_prefijo`: `bajar_subtitulos` con `DownloadError("\x1b[0;31mERROR:\x1b[0m Unable to download video subtitles for 'es': HTTP Error 429: Too Many Requests")` → `str(e.value) == "Unable to download video subtitles for 'es': HTTP Error 429: Too Many Requests"` y `transitorio is True`.
  - `test_logger_ytdlp_quita_colores`: `_LoggerYtdlp().warning("\x1b[0;33mWARNING:\x1b[0m algo raro")` registra `"algo raro"`.
  - `test_listar_canal_bloqueado_es_transitorio`: ambas pestañas `ErrorYoutube("HTTP Error 429", transitorio=True)` → lanza con `transitorio is True`; el test existente de ambas fallas no transitorias pasa a verificar `transitorio is False`.
- [ ] Step 2: correr → FAIL.
- [ ] Step 3: implementar (`re` para `\x1b\[[0-9;]*m` y `^(ERROR|WARNING):\s*`).
- [ ] Step 4: `uv run pytest -q` → PASS. Step 5: commit `fix: mensajes de yt-dlp sin códigos de color y listado bloqueado como transitorio`.

### Task 2: Esperar y reintentar (`runner.py`, `consola.py`)

**Files:** Modify `src/audiencias/runner.py`, `src/audiencias/consola.py`; Test `tests/test_runner.py`, `tests/test_consola.py`

**Interfaces:** Consumes `ErrorYoutube.transitorio`. Produces `Resumen.bloqueos: int = 0`, `ESPERAS_BLOQUEO_SEG`, `_Corrida._con_reintentos(accion: Callable[[], T], que: str) -> T`.

- [ ] Step 1: tests (fallan). `FakeCliente` acepta `temporales={("subs"|"audio"|"lista", id): n}` = n fallas `ErrorYoutube("HTTP Error 429", transitorio=True)` antes de funcionar. `esperas(pausas)` = pausas distintas de la pausa normal.
  - `test_bloqueo_espera_y_reintenta_el_mismo_video`: subs a1 falla 2 veces → esperas `[120, 300]`, a1 `subtitulos=descargado`, `errores == 0`, `bloqueos == 2`.
  - `test_bloqueo_que_no_cede_queda_error_y_sigue`: subs a1 y p1 fallan siempre (`fallar_subs` transitorio) → esperas `[120, 300, 900, 1800] + [1800] * 4`, ambos `subtitulos=error`, `errores == 2`, `bloqueos == 8`, y p2 igual se procesa.
  - `test_exito_reinicia_la_espera`: subs a1 y p1 fallan 1 vez → esperas `[120, 120]`.
  - `test_bloqueo_en_descarga_reintenta`: audio a1 falla 1 vez → esperas `[120]`, a1 `descargado`, el archivo abre una sola barra.
  - `test_listado_bloqueado_reintenta`: lista TC falla 1 vez → esperas `[120]` y TC se procesa.
  - `test_error_permanente_no_espera`: `fallar={"a1"}` → esperas `[]`.
  - `test_mensaje_de_bloqueo` (caplog + FakeProgreso): subs a1 falla 1 vez con ahora 10:00 → `"⏸ srt a1: ErrorYoutube: HTTP Error 429 → reintento 1/4 a las 10:02"` y estado `"YouTube bloqueó: reintento a las 10:02"`.
  - `test_tabla_resumen` incluye la fila `Bloqueos`.
- [ ] Step 2: correr → FAIL.
- [ ] Step 3: implementar `_con_reintentos` y usarlo en listar, `extraer_info`, `descargar` (dentro de la barra de archivo) y `bajar_subtitulos`; fila "Bloqueos" en `tabla_resumen`.
- [ ] Step 4: `uv run pytest -q` → PASS. Step 5: commit `feat: ante un bloqueo de YouTube el runner espera y reintenta el mismo pedido`.

### Task 3: Config y README

**Files:** Modify `config.yaml`, `README.md`

- [ ] Step 1: `pausa_entre_descargas_seg: 15`; keywords ampliadas (ya editadas en el working tree).
- [ ] Step 2: README: fila de `pausa` menciona las esperas por bloqueo; sección de uso explica `⏸` y la fila "Bloqueos".
- [ ] Step 3: `uv run audiencias --dry-run` contra la config real (solo lista) → exit 0. Step 4: commit `chore: keywords ampliadas, pausa de 15 s y README de bloqueos`.
