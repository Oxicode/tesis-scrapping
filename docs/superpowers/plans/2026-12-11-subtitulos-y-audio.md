# Subtítulos automáticos, solo audio y salida en E: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** El scraper baja solo audio (`.m4a`) por defecto, baja subtítulos en español de cada audio y de cada video sin_fecha, no repite consultas que ya resolvió y escribe todo en `/mnt/e/audiencias`.

**Architecture:** `config` suma `formato` y `subtitulos_sin_fecha` y valida que exista la carpeta de salida. `YoutubeCliente` separa las opciones base de las de formato y agrega `bajar_subtitulos`, una extracción sin descarga de media que clasifica los fallos en transitorios o permanentes. `runner` arma por fuente una cola de subtítulos (audios recién bajados, audios viejos sin `.srt`, sin_fecha) y la procesa después de las descargas. El CSV suma dos columnas.

**Tech Stack:** Python 3.12+, uv, yt-dlp 2026.11.23 como librería, PyYAML, pytest. ffmpeg y node instalados.

**Spec:** `docs/superpowers/specs/2026-12-11-subtitulos-y-audio-design.md`

## Global Constraints

- Sin dependencias nuevas. Tests sin red: todo lo de YouTube se prueba con fakes o monkeypatch de `yt_dlp.YoutubeDL`.
- Toda llamada a yt-dlp lleva `extractor_args={"youtube": {"lang": ["es"]}}` y `js_runtimes={"node": {}}`.
- Identificadores y mensajes en español, como el resto del código.
- Config estricta: `formato` y `subtitulos_sin_fecha` son obligatorias, sin default.
- `formato`: `audio` | `video`. Audio: format `ba[ext=m4a]/ba` + postprocessor `{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}`, archivo `.m4a` en `audios/`. Video: el format y `merge_output_format: mp4` actuales, archivo `.mp4` en `videos/`.
- Estimación por duración: audio 16 000 bytes/s, video 120 000 bytes/s.
- Subtítulos: `writesubtitles=True`, `writeautomaticsub=True`, `subtitleslangs=["es"]`, `subtitlesformat="srt/best"`, `skip_download=True`. Archivo esperado: `{destino_sin_ext}.es.srt`. Verificado en el código de yt-dlp 2026.11.23: el ASR original en español aparece como `es` y `es-orig`; con `["es"]` sale un solo archivo, y si el canal subió subtítulos `es` manuales, esos ganan.
- `fecha_publicacion` nunca alimenta `fecha_audiencia` ni la carpeta del año.
- Costo estimado de cada consulta de subtítulos: 1 MB.
- Salida: `config.yaml` → `/mnt/e/audiencias`, `config.prueba.yaml` → `/mnt/e/audiencias/prueba`.
- Wifi limitado: solo la Task 6 toca YouTube, y se le pregunta antes al usuario.

## Review Focus

1. **Disco E desconectado.** `/mnt/e` queda como carpeta vacía y `/mnt/e/audiencias` no existe. Se espera exit code 2 con un mensaje que mencione el disco, y nada escrito. Lo cubren el test `test_carpeta_salida_inexistente_devuelve_2` (Task 4) y `test_verificar_carpeta_salida` (Task 1).
2. **CSV viejo de 13 columnas.** Se espera que se lea y que `subtitulos` y `ruta_subtitulos` queden vacías. Lo cubre `test_csv_viejo_sin_columnas_nuevas` (Task 3).
3. **Fila `descargado` de un `.mp4` viejo, de cuando `formato` era video, sin `.srt`.** Se espera que el `.srt` quede junto al `.mp4` sin volver a bajarlo. Lo cubre `test_srt_se_pide_junto_a_un_mp4_viejo` (Task 3).
4. **El usuario borró el `.srt` pero el CSV dice `descargado`.** Se espera que se vuelva a pedir. Lo cubre `test_srt_borrado_se_vuelve_a_pedir` (Task 3).
5. **YouTube bloquea con "Sign in to confirm you’re not a bot" (con apóstrofo curvo).** Se espera que cuente como transitorio y se reintente en la siguiente corrida. Lo cubre `test_es_transitorio` (Task 2).

---

### Task 1: Config con `formato`, `subtitulos_sin_fecha` y carpeta en E

**Files:**
- Modify: `src/audiencias/config.py`
- Modify: `config.yaml`, `config.prueba.yaml`
- Test: `tests/test_config.py`, `tests/test_runner.py` (solo el fixture `cfg`)

**Interfaces:**
- Produces: `Config.formato: str`, `Config.subtitulos_sin_fecha: bool` (campos al final del dataclass, sin default). `FORMATOS: dict[str, tuple[str, str]] = {"audio": ("audios", "m4a"), "video": ("videos", "mp4")}`, que mapea el formato a (carpeta, extensión). `verificar_carpeta_salida(config: Config) -> None`, que lanza `ConfigError`.

- [ ] **Step 1: Write the failing tests** in `tests/test_config.py`

Agrega una constante `BASE = "anios: [2026]\nformato: audio\ncalidad_max: 720\nsubtitulos_sin_fecha: true\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\n"` y reescribe con ella los YAML de los tests existentes (`test_fuente_desconocida`, `test_min_mayor_que_max`). Sin eso fallarían por la clave `formato` faltante antes de llegar al error que verifican. `test_clave_faltante` sigue sin `anios`.

```python
def test_carga_config_del_repo():
    cfg = cargar_config(REPO / "config.yaml")
    # ... asserts actuales, salvo carpeta_salida ...
    assert cfg.formato == "audio" and cfg.subtitulos_sin_fecha is True
    assert cfg.carpeta_salida == Path("/mnt/e/audiencias")

def test_config_prueba_va_a_subcarpeta_de_e():
    assert cargar_config(REPO / "config.prueba.yaml").carpeta_salida == Path("/mnt/e/audiencias/prueba")

def test_formato_invalido(tmp_path):
    with pytest.raises(ConfigError, match="formato"):
        cargar_config(escribir(tmp_path, BASE.replace("formato: audio", "formato: mp3") + f"fuentes: {{TC: {FUENTE_OK}}}"))

def test_formato_faltante(tmp_path):
    with pytest.raises(ConfigError, match="formato"):
        cargar_config(escribir(tmp_path, BASE.replace("formato: audio\n", "") + f"fuentes: {{TC: {FUENTE_OK}}}"))

def test_subtitulos_sin_fecha_debe_ser_booleano(tmp_path):
    with pytest.raises(ConfigError, match="subtitulos_sin_fecha"):
        cargar_config(escribir(tmp_path, BASE.replace("subtitulos_sin_fecha: true", "subtitulos_sin_fecha: si")
                                + f"fuentes: {{TC: {FUENTE_OK}}}"))

def test_verificar_carpeta_salida(tmp_path):
    cfg = cargar_config(escribir(tmp_path, BASE + f"fuentes: {{TC: {FUENTE_OK}}}"))   # carpeta_salida: d
    with pytest.raises(ConfigError, match="disco"):
        verificar_carpeta_salida(cfg)
    (tmp_path / "d").mkdir()
    assert verificar_carpeta_salida(cfg) is None
```

- [ ] **Step 2: Run** `uv run pytest tests/test_config.py -q`. Expected: FAIL (ImportError de `verificar_carpeta_salida`).

- [ ] **Step 3: Implement in `config.py`**

Agrega `"formato"` y `"subtitulos_sin_fecha"` a `_CLAVES`, después de `"anios"`, para que `test_config_invalida_devuelve_2` siga reportando `anios` primero. Agrega también `FORMATOS`, los campos nuevos y `verificar_carpeta_salida`. Validaciones:
- `formato` fuera de `FORMATOS` → `ConfigError("formato debe ser audio o video, no '<valor>'")`.
- `subtitulos_sin_fecha` que no sea `bool` → `ConfigError("subtitulos_sin_fecha debe ser true o false")`.

Mensaje de `verificar_carpeta_salida`: `f"no existe carpeta_salida {ruta}. Créala, o revisa que el disco esté conectado"`. `cargar_config` no verifica la existencia: lo hace la CLI (Task 4), así los tests no dependen de que E: esté montado.

- [ ] **Step 4: Update the YAML configs**

En `config.yaml` y `config.prueba.yaml`:
- Agrega `formato: audio` con el comentario `# audio | video. Al cambiarlo usa otra carpeta_salida: el download archive no distingue formatos`.
- Agrega `subtitulos_sin_fecha: true` con el comentario `# bajar subtítulos de los videos sin fecha en el título (~1 MB c/u)`.
- Cambia `carpeta_salida` a `/mnt/e/audiencias` y a `/mnt/e/audiencias/prueba`.
- En `calidad_max`, aclara en el comentario que solo aplica con `formato: video`.

Crea la carpeta: `mkdir /mnt/e/audiencias/prueba`.

- [ ] **Step 5: Keep runner tests green.** En el fixture `cfg` de `tests/test_runner.py` agrega `formato="video", subtitulos_sin_fecha=False`. El comportamiento del runner no cambia hasta la Task 3.

- [ ] **Step 6: Run** `uv run pytest -q`. Expected: todo PASS.

- [ ] **Step 7: Commit**

```bash
git add src/audiencias/config.py config.yaml config.prueba.yaml tests/test_config.py tests/test_runner.py
git commit -m "feat: config con formato audio/video, subtitulos_sin_fecha y salida en el disco E"
```

---

### Task 2: Cliente de YouTube: audio, subtítulos y fallos transitorios

**Files:**
- Modify: `src/audiencias/youtube.py`
- Modify: `src/audiencias/runner.py` (solo las 2 llamadas a `tamano_estimado`), `src/audiencias/cli.py` (solo la construcción de `YoutubeCliente`)
- Test: `tests/test_youtube.py`

**Interfaces:**
- Consumes: `FORMATOS` (Task 1).
- Produces:
  - `ErrorYoutube(mensaje: str, transitorio: bool = False)`, con el atributo `.transitorio`. `str(e)` devuelve solo el mensaje: llamar a `super().__init__(mensaje)`.
  - `es_transitorio(mensaje: str) -> bool`.
  - `opciones_base() -> dict`, sin `format`.
  - `opciones_formato(formato_salida: str, calidad_max: int) -> dict`.
  - `BYTES_POR_SEG: dict[str, int] = {"audio": 16_000, "video": 120_000}`, que reemplaza a `BYTES_POR_SEG_720P`.
  - `tamano_estimado(info: dict, formato_salida: str) -> int`.
  - `YoutubeCliente(formato_salida: str, calidad_max: int, archivo_descargas: Path)`.
  - `YoutubeCliente.descargar(video_id, destino_sin_ext) -> Path`, que devuelve `.m4a` o `.mp4` según el formato.
  - `YoutubeCliente.bajar_subtitulos(video_id: str, destino_sin_ext: Path) -> tuple[Path | None, dict]`. Devuelve `None` si no hay subtítulos en español; el `dict` es el info sanitizado.

- [ ] **Step 1: Write the failing tests** in `tests/test_youtube.py`

Reescribe `test_opciones_base_fuerzan_espanol_y_node` contra `opciones_base()`: lang `es`, `node`, y que no tenga las claves `format` ni `merge_output_format`. Actualiza `cliente_con` a `YoutubeCliente("audio", 720, ...)` y `test_tamano_estimado` con el segundo argumento `"video"`. Agrega:

```python
def test_opciones_formato():
    v = opciones_formato("video", 720)
    assert v["merge_output_format"] == "mp4" and v["format"].startswith("bv*[height<=720][ext=mp4]")
    a = opciones_formato("audio", 720)
    assert a["format"] == "ba[ext=m4a]/ba"
    assert a["postprocessors"] == [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]
    assert "merge_output_format" not in a

def test_tamano_estimado_por_formato():
    assert tamano_estimado({"duration": 10}, "audio") == 160_000
    assert tamano_estimado({"duration": 10}, "video") == 1_200_000

@pytest.mark.parametrize("msg,esperado", [
    ("HTTP Error 429: Too Many Requests", True),
    ("HTTP Error 503: Service Unavailable", True),
    ("Sign in to confirm you’re not a bot. Use --cookies", True),
    ("The read operation timed out", True),
    ("[Errno 104] Connection reset by peer", True),
    ("[Errno -3] Temporary failure in name resolution", True),
    ("Private video. Sign in if you've been granted access to this video", False),
    ("Video unavailable", False),
    ("Join this channel to get access to members-only content", False),
    ("Sign in to confirm your age. This video may be inappropriate for some users.", False),
])
def test_es_transitorio(msg, esperado):
    assert es_transitorio(msg) is esperado
```

Para `bajar_subtitulos` y `descargar`, monkeypatch de `youtube.yt_dlp.YoutubeDL` con un fake. El fake es un context manager que guarda las opciones y en `extract_info` escribe los archivos que se le indiquen o lanza un error. `sanitize_info` devuelve el mismo dict.

```python
def test_bajar_subtitulos_opciones_y_ruta(monkeypatch, tmp_path):
    fake = instalar_fake(monkeypatch, escribe=[".es.srt"], info={"upload_date": "20261020", "description": "d"})
    ruta, info = YoutubeCliente("audio", 720, tmp_path / "a.txt").bajar_subtitulos("p1", tmp_path / "s" / "p1")
    assert ruta == tmp_path / "s" / "p1.es.srt" and info["upload_date"] == "20261020"
    o = fake.opciones
    assert (o["skip_download"], o["writesubtitles"], o["writeautomaticsub"]) == (True, True, True)
    assert o["subtitleslangs"] == ["es"] and o["subtitlesformat"] == "srt/best"
    assert o["outtmpl"] == {"default": f"{tmp_path / 's' / 'p1'}.%(ext)s"}
    assert "postprocessors" not in o and "download_archive" not in o

def test_bajar_subtitulos_sin_subtitulos_devuelve_none(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, escribe=[], info={})
    assert YoutubeCliente("audio", 720, tmp_path / "a.txt").bajar_subtitulos("p1", tmp_path / "p1")[0] is None

def test_bajar_subtitulos_error_transitorio(monkeypatch, tmp_path):
    instalar_fake(monkeypatch, error=DownloadError("Unable to download video subtitles for 'es': HTTP Error 429: Too Many Requests"))
    with pytest.raises(ErrorYoutube) as e:
        YoutubeCliente("audio", 720, tmp_path / "a.txt").bajar_subtitulos("p1", tmp_path / "p1")
    assert e.value.transitorio is True

def test_descargar_audio_devuelve_m4a(monkeypatch, tmp_path):
    fake = instalar_fake(monkeypatch, escribe=[".m4a"], info={})
    assert YoutubeCliente("audio", 720, tmp_path / "a.txt").descargar("a1", tmp_path / "a1") == tmp_path / "a1.m4a"
    assert fake.opciones["format"] == "ba[ext=m4a]/ba" and fake.opciones["writeinfojson"] is True
    assert "writesubtitles" not in fake.opciones   # los subtítulos van aparte: si fallan no se pierde el audio
```

`instalar_fake(monkeypatch, escribe=(), info=None, error=None)` es un helper del test que escribe, para cada sufijo `s` de `escribe`, el archivo `Path(outtmpl_default.replace(".%(ext)s", s))`.

- [ ] **Step 2: Run** `uv run pytest tests/test_youtube.py -q`. Expected: FAIL (ImportError de `opciones_formato`).

- [ ] **Step 3: Implement in `youtube.py`**

- `es_transitorio`: búsqueda case-insensitive de alguno de estos patrones: `r"http error (429|5\d\d)"`, `"not a bot"`, `"timed out"`, `"connection"`, `"temporary failure"`, `"network is unreachable"`.
- Todo `YoutubeDLError` se convierte en `ErrorYoutube(str(e), transitorio=es_transitorio(str(e)))`.
- `_extraer_flat` usa `opciones_base()`. `extraer_info` y `descargar` usan `opciones_base() | opciones_formato(...)`.
- `descargar` verifica que exista `f"{destino_sin_ext}.{FORMATOS[formato][1]}"`. Si no existe: `ErrorYoutube(f"no se generó el {ext}")`.
- `bajar_subtitulos` hace `mkdir` del padre y llama a `extract_info(url, download=True)` con las opciones de subtítulos de Global Constraints (sin `opciones_formato`). Devuelve la ruta `.es.srt` si existe o `None`, junto con el info sanitizado.

- [ ] **Step 4: Update the call sites**

- `runner.py`: `tamano_estimado(..., self.config.formato)` en sus dos usos.
- `cli.py`: `YoutubeCliente(config.formato, config.calidad_max, config.carpeta_salida / "download_archive.txt")`.

- [ ] **Step 5: Run** `uv run pytest -q`. Expected: todo PASS.

- [ ] **Step 6: Commit**

```bash
git add src/audiencias/youtube.py src/audiencias/runner.py src/audiencias/cli.py tests/test_youtube.py
git commit -m "feat: cliente con descarga de solo audio, subtítulos aparte y fallos transitorios"
```

---

### Task 3: Runner con cola de subtítulos, reintentos y columnas nuevas del CSV

**Files:**
- Modify: `src/audiencias/csv_store.py`, `src/audiencias/runner.py`
- Test: `tests/test_csv_store.py`, `tests/test_runner.py`

**Interfaces:**
- Consumes: `FORMATOS`, `Config.formato`, `Config.subtitulos_sin_fecha` (Task 1); `ErrorYoutube.transitorio`, `Cliente.bajar_subtitulos` (Task 2).
- Produces:
  - `COLUMNAS` con `"subtitulos", "ruta_subtitulos"` justo después de `"ruta_archivo"`.
  - `ruta_media(carpeta_salida: Path, formato: str, fuente: str, fecha: date, organo: str, video_id: str) -> Path`, que reemplaza a `ruta_video`.
  - `ruta_subtitulos_sin_fecha(carpeta_salida: Path, fuente: str, video_id: str) -> Path`, que devuelve `carpeta_salida/"subtitulos_sin_fecha"/fuente/video_id`.
  - `necesita_subtitulos(fila: dict[str, str], carpeta_salida: Path) -> bool`.
  - `unir_motivo(motivo: str, nota: str) -> str`, `nota_subtitulos(motivo: str) -> str`.
  - `Resumen.subtitulos: int` (bajados) y `Resumen.subtitulos_pendientes: int` (solo dry-run).
  - `Cliente` (Protocol) suma `bajar_subtitulos`.

Reglas que el runner debe cumplir (spec, secciones "Subtítulos" y "CSV"):
- **Orden por fuente:** primero las descargas, después la cola de subtítulos de esa fuente. Todo request (descarga o subtítulos) pasa por `_pausar()`, que duerme `pausa_entre_descargas_seg` salvo antes del primero.
- **Se encola** cuando:
  - (a) un audio se acaba de bajar, siempre, aunque la fila dijera `no_disponible`;
  - (b) una fila `descargado`, que ya existía o que se marcó por estar en el archive, cumple `necesita_subtitulos`. El destino es `carpeta_salida / Path(ruta_archivo).with_suffix("")`;
  - (c) un `sin_fecha` cumple `necesita_subtitulos` y `subtitulos_sin_fecha` es true. El destino es `ruta_subtitulos_sin_fecha(...)`.
- **`necesita_subtitulos`:**
  - `no_disponible` → False.
  - `descargado` y existe `carpeta_salida/ruta_subtitulos` → False.
  - Cualquier otro caso → True.
- **Resultado de cada consulta:**
  - Ruta → `subtitulos="descargado"`, `ruta_subtitulos` relativa, nota vacía, `resumen.subtitulos += 1`.
  - `None` → `"no_disponible"`, nota `"subtítulos: sin subtítulos en español"`.
  - `ErrorYoutube` transitorio u otra `Exception` → `"error"`, `resumen.errores += 1`.
  - `ErrorYoutube` no transitorio → `"no_disponible"`.
  - La nota de error es `f"subtítulos: {type(e).__name__}: {e}"`.
  - En los casos con info, si el info trae `upload_date` o `description`, se actualizan `fecha_publicacion` y `descripcion`.
  - Upsert y `guardar()` después de cada consulta.
- **Al re-evaluar una fila:** `_fila_base` conserva `subtitulos` y `ruta_subtitulos` de la fila previa, y el motivo nuevo conserva la nota previa (`unir_motivo(veredicto.motivo, nota_subtitulos(previa["motivo"]))`).
- **`estado`:** los subtítulos nunca lo cambian.
- **Dry-run:** no llama a `bajar_subtitulos`. Cada candidato a descarga más cada encolado por (b) o (c) suma 1 a `subtitulos_pendientes`.

- [ ] **Step 1: Write the failing CSV tests**

Actualiza `test_columnas_en_orden_de_la_spec` con el orden nuevo. Agrega:

```python
def test_csv_viejo_sin_columnas_nuevas(tmp_path):
    viejas = [c for c in COLUMNAS if c not in ("subtitulos", "ruta_subtitulos")]
    (tmp_path / "m.csv").write_text(",".join(viejas) + "\nTC,a,,,,,,,,videos/x.mp4,,descargado,\n", encoding="utf-8-sig")
    f = MetadataStore(tmp_path / "m.csv").get("a")
    assert (f["ruta_archivo"], f["subtitulos"], f["ruta_subtitulos"]) == ("videos/x.mp4", "", "")
```

- [ ] **Step 2: Write the failing runner tests**

En el fixture `cfg` cambia a `formato="audio", subtitulos_sin_fecha=True`. En el `FakeCliente`:
- `descargar` escribe `{destino}.m4a`.
- Agrega `self.subtitulos = []`.
- Agrega dos parámetros de construcción: `sin_subs=()` y `fallar_subs={}` (video_id → excepción).

```python
    def bajar_subtitulos(self, video_id, destino_sin_ext):
        self.subtitulos.append(video_id)
        if video_id in self.fallar_subs:
            raise self.fallar_subs[video_id]
        if video_id in self.sin_subs:
            return None, INFOS[video_id]
        srt = Path(f"{destino_sin_ext}.es.srt")
        srt.parent.mkdir(parents=True, exist_ok=True)
        srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhola\n")
        return srt, INFOS[video_id]
```

Ajusta los tests existentes a `audios/…/.m4a` y a `ruta_media`. En `test_corrida_completa`:
- `pausas == [5, 5, 5, 5]`, por el orden: bajar a1, subtítulos a1, bajar p2, subtítulos p1, subtítulos p2.
- `fake.subtitulos == ["a1", "p1", "p2"]`.
- `fake.extracciones == ["a1", "p2"]` sigue igual.

En el dry-run:
- `r.gb == pytest.approx(0.0576)`, porque son 3600 s a 16 000 B/s.
- `r.subtitulos_pendientes == 3` y `fake.subtitulos == []`.

En `test_sin_fecha_queda_marcado_sin_pedir_metadata`:
- El nombre pasa a ser `test_sin_fecha_no_pide_metadata_de_descarga`.
- `p1` no está en `fake.extracciones`.
- `p1` sí está en `fake.subtitulos`.

`test_ruta_video` pasa a ser `test_ruta_media`, que cubre `audios/…` y `videos/…`. Tests nuevos (aserciones exactas):

```python
def test_subtitulos_de_audio_y_de_sin_fecha(cfg):
    r, _, csv = correr(cfg, FakeCliente())
    a1, p1 = csv.get("a1"), csv.get("p1")
    assert (a1["subtitulos"], a1["ruta_subtitulos"]) == ("descargado", "audios/TC/2026/2026-11-24_Pleno_a1.es.srt")
    assert (p1["estado"], p1["subtitulos"], p1["ruta_subtitulos"], p1["motivo"]) == (
        "sin_fecha", "descargado", "subtitulos_sin_fecha/PJ/p1.es.srt", "sin fecha en el título")
    assert (p1["fecha_publicacion"], p1["descripcion"], p1["fecha_audiencia"]) == ("20/10/2026", "desc p1", "")
    assert r.subtitulos == 3

def test_subtitulos_sin_fecha_apagado(cfg):
    fake = FakeCliente()
    _, _, csv = correr(replace(cfg, subtitulos_sin_fecha=False), fake)
    assert fake.subtitulos == ["a1", "p2"] and csv.get("p1")["subtitulos"] == ""

def test_segunda_corrida_no_repide_subtitulos(cfg):
    correr(cfg, FakeCliente())
    fake2 = FakeCliente()
    correr(cfg, fake2)
    assert fake2.subtitulos == []

def test_no_disponible_no_se_reintenta_y_conserva_la_nota(cfg):
    correr(cfg, FakeCliente(sin_subs={"p1"}))
    fake2 = FakeCliente()
    _, _, csv = correr(cfg, fake2)
    assert "p1" not in fake2.subtitulos
    assert (csv.get("p1")["subtitulos"], csv.get("p1")["motivo"]) == (
        "no_disponible", "sin fecha en el título | subtítulos: sin subtítulos en español")

def test_borrar_la_celda_fuerza_reintento(cfg):
    correr(cfg, FakeCliente(sin_subs={"p1"}))
    csv = MetadataStore(cfg.carpeta_salida / "metadata.csv")
    csv.upsert(csv.get("p1") | {"subtitulos": ""})
    csv.guardar()
    fake2 = FakeCliente()
    correr(cfg, fake2)
    assert "p1" in fake2.subtitulos

def test_error_transitorio_se_reintenta_y_no_pierde_el_audio(cfg):
    r, _, csv = correr(cfg, FakeCliente(fallar_subs={"a1": ErrorYoutube("HTTP Error 429: Too Many Requests", transitorio=True)}))
    a1 = csv.get("a1")
    assert (a1["estado"], a1["ruta_archivo"], a1["subtitulos"]) == ("descargado", "audios/TC/2026/2026-11-24_Pleno_a1.m4a", "error")
    assert a1["motivo"] == "subtítulos: ErrorYoutube: HTTP Error 429: Too Many Requests" and r.errores == 1
    fake2 = FakeCliente()
    _, _, csv2 = correr(cfg, fake2)
    assert fake2.descargas == [] and "a1" in fake2.subtitulos
    assert (csv2.get("a1")["subtitulos"], csv2.get("a1")["motivo"]) == ("descargado", "")

def test_error_permanente_queda_no_disponible(cfg):
    r, _, csv = correr(cfg, FakeCliente(fallar_subs={"p1": ErrorYoutube("Private video", transitorio=False)}))
    assert csv.get("p1")["subtitulos"] == "no_disponible" and r.errores == 0

def test_srt_borrado_se_vuelve_a_pedir(cfg):
    correr(cfg, FakeCliente())
    (cfg.carpeta_salida / "audios/TC/2026/2026-11-24_Pleno_a1.es.srt").unlink()
    fake2 = FakeCliente()
    correr(cfg, fake2)
    assert fake2.subtitulos == ["a1"] and fake2.descargas == []

def test_srt_se_pide_junto_a_un_mp4_viejo(cfg):
    cfg.carpeta_salida.mkdir(parents=True)
    csv = MetadataStore(cfg.carpeta_salida / "metadata.csv")
    csv.upsert({"fuente": "TC", "video_id": "a1", "estado": "descargado",
                "ruta_archivo": "videos/TC/2026/2026-11-24_Pleno_a1.mp4"})
    csv.guardar()
    fake = FakeCliente()
    _, _, csv2 = correr(cfg, fake)
    assert "a1" in fake.subtitulos and "a1" not in fake.descargas
    assert csv2.get("a1")["ruta_subtitulos"] == "videos/TC/2026/2026-11-24_Pleno_a1.es.srt"

def test_sin_fecha_que_se_descarga_rebaja_el_srt_junto_al_audio(cfg):
    correr(cfg, FakeCliente())
    csv = MetadataStore(cfg.carpeta_salida / "metadata.csv")
    csv.upsert(csv.get("p1") | {"fecha_audiencia": "20/10/2026"})
    csv.guardar()
    fake2 = FakeCliente()
    _, _, csv2 = correr(cfg, fake2)
    assert fake2.descargas == ["p1"] and fake2.subtitulos == ["p1"]
    assert csv2.get("p1")["ruta_subtitulos"] == "audios/PJ/2026/2026-10-20_p1.es.srt"
```

En `test_video_en_archive_se_marca_sin_descargar` agrega `"a1" in fake.subtitulos` y la ruta `.m4a`. Agrega también los unit tests de `unir_motivo` y `nota_subtitulos`:
- `("sin fecha en el título", "subtítulos: x")` → `"sin fecha en el título | subtítulos: x"`.
- `("", "subtítulos: x")` → `"subtítulos: x"`.
- `("a | subtítulos: viejo", "subtítulos: nuevo")` → `"a | subtítulos: nuevo"`.
- `("a | subtítulos: viejo", "")` → `"a"`.
- `("subtítulos: viejo", "")` → `""`.
- `nota_subtitulos("a | subtítulos: x") == "subtítulos: x"`.
- `nota_subtitulos("a") == ""`.

- [ ] **Step 3: Run** `uv run pytest tests/test_runner.py tests/test_csv_store.py -q`. Expected: FAIL.

- [ ] **Step 4: Implement** `csv_store.COLUMNAS` y los cambios de `runner.py` según las reglas de arriba. La cola es una lista de `(video_id, destino_sin_ext)` por fuente.

- [ ] **Step 5: Run** `uv run pytest -q`. Expected: todo PASS.

- [ ] **Step 6: Commit**

```bash
git add src/audiencias/csv_store.py src/audiencias/runner.py tests/test_csv_store.py tests/test_runner.py
git commit -m "feat: subtítulos de audios y sin_fecha con reintentos, sin repetir consultas resueltas"
```

---

### Task 4: CLI: verificar la carpeta, pendientes de subtítulos y resumen

**Files:**
- Modify: `src/audiencias/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `verificar_carpeta_salida` (Task 1); `Resumen.subtitulos`, `Resumen.subtitulos_pendientes` (Task 3).

- [ ] **Step 1: Write the failing tests**

En los tests existentes agrega `monkeypatch.setattr(cli, "verificar_carpeta_salida", lambda c: None)`, porque usan `config.yaml`, que ahora apunta a E:. Con eso no dependen de que el disco esté montado.

```python
# en test_dry_run_imprime_lista_y_totales, Resumen(..., subtitulos_pendientes=8)
    assert "Subtítulos pendientes: 8 consultas (~8 MB)" in out

def test_dry_run_avisa_si_subtitulos_sin_fecha_apagado(monkeypatch, capsys, tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text((REPO / "config.yaml").read_text(encoding="utf-8")
                 .replace("subtitulos_sin_fecha: true", "subtitulos_sin_fecha: false")
                 .replace("carpeta_salida: /mnt/e/audiencias", f"carpeta_salida: {tmp_path}"), encoding="utf-8")
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", lambda c, cl, **kw: Resumen())
    assert cli.main(["--config", str(p), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Subtítulos pendientes: 0 consultas (~0 MB). subtitulos_sin_fecha: false, no incluye los sin fecha" in out

# en test_corrida_real_imprime_resumen, Resumen(..., subtitulos=3)
    assert "Evaluados: 5 | Descargados: 2 | Filtrados: 2 | Sin fecha: 1 | Subtítulos: 3 | Errores: 0" in out

def test_carpeta_salida_inexistente_devuelve_2(tmp_path, capsys):
    p = tmp_path / "c.yaml"
    p.write_text((REPO / "config.yaml").read_text(encoding="utf-8")
                 .replace("carpeta_salida: /mnt/e/audiencias", f"carpeta_salida: {tmp_path / 'no'}"), encoding="utf-8")
    assert cli.main(["--config", str(p), "--dry-run"]) == 2
    assert "disco" in capsys.readouterr().err
```

- [ ] **Step 2: Run** `uv run pytest tests/test_cli.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement**

- Llama a `verificar_carpeta_salida(config)` justo después de `cargar_config`, dentro del mismo `try`, también en `--dry-run`. Con el disco desconectado, el dry-run mostraría todo como pendiente.
- Agrega la línea de pendientes al final de `_imprimir_dry_run`, que ahora recibe también `config`.
- Agrega `Subtítulos: N` al resumen real, antes de `Errores`.

- [ ] **Step 4: Run** `uv run pytest -q`. Expected: todo PASS.

- [ ] **Step 5: Commit**

```bash
git add src/audiencias/cli.py tests/test_cli.py
git commit -m "feat: CLI verifica la carpeta de salida y reporta subtítulos"
```

---

### Task 5: README

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Update the sections listed in the spec ("README")**

- **Configuración:** documenta `formato`, `subtitulos_sin_fecha`, la carpeta en E: y la nota de usar otra `carpeta_salida` al cambiar de formato. También: si el disco no está conectado, el comando termina con un error.
- **Salida:** árbol con `/mnt/e/audiencias/`, `audios/…/*.m4a` y su `.es.srt` y `.info.json`, `subtitulos_sin_fecha/<fuente>/<id>.es.srt`. Corrige la frase de la carpeta del año: sale solo de `fecha_audiencia`.
- **Tabla de columnas:** agrega `subtitulos` (`descargado` / `no_disponible` / `error` / vacío) y `ruta_subtitulos`. Actualiza `fecha_publicacion` y `descripcion`: también se llenan en los sin_fecha a los que se les pidieron subtítulos.
- **Videos sin fecha en el título:** el paso 1 suma "abre su `.srt` y su `descripcion`, que suelen tener la fecha".
- **Re-ejecución:** explica las reglas de `subtitulos`, cómo forzar un reintento borrando la celda y que el `motivo` lleva la nota `subtítulos: …`.
- **Tiempos y espacio:** unos 58 MB por hora de audio, unos 1 MB por consulta de subtítulos y la línea de pendientes del dry-run.

- [ ] **Step 2: Verify** with `grep -n "videos/\|\.mp4\|0.42 GB" README.md`. Las únicas apariciones que deben quedar son las del modo `formato: video`.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: README para solo audio, subtítulos y salida en el disco E"
```

---

### Task 6: Aceptación en vivo (pedir permiso antes)

**Files:** ninguno.

- [ ] **Step 1: Ask the user before touching YouTube.** Usa `--fuente PJ`, porque tiene más sin_fecha y un listado más chico que el TC. El costo es el listado de PJ (778 videos), unos 20 MB de audio por audiencia de 25 min y unos 1 MB por consulta de subtítulos. Si no hay permiso, la task queda pendiente.
- [ ] **Step 2: Run** `uv run audiencias --config config.prueba.yaml --fuente PJ --dry-run`. Expected: la lista, el total en GB con audio y la línea `Subtítulos pendientes: N consultas`.
- [ ] **Step 3: Run** `uv run audiencias --config config.prueba.yaml --fuente PJ`. Expected:
  - existen `.m4a` y `.es.srt` en `/mnt/e/audiencias/prueba/audios/PJ/…`;
  - hay al menos un `.srt` en `subtitulos_sin_fecha/PJ/`, salvo que todos salgan `no_disponible`; en ese caso se anota el motivo;
  - `metadata.csv` se puede abrir.
- [ ] **Step 4: Confirm** que en el `.srt` el idioma es español y que hay un solo `.srt` por video.
- [ ] **Step 5: Run** la misma corrida otra vez. Expected: `Descargados: 0 | … | Subtítulos: 0`, sin consultas de subtítulos.
