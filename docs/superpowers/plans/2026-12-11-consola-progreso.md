# Mensajes y barra de progreso en la consola: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que la corrida muestre en todo momento qué está haciendo: un spinner al listar, una barra por fuente, una barra por archivo con bytes y velocidad, un mensaje por cada audio o subtítulo, y tablas para el dry-run y el resumen.

**Architecture:** El runner recibe un objeto `Progreso` (Protocol) y le avisa de cada paso. Los mensajes siguen saliendo por `logging`. `YoutubeCliente.descargar` reenvía los `progress_hooks` de yt-dlp a un callback. Un módulo nuevo, `consola.py`, implementa `Progreso` con `rich` (`Live` con un `Group` de dos `Progress`) y arma el logging, el banner y las tablas. El runner y sus tests no importan `rich`.

**Tech Stack:** Python 3.12+, `rich` (dependencia nueva), yt-dlp 2026.11.23, pytest.

**Spec:** `docs/superpowers/specs/2026-12-11-consola-progreso-design.md`

## Global Constraints

- Dependencia nueva: solo `rich` (`uv add rich`). El runner y `youtube.py` no importan `rich`.
- Tests sin red y sin terminal real. Los tests de la CLI mockean `cli.YoutubeCliente` y `cli.ejecutar`. Los de `consola.py` usan `Console(file=io.StringIO(), ...)`.
- Todo texto que venga de YouTube (títulos, mensajes de error) se imprime literal, nunca como markup de rich: `Text(...)` en las tablas, `RichHandler(markup=False)` y `markup=False` en los `print`.
- Mensajes exactos (los emite el runner por `log`):
  - `"{fuente}: {n} videos → {b} para bajar · {s} sin fecha · {f} filtrados · {y} ya bajados"`
  - `"✓ audio {archivo.name} ({MB:.1f} MB)"` y `"✗ audio {video_id}: {Tipo}: {msg}"`
  - `"✓ srt {srt.name}"`, `"– srt {video_id}: {detalle}"` (no_disponible) y `"✗ srt {video_id}: {Tipo}: {msg}"` (error)
  - Estados de la barra de la fuente: `"esperando {pausa:g} s"` y `"subtítulos {video_id}"`
- Banner: `"audiencias · {formato} · {carpeta_salida} · fuentes: {A, B}"`, más `" · dry-run"` cuando corresponde. Las fuentes son las activas, o la de `--fuente`.
- Total de la barra de la fuente: `2 × audios a bajar + subtítulos ya encolados`. Una descarga fallida avanza 2.
- El aviso de yt-dlp que contiene `"impersonat"` va a debug.

## Review Focus

1. **Títulos con corchetes, como `[EN VIVO]`, en la tabla del dry-run.** Se espera que salgan literales y sin `MarkupError`. Lo cubre `test_tabla_dry_run_no_interpreta_markup` (Task 3).
2. **Errores de yt-dlp con `[youtube]` en el log.** Se espera que salgan literales. Lo cubre `test_logging_no_interpreta_markup` (Task 3).
3. **Ctrl+C durante una descarga.** Se espera que la terminal quede bien y que se pueda abrir otra barra. Lo cubre `test_fuente_se_cierra_aunque_haya_excepcion` (Task 3).
4. **Salida redirigida a un archivo (sin terminal).** Se espera que no falle. Lo cubre `test_rich_progreso_sin_terminal` (Task 3).
5. **Fuente sin nada que hacer (segunda corrida).** Se espera que no se abra la barra. Lo cubre `test_sin_tareas_no_abre_barra` (Task 2).

---

### Task 1: Callback de bytes en `descargar` y aviso "impersonate" a debug

**Files:**
- Modify: `src/audiencias/youtube.py`
- Test: `tests/test_youtube.py`

**Interfaces:**
- Produces:
  - `AlAvanzar = Callable[[int, int | None], None]` en `youtube.py`.
  - `YoutubeCliente.descargar(video_id: str, destino_sin_ext: Path, al_avanzar: AlAvanzar | None = None) -> Path`.

- [ ] **Step 1: Write the failing tests**

Extiende `_FakeYDL` con un parámetro `hooks` (lista de dicts): en `extract_info` llama a cada hook de `self.opciones.get("progress_hooks", [])` con cada dict.

```python
def test_descargar_reporta_bytes(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, escribe=[".m4a"], hooks=[
        {"status": "downloading", "downloaded_bytes": 5, "total_bytes": 10},
        {"status": "downloading", "downloaded_bytes": 6, "total_bytes": None, "total_bytes_estimate": 12},
        {"status": "finished", "downloaded_bytes": 12, "total_bytes": 12}])
    vistos = []
    YoutubeCliente("audio", 720, tmp_path / "a.txt").descargar("a1", tmp_path / "a1", lambda b, t: vistos.append((b, t)))
    assert vistos == [(5, 10), (6, 12)]

def test_descargar_sin_callback_no_agrega_hooks(monkeypatch, tmp_path):
    fake = instalar_fake(monkeypatch, escribe=[".m4a"])
    YoutubeCliente("audio", 720, tmp_path / "a.txt").descargar("a1", tmp_path / "a1")
    assert "progress_hooks" not in fake.opciones

def test_aviso_impersonate_va_a_debug(caplog):
    with caplog.at_level(logging.DEBUG, logger="audiencias.youtube"):
        youtube._LoggerYtdlp().warning("The extractor specified to use impersonation for this download, but no "
                                       "impersonate target is available.")
    assert [r.levelno for r in caplog.records] == [logging.DEBUG]
```

- [ ] **Step 2: Run** `uv run pytest tests/test_youtube.py -q`. Expected: FAIL (`descargar` no acepta el tercer argumento).
- [ ] **Step 3: Implement.** El hook solo reenvía `status == "downloading"` con `(downloaded_bytes or 0, total_bytes or total_bytes_estimate)`. `_LoggerYtdlp.warning` manda a `log.debug` los mensajes que contienen `"impersonat"`, igual que hoy con `"translated fields"`.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: todo PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: descargar reporta bytes por callback y silencia el aviso de impersonate"`

---

### Task 2: El runner avisa al `Progreso` y emite los mensajes nuevos

**Files:**
- Modify: `src/audiencias/runner.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: `AlAvanzar` y `descargar(..., al_avanzar)` (Task 1).
- Produces (en `runner.py`):
  ```python
  class Progreso(Protocol):
      def listando(self, fuente: str) -> AbstractContextManager[None]: ...
      def fuente(self, fuente: str, total: int) -> AbstractContextManager[None]: ...
      def avanzar(self, pasos: int = 1) -> None: ...
      def estado(self, texto: str) -> None: ...          # "" limpia el estado
      def archivo(self, nombre: str) -> AbstractContextManager[AlAvanzar]: ...
  class SinProgreso: ...                                   # no-op, el default
  def ejecutar(..., progreso: Progreso | None = None) -> Resumen
  ```
  `Cliente.descargar` suma `al_avanzar`.

**Reglas:**
- `listando(fuente)` envuelve a `listar_canal`, también en dry-run.
- Después de evaluar se loguea la línea de conteo de la fuente. Las cifras son de esa fuente: `b` = candidatos, `s` y `f` = deltas de `resumen.sin_fecha` y `resumen.filtrados`, `y` = el resto.
- Solo si no es dry-run y `total > 0` se abre `fuente(fuente, total)` y dentro se procesan descargas y subtítulos.
- `archivo(f"{destino.name}.{ext}")` envuelve solo la llamada a `descargar`. Al terminar bien → `avanzar(1)`. Si falla `extraer_info` o `descargar` → `avanzar(2)`.
- Cada consulta de subtítulos: `estado(f"subtítulos {video_id}")`, después `avanzar(1)` y `estado("")`.
- `_pausar` pone `estado(f"esperando {pausa:g} s")` antes de dormir y `estado("")` después.
- Se borran los logs `"%d videos listados"`, `"descargando…"` y `"descargado…"`, que ahora cubren la línea de conteo, la barra y `✓ audio`.

- [ ] **Step 1: Write the failing tests**

`FakeCliente.descargar(self, video_id, destino_sin_ext, al_avanzar=None)` llama a `al_avanzar(1, 1)` si viene. `FakeProgreso` (en el test) registra eventos:

```python
class FakeProgreso:
    def __init__(self):
        self.eventos = []
    @contextmanager
    def listando(self, fuente):
        self.eventos.append(("listando", fuente)); yield
    @contextmanager
    def fuente(self, fuente, total):
        self.eventos.append(("fuente", fuente, total)); yield; self.eventos.append(("fin", fuente))
    def avanzar(self, pasos=1):
        self.eventos.append(("avanzar", pasos))
    def estado(self, texto):
        if texto: self.eventos.append(("estado", texto))
    @contextmanager
    def archivo(self, nombre):
        self.eventos.append(("archivo", nombre)); yield lambda b, t: self.eventos.append(("bytes", b, t))

def sin_estados(eventos):
    return [e for e in eventos if e[0] != "estado"]

def test_progreso_de_una_corrida(cfg):
    p = FakeProgreso()
    ejecutar(cfg, FakeCliente(), dormir=lambda s: None, progreso=p)
    assert sin_estados(p.eventos) == [
        ("listando", "TC"), ("fuente", "TC", 2), ("archivo", "2026-11-24_Pleno_a1.m4a"), ("bytes", 1, 1),
        ("avanzar", 1), ("avanzar", 1), ("fin", "TC"),
        ("listando", "PJ"), ("fuente", "PJ", 3), ("archivo", "2026-10-15_p2.m4a"), ("bytes", 1, 1),
        ("avanzar", 1), ("avanzar", 1), ("avanzar", 1), ("fin", "PJ")]
    assert ("estado", "esperando 5 s") in p.eventos and ("estado", "subtítulos p1") in p.eventos

def test_descarga_fallida_avanza_dos(cfg):
    p = FakeProgreso()
    ejecutar(cfg, FakeCliente(fallar={"a1"}), dormir=lambda s: None, progreso=p)
    assert sin_estados(p.eventos)[:4] == [("listando", "TC"), ("fuente", "TC", 2), ("avanzar", 2), ("fin", "TC")]

def test_sin_tareas_no_abre_barra(cfg):
    correr(cfg, FakeCliente())
    p = FakeProgreso()
    ejecutar(cfg, FakeCliente(), dormir=lambda s: None, progreso=p)
    assert p.eventos == [("listando", "TC"), ("listando", "PJ")]

def test_dry_run_solo_lista(cfg):
    p = FakeProgreso()
    ejecutar(cfg, FakeCliente(), dry_run=True, progreso=p)
    assert p.eventos == [("listando", "TC"), ("listando", "PJ")]

def test_mensajes(cfg, caplog):
    with caplog.at_level(logging.INFO, logger="audiencias.runner"):
        correr(cfg, FakeCliente(sin_subs={"p1"}, fallar_subs={"p2": ErrorYoutube("HTTP Error 429", transitorio=True)}))
    msgs = [r.getMessage() for r in caplog.records]
    assert "TC: 3 videos → 1 para bajar · 0 sin fecha · 2 filtrados · 0 ya bajados" in msgs
    assert "PJ: 2 videos → 1 para bajar · 1 sin fecha · 0 filtrados · 0 ya bajados" in msgs
    assert "✓ audio 2026-11-24_Pleno_a1.m4a (0.0 MB)" in msgs and "✓ srt 2026-11-24_Pleno_a1.es.srt" in msgs
    assert "– srt p1: sin subtítulos en español" in msgs and "✗ srt p2: ErrorYoutube: HTTP Error 429" in msgs

def test_mensaje_de_audio_fallido(cfg, caplog):
    with caplog.at_level(logging.INFO, logger="audiencias.runner"):
        correr(cfg, FakeCliente(fallar={"a1"}))
    assert "✗ audio a1: ErrorYoutube: Video unavailable" in [r.getMessage() for r in caplog.records]
```

- [ ] **Step 2: Run** `uv run pytest tests/test_runner.py -q`. Expected: FAIL (`ejecutar` no acepta `progreso`).
- [ ] **Step 3: Implement** según las reglas. `SinProgreso` usa `contextlib.nullcontext()` y `archivo` devuelve `nullcontext(lambda b, t: None)`.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: todo PASS. Los tests existentes no cambian, porque el default es `SinProgreso`.
- [ ] **Step 5: Commit** `git commit -m "feat: el runner informa su progreso y emite mensajes por audio y subtítulo"`

---

### Task 3: Consola con `rich` y CLI

**Files:**
- Create: `src/audiencias/consola.py`, `tests/test_consola.py`
- Modify: `src/audiencias/cli.py`, `tests/test_cli.py`, `pyproject.toml` + `uv.lock` (con `uv add rich`), `README.md` (sección Uso)

**Interfaces:**
- Consumes: `Progreso`, `Resumen`, `Pendiente` (Task 2); `AlAvanzar` (Task 1); `Config`.
- Produces (en `consola.py`):
  - `crear_consola() -> Console`.
  - `configurar_logging(consola: Console) -> None`. Usa `logging.basicConfig(level=INFO, format="%(message)s", handlers=[RichHandler(console=consola, show_path=False, markup=False)], force=True)`.
  - `class RichProgreso` (implementa `Progreso`), con `__init__(self, consola: Console)`.
  - `banner(config: Config, fuente: str | None, dry_run: bool) -> str`.
  - `tabla_dry_run(pendientes: list[Pendiente]) -> Table`, con columnas Fuente, Fecha, Duración y Título.
  - `tabla_resumen(r: Resumen) -> Table`, con filas Evaluados, Descargados, Filtrados, Sin fecha, Subtítulos y Errores.

**`RichProgreso`:**
- `listando` usa `consola.status(f"{fuente}: listando canal…")`.
- `fuente` abre un `Live(Group(barra_fuente, barra_archivo), console=consola)`. La barra de la fuente usa `SpinnerColumn, TextColumn("{task.description}"), BarColumn, MofNCompleteColumn, TimeElapsedColumn`. La del archivo usa `TextColumn("  ⬇ {task.description}"), BarColumn, DownloadColumn, TransferSpeedColumn, TimeRemainingColumn`. El `Live` se cierra en `finally`.
- `estado` cambia la descripción a `fuente` o a `f"{fuente} · {texto}"`.
- `archivo` agrega una tarea con `total=None`; el callback hace `update(completed=b, total=t)` y la tarea se quita al salir. Fuera de un `fuente` abierto, `archivo` y `avanzar` no hacen nada.

- [ ] **Step 1: Add dependency** `uv add rich`. Expected: `rich` en `pyproject.toml`.
- [ ] **Step 2: Write the failing tests** in `tests/test_consola.py`. El helper `consola_falsa(terminal=True)` devuelve `Console(file=io.StringIO(), force_terminal=terminal, width=120)`.

```python
def test_banner(cfg_repo):   # cargar_config(REPO / "config.yaml")
    assert banner(cfg_repo, None, False) == "audiencias · audio · /mnt/e/audiencias · fuentes: TC, JNE, PJ"
    assert banner(cfg_repo, "PJ", True) == "audiencias · audio · /mnt/e/audiencias · fuentes: PJ · dry-run"

def test_tabla_dry_run_no_interpreta_markup():
    c = consola_falsa(terminal=False)
    c.print(tabla_dry_run([Pendiente("PJ", "x", date(2026, 1, 9), "[EN VIVO] Audiencia [/b]", 1800, 1)]))
    out = c.file.getvalue()
    assert "[EN VIVO] Audiencia [/b]" in out and "09/01/2026" in out and "30 min" in out

def test_tabla_resumen():
    c = consola_falsa(terminal=False)
    c.print(tabla_resumen(Resumen(evaluados=5, descargados=2, subtitulos=3)))
    lineas = c.file.getvalue().splitlines()
    assert any("Descargados" in l and " 2 " in l for l in lineas) and any("Subtítulos" in l and " 3 " in l for l in lineas)

def test_logging_no_interpreta_markup():
    c = consola_falsa(terminal=False)
    configurar_logging(c)
    logging.getLogger("audiencias.x").error("✗ audio a1: ErrorYoutube: [youtube] a1: Video unavailable")
    assert "[youtube] a1: Video unavailable" in c.file.getvalue()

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

def test_fuente_se_cierra_aunque_haya_excepcion():
    p = RichProgreso(consola_falsa())
    with pytest.raises(KeyboardInterrupt):
        with p.fuente("TC", 1):
            raise KeyboardInterrupt
    with p.fuente("TC", 1):   # no "Only one live display may be active at once"
        p.avanzar()
```

En `tests/test_cli.py`:
- El dry-run ya no busca la línea con tabs. Ahora: `"24/11/2026" in out`, `"30 min" in out`, `"Audiencia Pública de Pleno" in out` y el banner `"audiencias · audio · /mnt/e/audiencias · fuentes: TC · dry-run" in out`. Las líneas de totales siguen iguales.
- `test_corrida_real_imprime_resumen` busca la fila `Descargados` con ` 2 ` y la fila `Subtítulos` con ` 3 `.
- Agrega `test_cli_pasa_un_rich_progreso`: el `fake_ejecutar` captura `kw["progreso"]` y verifica `isinstance(..., RichProgreso)`.

- [ ] **Step 3: Run** `uv run pytest tests/test_consola.py tests/test_cli.py -q`. Expected: FAIL (no existe `audiencias.consola`).
- [ ] **Step 4: Implement** `consola.py` y los cambios en `cli.py`:
  - `crear_consola` y `configurar_logging` reemplazan a `basicConfig`.
  - Después de `verificar_carpeta_salida`: `consola.print(banner(...), markup=False, soft_wrap=True)`.
  - `ejecutar(..., progreso=RichProgreso(consola))`.
  - El dry-run imprime la tabla y después las líneas de totales con `markup=False`.
  - La corrida real imprime `tabla_resumen`.
- [ ] **Step 5: README.** En la sección Uso, una línea: "Mientras corre muestra un spinner al listar cada canal, una barra por fuente y otra por archivo (MB, velocidad, tiempo restante), y una línea por cada audio y subtítulo. Si rediriges la salida a un archivo, las barras no se animan."
- [ ] **Step 6: Run** `uv run pytest -q` y `uvx pyflakes src tests`. Expected: todo PASS, sin avisos.
- [ ] **Step 7: Smoke test visual, sin red.** `uv run audiencias --config /tmp/lote/config.yaml --dry-run` usa red (lista canales). En su lugar corre un script en `/tmp` que use `RichProgreso(crear_consola())` con un `FakeCliente` mínimo, y mira la salida. Expected: banner, spinner, barras y mensajes visibles, sin errores.
- [ ] **Step 8: Commit** `git commit -m "feat: consola con rich: barras de progreso, mensajes en color y tablas"`

---

### Task 4: Verificación en vivo (lote pequeño)

- [ ] **Step 1: Run** con una copia de `/tmp/lote/config.yaml` que tenga `carpeta_salida: /tmp/lote/salida2`. Crea esa carpeta antes y no borres nada en E:. Expected:
  - el banner;
  - el spinner de JNE y PJ;
  - la línea de conteo;
  - la barra de la fuente y la del archivo, con MB y velocidad;
  - `✓ audio …`, `✓ srt …` (3) y la tabla de resumen con `Descargados 1`, `Subtítulos 3`, `Errores 0`;
  - sin el aviso de impersonate.
- [ ] **Step 2: Run** la misma config otra vez, redirigida: `... > /tmp/lote/sin_tty.log 2>&1`. La segunda corrida no baja nada, pero muestra banner, conteos y tabla. Expected: el archivo tiene los mensajes y la tabla, sin secuencias de animación repetidas.
