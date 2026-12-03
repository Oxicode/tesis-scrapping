# Scraper de audiencias públicas: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** CLI en Python que lista los canales de YouTube del TC, el JNE y el PJ, filtra las audiencias por keywords, año y duración, descarga las que pasan y registra cada video evaluado en `data/metadata.csv`.

**Architecture:** Los módulos puros (config, fechas, filtros, CSV) se testean sin red. Todo acceso a YouTube pasa por `YoutubeCliente`, un wrapper de yt-dlp. `runner.ejecutar` orquesta el flujo y recibe el cliente por inyección, así los tests usan un fake. `cli.main` conecta las piezas.

**Tech Stack:** Python 3.12, uv, yt-dlp[default] como librería, PyYAML, pytest. ffmpeg y node v24 ya están instalados en la máquina.

**Spec:** `PROMPT_scraper_audiencias.md`

## Global Constraints

- Python `>=3.12`. Proyecto gestionado con `uv` (`uv sync`, `uv run ...`).
- Dependencias runtime: `yt-dlp[default]>=2026.11.23`, `pyyaml>=6`. Dev: `pytest>=8`. No agregar otras.
- yt-dlp se usa como librería. No usar la YouTube Data API.
- Toda llamada a yt-dlp lleva `extractor_args={"youtube": {"lang": ["es"]}}`. Sin esto YouTube devuelve algunos títulos traducidos al inglés ("Broadcast | Program # 42 | Constitutional News") y el filtro de keywords los descarta en silencio.
- Toda llamada a yt-dlp lleva `js_runtimes={"node": {}}`. La máquina tiene node, no deno, y sin JS runtime yt-dlp pierde formatos.
- URLs de canal: `https://www.youtube.com/channel/<ID>/streams` y `https://www.youtube.com/channel/<ID>/videos`. IDs: TC `UCsJUUlnSgzaIFeA_ZAyz4lA`, JNE `UCxWXQ1Ma8gHkMRxtOMc6K_Q`, PJ `UCvCLoltBg5y32b0oBG8j0EQ`.
- Keywords: comparación por substring, sin distinguir mayúsculas ni tildes.
- CSV: `<carpeta_salida>/metadata.csv`, encoding `utf-8-sig`, 13 columnas en el orden de la spec.
- Fechas en `dd/mm/yyyy`. `fecha_descarga` en `dd/mm/yyyy HH:MM`.
- Formato de video, con `H = calidad_max`: `bv*[height<=H][ext=mp4]+ba[ext=m4a]/b[height<=H][ext=mp4]/bv*[height<=H]+ba/b[height<=H]` y `merge_output_format="mp4"`.
- Los unit tests no usan red. Solo la Task 8 toca YouTube.
- Identificadores en español, con el vocabulario de la spec (`fuente`, `titulo`, `motivo`, ...).

## Datos verificados contra YouTube (02/12/2026, yt-dlp 2026.11.23)

- El listado flat trae `id`, `title`, `duration` y `live_status` (este último solo en `/streams`). **No trae `upload_date` ni `description`.**
- La extracción completa trae `upload_date` (`"20261201"`), `description`, `duration`, `live_status` y `filesize_approx`, y resuelve el formato 398 (mp4 720p) + 140 (m4a). A 720p son unos 116 KB/s, o 0.42 GB por hora de video.
- Videos por canal, sumando ambas pestañas sin duplicados: TC 3539, JNE 825, PJ 778.
- Con la config por defecto hay candidatos de 2026 entre 10 y 60 min en las 3 fuentes (TC 3, JNE unos 30, PJ unos 10).

## Decisiones de diseño (donde la spec es ambigua)

1. La carpeta del año es el año de la **fecha efectiva**: la del título, o la de publicación si el título no trae fecha. El ejemplo `PJ/2026/2025-10-24_<id>.mp4` de la spec es inconsistente; el resultado correcto es `PJ/2025/2025-10-24_<id>.mp4`.
2. Nombre de archivo: `{yyyy-mm-dd}_{organo}_{video_id}`, con los espacios del órgano cambiados por `-` (`Sala-Primera`). Sin órgano queda `{yyyy-mm-dd}_{video_id}`.
3. Extracción completa (unos 2 s por video) solo cuando (a) el título no trae fecha y las reglas 1 a 3 pasaron, o (b) el video pasó todos los filtros. En las demás filas, `fecha_publicacion` y `descripcion` quedan vacías.
4. El CSV sirve de cache: si una fila ya tiene `fecha_publicacion`, ese video no se vuelve a extraer.
5. Las filas `descargado` no se re-evalúan. Las filas `filtrado` y `error` se re-evalúan en cada corrida, así un cambio de config se aplica y los errores se reintentan.
6. `--dry-run` no escribe nada: ni CSV, ni archive, ni carpetas.
7. `ruta_archivo` es relativa a `carpeta_salida`, en formato POSIX: `videos/TC/2026/2026-11-24_Pleno_<id>.mp4`.
8. Si `carpeta_salida` es relativa, se resuelve contra la carpeta del archivo de config.
9. Una fuente inactiva no se lista y no genera filas. `evaluar` implementa igual la regla 1.
10. El download archive vive en `<carpeta_salida>/download_archive.txt`. Si un video que pasa los filtros ya está en el archive pero no tiene fila `descargado` (por ejemplo, porque se borró el CSV), se marca `descargado` sin volver a descargarlo.
11. La pausa va antes de cada descarga, excepto la primera de la corrida.
12. Si falla un video, en la extracción o en la descarga, con cualquier `Exception`, se registra como `error` con `motivo = "<NombreDeLaExcepción>: <mensaje>"` y la corrida sigue. `KeyboardInterrupt` sí la detiene.

### Motivos (texto exacto)

| Regla | `motivo` |
|---|---|
| 1 | `fuente inactiva` |
| 2 | `título con keyword excluida: <kw tal como está en la config>` / `título sin keyword de inclusión`. **Se revisa `excluir` antes que `incluir`**: el título real del Noticiero no contiene "Audiencia Pública", y la spec dice que se filtra por la keyword excluida |
| 3 | `transmisión en vivo` (`is_live`, `post_live`) / `transmisión programada` (`is_upcoming`) / `duración 0 o desconocida` |
| 4 | `año <yyyy> no está en anios` / `sin fecha` (sin fecha en el título ni de publicación) |
| 5 | `duración <min con 1 decimal> min fuera de [<min>, <max>]`, con min y max en formato `:g`. Ej.: `duración 4.3 min fuera de [10, 60]` |

## Review Focus

1. **Títulos traducidos al inglés.** Si se pierde `lang=es`, el filtro descarta todo sin avisar. Test: `test_opciones_base_fuerzan_espanol_y_node` (Task 5).
2. **Formatos de fecha reales que la spec no lista** (`dd/mm/yy`, `dd_ mm _yy`, `del 2021`, `05 10 2022`, `Sala1`). Sin ellos, el filtro de año usa una fecha equivocada. Tests: lista `REALES` (Task 2).
3. **Corrida interrumpida** (Ctrl+C o corte de red) a mitad de las descargas. El CSV debe conservar lo ya descargado y no quedar corrupto. Tests: `test_guardar_no_deja_temporales` (Task 4) y `test_interrupcion_conserva_lo_ya_descargado` (Task 6).
4. **Re-correr después de cambiar la config** (por ejemplo, subir `duracion_max_min` del TC). Los videos antes filtrados se descargan y los ya descargados no se repiten. Test: `test_reevalua_filtrados_si_cambia_la_config` (Task 6).
5. **Fallas fuera de la descarga**: un video privado o un bot check al pedir la fecha de publicación, o un canal sin pestaña `/streams`. Se registra el error y la corrida sigue. Tests: `test_error_al_pedir_fecha_de_publicacion` (Task 6) y `test_listar_canal_si_falla_una_pestana_sigue` (Task 5).

## File Structure

```
pyproject.toml            # deps, script `audiencias`, pytest config
config.yaml               # config de la spec
config.prueba.yaml        # config acotada para la prueba de aceptación (Task 8)
README.md
.gitignore
src/audiencias/
  __init__.py
  __main__.py             # python -m audiencias
  config.py               # CANALES, FuenteConfig, Config, ConfigError, cargar_config
  texto.py                # normalizar
  fechas.py               # parse_fecha_titulo, parse_organo, conversiones de fecha
  filtros.py              # VideoPlano, Veredicto, evaluar
  csv_store.py            # COLUMNAS, MetadataStore
  youtube.py              # ErrorYoutube, opciones_base, formato, leer_archive, tamano_estimado, YoutubeCliente
  runner.py               # Pendiente, Resumen, ruta_video, ejecutar
  cli.py                  # construir_parser, main
tests/
  test_config.py  test_fechas.py  test_filtros.py  test_csv_store.py
  test_youtube.py  test_runner.py  test_cli.py
```

---

### Task 1: Scaffolding y carga de config

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `config.yaml`, `src/audiencias/__init__.py` (vacío), `src/audiencias/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  ```python
  CANALES: dict[str, str]  # {"TC": "UCsJUUlnSgzaIFeA_ZAyz4lA", "JNE": "UCxWXQ1Ma8gHkMRxtOMc6K_Q", "PJ": "UCvCLoltBg5y32b0oBG8j0EQ"}
  class ConfigError(ValueError): ...
  @dataclass(frozen=True)
  class FuenteConfig:
      activa: bool; duracion_min_min: float; duracion_max_min: float
      incluir: tuple[str, ...]; excluir: tuple[str, ...]
  @dataclass(frozen=True)
  class Config:
      anios: tuple[int, ...]; calidad_max: int; pausa_entre_descargas_seg: float
      carpeta_salida: Path              # absoluta
      fuentes: dict[str, FuenteConfig]  # en el orden del YAML
  def cargar_config(ruta: Path) -> Config
  ```

- [ ] **Step 1: Crear el scaffolding**

`pyproject.toml`: `name = "audiencias"`, `version = "0.1.0"`, `requires-python = ">=3.12"`, las dependencias de Global Constraints, `[project.scripts] audiencias = "audiencias.cli:main"`, `[dependency-groups] dev = ["pytest>=8"]`, build backend `hatchling` con `[tool.hatch.build.targets.wheel] packages = ["src/audiencias"]`, y `[tool.pytest.ini_options] testpaths = ["tests"]`.
`.gitignore`: `.venv/`, `__pycache__/`, `.pytest_cache/`, `data/`, `data_prueba/`.
`config.yaml`: el bloque YAML de la sección "Configuración" de la spec, copiado literal.

```bash
git init && uv sync
```
Expected: se crean `.venv/` y `uv.lock` sin errores.

- [ ] **Step 2: Escribir los tests que fallan**

```python
from pathlib import Path
import pytest
from audiencias.config import CANALES, ConfigError, cargar_config

REPO = Path(__file__).resolve().parent.parent
FUENTE_OK = "{activa: true, duracion_min_min: 10, duracion_max_min: 60, incluir: [a], excluir: []}"

def escribir(tmp_path, texto):
    p = tmp_path / "c.yaml"
    p.write_text(texto, encoding="utf-8")
    return p

def test_carga_config_del_repo():
    cfg = cargar_config(REPO / "config.yaml")
    assert cfg.anios == (2026,) and cfg.calidad_max == 720 and cfg.pausa_entre_descargas_seg == 5
    assert list(cfg.fuentes) == ["TC", "JNE", "PJ"]
    assert cfg.fuentes["TC"].excluir == ("Noticiero",)
    assert cfg.fuentes["PJ"].incluir[2] == "prisión preventiva"
    assert cfg.carpeta_salida == REPO / "data"

def test_canales():
    assert CANALES == {"TC": "UCsJUUlnSgzaIFeA_ZAyz4lA", "JNE": "UCxWXQ1Ma8gHkMRxtOMc6K_Q",
                       "PJ": "UCvCLoltBg5y32b0oBG8j0EQ"}

def test_fuente_desconocida(tmp_path):
    p = escribir(tmp_path, f"anios: [2026]\ncalidad_max: 720\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\nfuentes: {{XX: {FUENTE_OK}}}")
    with pytest.raises(ConfigError, match="XX"):
        cargar_config(p)

def test_clave_faltante(tmp_path):
    p = escribir(tmp_path, f"calidad_max: 720\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\nfuentes: {{TC: {FUENTE_OK}}}")
    with pytest.raises(ConfigError, match="anios"):
        cargar_config(p)

def test_min_mayor_que_max(tmp_path):
    malo = FUENTE_OK.replace("duracion_min_min: 10", "duracion_min_min: 90")
    p = escribir(tmp_path, f"anios: [2026]\ncalidad_max: 720\npausa_entre_descargas_seg: 1\ncarpeta_salida: d\nfuentes: {{TC: {malo}}}")
    with pytest.raises(ConfigError, match="duracion"):
        cargar_config(p)
```

- [ ] **Step 3: Correr y verificar que fallan**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL con `ModuleNotFoundError: No module named 'audiencias.config'`

- [ ] **Step 4: Implementar `cargar_config(ruta: Path) -> Config` en `src/audiencias/config.py`**

`yaml.safe_load`. Revisa las claves en este orden: `anios`, `calidad_max`, `pausa_entre_descargas_seg`, `carpeta_salida`, `fuentes`. `ConfigError` debe nombrar la primera clave faltante, la fuente desconocida o la fuente con `duracion_min_min > duracion_max_min`. También falla si `anios` está vacío. `carpeta_salida = (ruta.resolve().parent / valor).resolve()`.

- [ ] **Step 5: Correr y verificar que pasan**

Run: `uv run pytest tests/test_config.py -v`
Expected: 5 passed

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock .gitignore config.yaml PROMPT_scraper_audiencias.md docs/ src/ tests/
git commit -m "feat: scaffolding y carga de config"
```

---

### Task 2: Parser de fechas y órgano

**Files:**
- Create: `src/audiencias/texto.py`, `src/audiencias/fechas.py`
- Test: `tests/test_fechas.py`

**Interfaces:**
- Produces:
  ```python
  def normalizar(s: str) -> str                    # texto.py: NFD, sin marcas Mn, casefold, espacios colapsados, strip
  def parse_fecha_titulo(titulo: str) -> date | None
  def parse_organo(fuente: str, titulo: str) -> str  # "Pleno" | "Sala Primera" | "Sala Segunda" | ""
  def a_ddmmyyyy(d: date | None) -> str             # None -> ""
  def desde_ddmmyyyy(s: str) -> date | None         # "" o inválida -> None
  def desde_upload_date(s: str | None) -> date | None  # "20261201" -> date(2026, 12, 1)
  ```

- [ ] **Step 1: Escribir los tests que fallan**

```python
from datetime import date
import pytest
from audiencias.texto import normalizar
from audiencias.fechas import (a_ddmmyyyy, desde_ddmmyyyy, desde_upload_date,
                               parse_fecha_titulo, parse_organo)

SPEC = [
    ("Transmisión | 🎥📡📶 Audiencia Pública de Sala Primera, Lima 01 de diciembre de 2026 🎥📡📶 | 9:00 A. M.", "TC", "01/12/2026", "Sala Primera"),
    ("Transmisión | 🎥📡📶 Audiencia Pública de Pleno, Lima 24 de noviembre de 2026 🎥📡📶 | 9:15 A. M.", "TC", "24/11/2026", "Pleno"),
    ("Transmisión | 🎥📡📶 Audiencia Pública de Sala Segunda, Lima 4 de noviembre de 2026 🎥📡📶 | 9:15 A. M", "TC", "04/11/2026", "Sala Segunda"),
    ("18 de Agosto 2026 _Audiencia Pública 9:30 AM", "JNE", "18/08/2026", "Pleno"),
    ("🔴#EnVivo | JUICIO ORAL CONTRA <NOMBRE> Y OTROS", "PJ", "", ""),
]
# Títulos reales de los canales, en formatos que la spec no lista
REALES = [
    ("Transmisión | 🎥📶 Audiencia Pública de Pleno, Lima 16 de setiembre de 2026 🎥📡📶 | 2do Turno", "TC", "16/09/2026", "Pleno"),
    ("Transmisión | 🎥📡📶Audiencia Pública unipersonal de Sala Primera, Lima 09 de julio de 2026🗓️", "TC", "09/07/2026", "Sala Primera"),
    ("04 de Octubre del 2021 Audiencia Pública", "JNE", "04/10/2021", "Pleno"),
    ("23 de Septiembre del 2021 Audiencia Pública", "JNE", "23/09/2021", "Pleno"),
    ("Audiencia Pública del Tribunal Constitucional de Sala1 01-09-2014", "TC", "01/09/2014", "Sala Primera"),
    ("Audiencia Pública de Sala 2 - 02-12-2015", "TC", "02/12/2015", "Sala Segunda"),
    ("Audiencia Pública de Sala 1_Lima_ 10-07-2019", "TC", "10/07/2019", "Sala Primera"),
    ("🎥 Audiencia Pública Remota de Sala Segunda 05 10 2022", "TC", "05/10/2022", "Sala Segunda"),
    ("27/07/18 Audiencia Pública- HD - 11:00 a.m.", "JNE", "27/07/2018", "Pleno"),
    ("05_ 08 _21 AUDIENCIA PÚBLICA", "JNE", "05/08/2021", "Pleno"),
    ("23 _07 _21 AUDIENCIA PÚBLICA", "JNE", "23/07/2021", "Pleno"),
    ("PLENO DEL TC SESIONARÁ EN AUDIENCIA PÚBLICA EL JUEVES 1 DE JUNIO Y VERÁ", "TC", "", "Pleno"),
]

@pytest.mark.parametrize("titulo,fuente,fecha,organo", SPEC + REALES)
def test_fecha_y_organo(titulo, fuente, fecha, organo):
    assert a_ddmmyyyy(parse_fecha_titulo(titulo)) == fecha
    assert parse_organo(fuente, titulo) == organo

def test_fecha_imposible_se_ignora():
    assert parse_fecha_titulo("Audiencia 31 de febrero de 2026") is None

def test_normalizar():
    assert normalizar("  AUDIENCIA   PÙBLICA de Prisión ") == "audiencia publica de prision"

def test_conversiones():
    assert desde_upload_date("20261201") == date(2026, 12, 1)
    assert desde_upload_date(None) is None
    assert desde_ddmmyyyy("24/11/2026") == date(2026, 11, 24)
    assert desde_ddmmyyyy("") is None
    assert a_ddmmyyyy(None) == ""
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `uv run pytest tests/test_fechas.py -v`
Expected: FAIL con `ModuleNotFoundError`

- [ ] **Step 3: Implementar `normalizar` en `texto.py`, y `parse_fecha_titulo` y `parse_organo` en `fechas.py`**

`parse_fecha_titulo` trabaja sobre `normalizar(titulo)` y prueba 3 patrones en este orden. Con cada uno recorre todas las coincidencias (`finditer`) y devuelve la primera que forme una `date` válida:
1. Textual: `(?<!\d)(\d{1,2})\s+de\s+(MES)\s+(?:del?\s+)?(\d{4})(?!\d)`, donde `MES` es `enero|febrero|marzo|abril|mayo|junio|julio|agosto|setiembre|septiembre|octubre|noviembre|diciembre`.
2. Numérico con año de 4 dígitos: `(?<!\d)(\d{1,2})\s*[-/_.\s]\s*(\d{1,2})\s*[-/_.\s]\s*(\d{4})(?!\d)`, en orden día, mes, año.
3. Igual al 2, pero con año `(\d{2})(?!\d)` → `2000 + yy`.

El orden importa: en `Sala 2 - 02-12-2015`, el patrón de 2 dígitos aplicado primero leería 02/02/2012.

`parse_organo`: si `fuente == "JNE"` devuelve `"Pleno"`; si es `"PJ"`, `""`. Para el TC aplica estas regex sobre el título normalizado, en orden: `sala\s*(?:primera|1(?!\d))` → `Sala Primera`, `sala\s*(?:segunda|2(?!\d))` → `Sala Segunda`, `pleno` → `Pleno`. Si ninguna coincide, `""`.

- [ ] **Step 4: Correr y verificar que pasan**

Run: `uv run pytest tests/test_fechas.py -v`
Expected: 20 passed

- [ ] **Step 5: Commit**

```bash
git add src/audiencias/texto.py src/audiencias/fechas.py tests/test_fechas.py
git commit -m "feat: parser de fecha y órgano desde el título"
```

---

### Task 3: Reglas de filtrado

**Files:**
- Create: `src/audiencias/filtros.py`
- Test: `tests/test_filtros.py`

**Interfaces:**
- Consumes: `normalizar`, `parse_fecha_titulo` (Task 2), `FuenteConfig` (Task 1)
- Produces:
  ```python
  @dataclass(frozen=True)
  class VideoPlano:
      fuente: str; video_id: str; titulo: str
      duracion_seg: int | None; live_status: str | None
  @dataclass(frozen=True)
  class Veredicto:
      pasa: bool; motivo: str          # "" si pasa
      fecha_efectiva: date | None      # fecha usada en la regla 4
  def evaluar(video: VideoPlano, cfg: FuenteConfig, anios: tuple[int, ...],
              fecha_publicacion: Callable[[], date | None]) -> Veredicto
  ```
  `fecha_publicacion` se llama **solo** si el título no trae fecha y las reglas 1 a 3 pasaron. Puede lanzar excepciones; `evaluar` no las captura.

- [ ] **Step 1: Escribir los tests que fallan**

```python
from dataclasses import replace
from datetime import date
import pytest
from audiencias.config import FuenteConfig
from audiencias.filtros import Veredicto, VideoPlano, evaluar

TC = FuenteConfig(True, 10, 60, ("Audiencia Pública",), ("Noticiero",))
PJ = FuenteConfig(True, 10, 60, ("juicio oral", "audiencia", "prisión preventiva", "investigación preparatoria",
                                 "apelación", "casación", "lectura de sentencia"), ("Poder Judicial Responde",))
OK = "Audiencia Pública de Pleno, Lima 24 de noviembre de 2026"

def v(titulo, dur=1800, live=None):
    return VideoPlano("TC", "id1", titulo, dur, live)

def no_llamar():
    pytest.fail("no debía pedir la fecha de publicación")

def test_pasa_con_fecha_del_titulo():
    assert evaluar(v(OK), TC, (2026,), no_llamar) == Veredicto(True, "", date(2026, 11, 24))

def test_noticiero_excluido():
    r = evaluar(v("Transmisión | Programa # 47 | 🎥📡📶 Noticiero Constitucional 30-11-2026"), TC, (2026,), no_llamar)
    assert r.motivo == "título con keyword excluida: Noticiero"

def test_pj_responde_excluido():
    r = evaluar(v("🔴#EnVivo | Poder Judicial Responde Tema: Derechos laborales."), PJ, (2026,), no_llamar)
    assert r.motivo == "título con keyword excluida: Poder Judicial Responde"

def test_sin_keyword():
    assert evaluar(v("Mensaje presidencial"), TC, (2026,), no_llamar).motivo == "título sin keyword de inclusión"

def test_keywords_ignoran_mayusculas_y_tildes():
    assert evaluar(v("AUDIENCIA PUBLICA 24 de noviembre de 2026"), TC, (2026,), no_llamar).pasa

def test_fuente_inactiva():
    assert evaluar(v(OK), replace(TC, activa=False), (2026,), no_llamar).motivo == "fuente inactiva"

@pytest.mark.parametrize("live,dur,motivo", [
    ("is_live", None, "transmisión en vivo"), ("post_live", None, "transmisión en vivo"),
    ("is_upcoming", None, "transmisión programada"), (None, 0, "duración 0 o desconocida"),
    (None, None, "duración 0 o desconocida")])
def test_vivo_programado_sin_duracion(live, dur, motivo):
    assert evaluar(v(OK, dur, live), TC, (2026,), no_llamar).motivo == motivo

def test_regla_2_antes_que_regla_3():
    assert evaluar(v("Noticiero 30-11-2026", 0), TC, (2026,), no_llamar).motivo.startswith("título con keyword")

def test_anio_fuera():
    r = evaluar(v("Audiencia Pública, Lima 18 de setiembre de 2024"), TC, (2026,), no_llamar)
    assert r.motivo == "año 2024 no está en anios"

def test_anio_desde_publicacion_si_el_titulo_no_trae_fecha():
    r = evaluar(v("🔴#EnVivo | JUICIO ORAL CONTRA X"), PJ, (2026,), lambda: date(2026, 3, 1))
    assert r == Veredicto(True, "", date(2026, 3, 1))

def test_sin_fecha():
    assert evaluar(v("JUICIO ORAL CONTRA X"), PJ, (2026,), lambda: None).motivo == "sin fecha"

@pytest.mark.parametrize("dur,pasa", [(599, False), (600, True), (3600, True), (3601, False)])
def test_limites_de_duracion_inclusivos(dur, pasa):
    assert evaluar(v(OK, dur), TC, (2026,), no_llamar).pasa is pasa

def test_motivo_duracion():
    assert evaluar(v(OK, 258), TC, (2026,), no_llamar).motivo == "duración 4.3 min fuera de [10, 60]"
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `uv run pytest tests/test_filtros.py -v`
Expected: FAIL con `ModuleNotFoundError`

- [ ] **Step 3: Implementar `evaluar` en `src/audiencias/filtros.py`**

Aplica las reglas 1 a 5 en orden y devuelve la primera que falle, con el texto exacto de la tabla de motivos. Dentro de la regla 2, revisa `excluir` antes que `incluir`. Si `incluir` está vacío, la regla de inclusión no restringe. La keyword excluida que se reporta es la primera, en el orden de la config, que aparece en el título.

- [ ] **Step 4: Correr y verificar que pasan**

Run: `uv run pytest tests/test_filtros.py -v`
Expected: 20 passed

- [ ] **Step 5: Commit**

```bash
git add src/audiencias/filtros.py tests/test_filtros.py
git commit -m "feat: reglas de filtrado con motivo"
```

---

### Task 4: Store del CSV

**Files:**
- Create: `src/audiencias/csv_store.py`
- Test: `tests/test_csv_store.py`

**Interfaces:**
- Produces:
  ```python
  COLUMNAS: tuple[str, ...]  # ("fuente", "video_id", "url", "titulo", "fecha_audiencia", "fecha_publicacion", "organo",
                             #  "duracion_seg", "descripcion", "ruta_archivo", "fecha_descarga", "estado", "motivo")
  class MetadataStore:
      def __init__(self, ruta: Path) -> None          # carga el archivo si existe; no crea nada
      def get(self, video_id: str) -> dict[str, str] | None
      def upsert(self, fila: dict[str, str]) -> None   # clave video_id; columnas faltantes -> ""
      def guardar(self) -> None                        # crea la carpeta, escribe <ruta>.tmp y hace os.replace
      def __len__(self) -> int
  ```

- [ ] **Step 1: Escribir los tests que fallan**

```python
from audiencias.csv_store import COLUMNAS, MetadataStore

def fila(vid, **kw):
    return {"fuente": "TC", "video_id": vid, "titulo": "Audiencia Pública", "estado": "filtrado"} | kw

def test_columnas_en_orden_de_la_spec():
    assert COLUMNAS == ("fuente", "video_id", "url", "titulo", "fecha_audiencia", "fecha_publicacion", "organo",
                        "duracion_seg", "descripcion", "ruta_archivo", "fecha_descarga", "estado", "motivo")

def test_guarda_con_bom_y_relee_texto_dificil(tmp_path):
    s = MetadataStore(tmp_path / "m.csv")
    s.upsert(fila("a", descripcion='línea 1\nlínea, "2"'))
    s.guardar()
    raw = (tmp_path / "m.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and raw.splitlines()[0].decode("utf-8-sig") == ",".join(COLUMNAS)
    assert MetadataStore(tmp_path / "m.csv").get("a")["descripcion"] == 'línea 1\nlínea, "2"'

def test_upsert_no_duplica(tmp_path):
    s = MetadataStore(tmp_path / "m.csv")
    s.upsert(fila("a"))
    s.upsert(fila("a", estado="descargado"))
    s.guardar()
    s2 = MetadataStore(tmp_path / "m.csv")
    assert len(s2) == 1 and s2.get("a")["estado"] == "descargado"

def test_columnas_faltantes_quedan_vacias(tmp_path):
    s = MetadataStore(tmp_path / "m.csv")
    s.upsert({"video_id": "b", "fuente": "PJ"})
    assert s.get("b")["motivo"] == ""

def test_guardar_no_deja_temporales(tmp_path):
    s = MetadataStore(tmp_path / "sub" / "m.csv")
    s.upsert(fila("a"))
    s.guardar()
    assert [p.name for p in (tmp_path / "sub").iterdir()] == ["m.csv"]
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `uv run pytest tests/test_csv_store.py -v`
Expected: FAIL con `ModuleNotFoundError`

- [ ] **Step 3: Implementar `MetadataStore` en `src/audiencias/csv_store.py`**

Usa `csv.DictReader` y `csv.DictWriter` con `encoding="utf-8-sig"` y `newline=""`. Las filas se guardan en un `dict[str, dict[str, str]]` que conserva el orden de inserción.

- [ ] **Step 4: Correr y verificar que pasan**

Run: `uv run pytest tests/test_csv_store.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add src/audiencias/csv_store.py tests/test_csv_store.py
git commit -m "feat: store de metadata.csv con upsert y escritura atómica"
```

---

### Task 5: Cliente de YouTube (yt-dlp)

**Files:**
- Create: `src/audiencias/youtube.py`
- Test: `tests/test_youtube.py`

**Interfaces:**
- Consumes: `VideoPlano` (Task 3)
- Produces:
  ```python
  class ErrorYoutube(Exception): ...
  def formato(calidad_max: int) -> str
  def opciones_base(calidad_max: int) -> dict   # quiet, lang es, js_runtimes node, format, merge_output_format mp4
  def leer_archive(ruta: Path) -> set[str]       # líneas "youtube <id>"; si el archivo no existe -> set()
  def tamano_estimado(info: dict) -> int         # bytes
  class YoutubeCliente:
      def __init__(self, calidad_max: int, archivo_descargas: Path) -> None
      def listar_canal(self, fuente: str, channel_id: str) -> list[VideoPlano]
      def extraer_info(self, video_id: str) -> dict                   # extracción completa, sin descargar
      def descargar(self, video_id: str, destino_sin_ext: Path) -> Path  # devuelve el .mp4; escribe <destino>.info.json
      def _extraer_flat(self, url: str) -> dict                       # seam para los tests
  ```

- [ ] **Step 1: Escribir los tests que fallan**

```python
import pytest
from audiencias.filtros import VideoPlano
from audiencias.youtube import ErrorYoutube, YoutubeCliente, leer_archive, opciones_base, tamano_estimado

def test_opciones_base_fuerzan_espanol_y_node():
    o = opciones_base(720)
    assert o["extractor_args"]["youtube"]["lang"] == ["es"]
    assert "node" in o["js_runtimes"]
    assert o["merge_output_format"] == "mp4"
    assert o["format"] == ("bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]"
                           "/bv*[height<=720]+ba/b[height<=720]")

def cliente_con(monkeypatch, tmp_path, tabs):
    c = YoutubeCliente(720, tmp_path / "a.txt")
    urls = []
    def fake(url):
        urls.append(url)
        r = tabs[url.rsplit("/", 1)[1]]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(c, "_extraer_flat", fake)
    return c, urls

def test_listar_canal_deduplica_y_mapea(monkeypatch, tmp_path):
    tabs = {"streams": {"entries": [{"id": "x", "title": "A", "duration": 100, "live_status": "was_live"}, None]},
            "videos": {"entries": [{"id": "x", "title": "A", "duration": 100},
                                   {"id": "z", "title": "A", "duration": 90}]}}   # mismo título, otro id: se conserva
    c, urls = cliente_con(monkeypatch, tmp_path, tabs)
    r = c.listar_canal("TC", "UCabc")
    assert urls == ["https://www.youtube.com/channel/UCabc/streams", "https://www.youtube.com/channel/UCabc/videos"]
    assert r == [VideoPlano("TC", "x", "A", 100, "was_live"), VideoPlano("TC", "z", "A", 90, None)]

def test_listar_canal_si_falla_una_pestana_sigue(monkeypatch, tmp_path):
    tabs = {"streams": ErrorYoutube("This channel does not have a streams tab"),
            "videos": {"entries": [{"id": "y", "title": "B", "duration": None}]}}
    c, _ = cliente_con(monkeypatch, tmp_path, tabs)
    assert [x.video_id for x in c.listar_canal("PJ", "UCabc")] == ["y"]

def test_listar_canal_si_fallan_ambas_lanza(monkeypatch, tmp_path):
    c, _ = cliente_con(monkeypatch, tmp_path, {"streams": ErrorYoutube("x"), "videos": ErrorYoutube("y")})
    with pytest.raises(ErrorYoutube):
        c.listar_canal("PJ", "UCabc")

def test_leer_archive(tmp_path):
    (tmp_path / "a.txt").write_text("youtube abc\nyoutube def\n")
    assert leer_archive(tmp_path / "a.txt") == {"abc", "def"}
    assert leer_archive(tmp_path / "no.txt") == set()

def test_tamano_estimado():
    assert tamano_estimado({"filesize_approx": 10}) == 10
    assert tamano_estimado({"requested_formats": [{"filesize": 3}, {"filesize_approx": 4}]}) == 7
    assert tamano_estimado({"duration": 10}) == 1_200_000
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `uv run pytest tests/test_youtube.py -v`
Expected: FAIL con `ModuleNotFoundError`

- [ ] **Step 3: Implementar `src/audiencias/youtube.py`**

- `opciones_base`: `{"quiet": True, "noprogress": True, "extractor_args": {"youtube": {"lang": ["es"]}}, "js_runtimes": {"node": {}}, "format": formato(h), "merge_output_format": "mp4"}`.
- `tamano_estimado`: devuelve `filesize`, o si no `filesize_approx`, o si no la suma de `filesize or filesize_approx` de `requested_formats`. Si todo es 0, `int(duration * 120_000)`.
- `_extraer_flat`: `YoutubeDL(opciones_base | {"extract_flat": "in_playlist", "skip_download": True}).extract_info(url, download=False)`. Envuelve `yt_dlp.utils.DownloadError` en `ErrorYoutube`.
- `listar_canal`: recorre las pestañas en orden `streams` y luego `videos`. Ignora las entradas `None`. Deduplica por `id` y se queda con la primera aparición. Si falla una pestaña, `logging.warning` y sigue. Si fallan las dos, lanza `ErrorYoutube`.
- `extraer_info`: extracción completa con `opciones_base`, `download=False`. Devuelve `ydl.sanitize_info(info)` y envuelve los errores en `ErrorYoutube`.
- `descargar`: usa `opciones_base | {"outtmpl": {"default": f"{destino_sin_ext}.%(ext)s"}, "writeinfojson": True, "download_archive": str(archivo_descargas)}` y crea la carpeta destino. Devuelve `Path(f"{destino_sin_ext}.mp4")`. Si ese archivo no existe al terminar, lanza `ErrorYoutube("no se generó el mp4")`.

`extraer_info` y `descargar` no tienen unit test porque usan red. Se verifican en la Task 8.

- [ ] **Step 4: Correr y verificar que pasan**

Run: `uv run pytest tests/test_youtube.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add src/audiencias/youtube.py tests/test_youtube.py
git commit -m "feat: cliente yt-dlp con listado flat, extracción y descarga"
```

---

### Task 6: Runner (orquestación)

**Files:**
- Create: `src/audiencias/runner.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: `Config`, `CANALES`, `ConfigError` (Task 1); `parse_fecha_titulo`, `parse_organo`, `a_ddmmyyyy`, `desde_ddmmyyyy`, `desde_upload_date` (Task 2); `VideoPlano`, `evaluar` (Task 3); `MetadataStore` (Task 4); `leer_archive`, `tamano_estimado` (Task 5). El cliente se tipa con un `Protocol` que tiene los métodos `listar_canal`, `extraer_info` y `descargar` de `YoutubeCliente`.
- Produces:
  ```python
  @dataclass(frozen=True)
  class Pendiente:
      fuente: str; video_id: str; fecha: date; titulo: str; duracion_seg: int; bytes_estimados: int
  @dataclass
  class Resumen:
      evaluados: int = 0; filtrados: int = 0; descargados: int = 0; errores: int = 0
      pendientes: list[Pendiente] = field(default_factory=list)
      @property
      def horas(self) -> float: ...   # suma de duracion_seg / 3600
      @property
      def gb(self) -> float: ...      # suma de bytes_estimados / 1e9
  def ruta_video(carpeta_salida: Path, fuente: str, fecha: date, organo: str, video_id: str) -> Path  # sin extensión
  def ejecutar(config: Config, cliente, *, fuente: str | None = None, dry_run: bool = False,
               dormir: Callable[[float], None] = time.sleep,
               ahora: Callable[[], datetime] = datetime.now) -> Resumen
  ```

- [ ] **Step 1: Escribir los tests que fallan**

```python
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
import pytest
from audiencias.config import Config, FuenteConfig
from audiencias.csv_store import MetadataStore
from audiencias.filtros import VideoPlano
from audiencias.runner import ejecutar, ruta_video
from audiencias.youtube import ErrorYoutube

VIDEOS = {
    "TC": [VideoPlano("TC", "a1", "Audiencia Pública de Pleno, Lima 24 de noviembre de 2026", 1800, "was_live"),
           VideoPlano("TC", "a2", "Noticiero Constitucional 30-11-2026", 1200, None),
           VideoPlano("TC", "a3", "Audiencia Pública de Sala Primera, Lima 01 de diciembre de 2026", 18583, "was_live")],
    "PJ": [VideoPlano("PJ", "p1", "🔴#EnVivo | JUICIO ORAL CONTRA X Y OTROS", 1800, "was_live")],
}
INFOS = {vid: {"upload_date": ud, "description": f"desc {vid}", "duration": dur, "filesize_approx": 500_000_000}
         for vid, ud, dur in [("a1", "20261124", 1800), ("a3", "20261201", 18583), ("p1", "20261015", 1800)]}

class FakeCliente:
    def __init__(self, fallar=(), interrumpir_en=None):
        self.fallar, self.interrumpir_en = set(fallar), interrumpir_en
        self.extracciones, self.descargas = [], []
    def listar_canal(self, fuente, channel_id):
        return VIDEOS.get(fuente, [])
    def extraer_info(self, video_id):
        self.extracciones.append(video_id)
        if video_id in self.fallar:
            raise ErrorYoutube("Video unavailable")
        return INFOS[video_id]
    def descargar(self, video_id, destino_sin_ext):
        if len(self.descargas) + 1 == self.interrumpir_en:
            raise KeyboardInterrupt
        self.descargas.append(video_id)
        mp4 = Path(f"{destino_sin_ext}.mp4")
        mp4.parent.mkdir(parents=True, exist_ok=True)
        mp4.write_bytes(b"x")
        return mp4

@pytest.fixture
def cfg(tmp_path):
    return Config(anios=(2026,), calidad_max=720, pausa_entre_descargas_seg=5, carpeta_salida=tmp_path / "data",
                  fuentes={"TC": FuenteConfig(True, 10, 60, ("Audiencia Pública",), ("Noticiero",)),
                           "PJ": FuenteConfig(True, 10, 60, ("juicio oral",), ())})

def correr(cfg, cliente, **kw):
    pausas = []
    r = ejecutar(cfg, cliente, dormir=pausas.append, ahora=lambda: datetime(2026, 12, 2, 10, 0), **kw)
    return r, pausas, MetadataStore(cfg.carpeta_salida / "metadata.csv")

def test_corrida_completa(cfg):
    fake = FakeCliente()
    r, pausas, csv = correr(cfg, fake)
    assert fake.descargas == ["a1", "p1"] and r.descargados == 2 and r.filtrados == 2 and len(csv) == 4
    a1 = csv.get("a1")
    assert (a1["estado"], a1["ruta_archivo"], a1["fecha_audiencia"], a1["organo"]) == (
        "descargado", "videos/TC/2026/2026-11-24_Pleno_a1.mp4", "24/11/2026", "Pleno")
    assert (a1["url"], a1["fecha_descarga"], a1["fecha_publicacion"], a1["descripcion"], a1["duracion_seg"]) == (
        "https://www.youtube.com/watch?v=a1", "02/12/2026 10:00", "24/11/2026", "desc a1", "1800")
    p1 = csv.get("p1")
    assert (p1["fecha_audiencia"], p1["fecha_publicacion"], p1["ruta_archivo"]) == (
        "", "15/10/2026", "videos/PJ/2026/2026-10-15_p1.mp4")
    assert csv.get("a2")["motivo"] == "título con keyword excluida: Noticiero"
    assert csv.get("a3")["motivo"] == "duración 309.7 min fuera de [10, 60]"
    assert "a2" not in fake.extracciones and "a3" not in fake.extracciones   # alcanzó con el listado flat
    assert pausas == [5]

def test_segunda_corrida_no_descarga_ni_duplica(cfg):
    correr(cfg, FakeCliente())
    fake2 = FakeCliente()
    r, _, csv = correr(cfg, fake2)
    assert fake2.descargas == [] and r.descargados == 0 and len(csv) == 4

def test_error_no_detiene_la_corrida(cfg):
    r, _, csv = correr(cfg, FakeCliente(fallar={"a1"}))
    assert (csv.get("a1")["estado"], csv.get("a1")["motivo"]) == ("error", "ErrorYoutube: Video unavailable")
    assert csv.get("p1")["estado"] == "descargado" and r.errores == 1

def test_error_al_pedir_fecha_de_publicacion(cfg):   # p1 no trae fecha en el título
    _, _, csv = correr(cfg, FakeCliente(fallar={"p1"}))
    assert csv.get("p1")["estado"] == "error" and csv.get("a1")["estado"] == "descargado"

def test_dry_run_no_escribe_nada(cfg):
    fake = FakeCliente()
    r, _, _ = correr(cfg, fake, dry_run=True)
    assert [p.video_id for p in r.pendientes] == ["a1", "p1"]
    assert (r.horas, r.gb) == (1.0, 1.0)
    assert fake.descargas == [] and not cfg.carpeta_salida.exists()

def test_reevalua_filtrados_si_cambia_la_config(cfg):
    correr(cfg, FakeCliente())
    cfg2 = replace(cfg, fuentes={**cfg.fuentes, "TC": replace(cfg.fuentes["TC"], duracion_max_min=400)})
    fake2 = FakeCliente()
    _, _, csv = correr(cfg2, fake2)
    assert fake2.descargas == ["a3"] and len(csv) == 4

def test_reusa_fecha_publicacion_del_csv(cfg):
    cfg25 = replace(cfg, anios=(2025,))
    correr(cfg25, FakeCliente())
    fake2 = FakeCliente()
    _, _, csv = correr(cfg25, fake2)
    assert fake2.extracciones == [] and csv.get("p1")["motivo"] == "año 2026 no está en anios"

def test_interrupcion_conserva_lo_ya_descargado(cfg):
    with pytest.raises(KeyboardInterrupt):
        correr(cfg, FakeCliente(interrumpir_en=2))
    assert MetadataStore(cfg.carpeta_salida / "metadata.csv").get("a1")["estado"] == "descargado"

def test_fuente_unica(cfg):
    _, _, csv = correr(cfg, FakeCliente(), fuente="PJ")
    assert len(csv) == 1 and csv.get("p1") is not None

def test_video_en_archive_se_marca_sin_descargar(cfg):
    cfg.carpeta_salida.mkdir(parents=True)
    (cfg.carpeta_salida / "download_archive.txt").write_text("youtube a1\n")
    fake = FakeCliente()
    _, _, csv = correr(cfg, fake)
    assert "a1" not in fake.descargas
    assert (csv.get("a1")["estado"], csv.get("a1")["ruta_archivo"]) == (
        "descargado", "videos/TC/2026/2026-11-24_Pleno_a1.mp4")

def test_ruta_video():
    assert ruta_video(Path("/d"), "TC", date(2026, 11, 24), "Sala Primera", "abc") == \
        Path("/d/videos/TC/2026/2026-11-24_Sala-Primera_abc")
    assert ruta_video(Path("/d"), "PJ", date(2025, 10, 24), "", "xyz") == Path("/d/videos/PJ/2025/2025-10-24_xyz")
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `uv run pytest tests/test_runner.py -v`
Expected: FAIL con `ModuleNotFoundError`

- [ ] **Step 3: Implementar `ruta_video` y `ejecutar` en `src/audiencias/runner.py`**

Algoritmo de `ejecutar`:
1. Si `fuente` no está en `config.fuentes`, lanza `ConfigError`. Fuentes a procesar: `[fuente]`, o todas las de `config.fuentes` en orden, omitiendo las inactivas (con un `logging.info`).
2. Crea `store = MetadataStore(carpeta_salida / "metadata.csv")` y `archivados = leer_archive(carpeta_salida / "download_archive.txt")`.
3. Por cada fuente: llama a `cliente.listar_canal(fuente, CANALES[fuente])`. Si lanza, registra el error en el log, suma 1 a `errores` y pasa a la siguiente fuente. Por cada video:
   - Si la fila previa tiene `estado == "descargado"`, la deja como está y sigue.
   - Arma un `fecha_publicacion()` perezoso. Si la fila previa trae `fecha_publicacion`, la usa (`desde_ddmmyyyy`). Si no, llama a `cliente.extraer_info` y guarda el info en un dict `infos[video_id]` local.
   - Llama a `evaluar` y arma la fila: `url = https://www.youtube.com/watch?v=<id>`; `fecha_audiencia` y `organo` salen del título; `fecha_publicacion` y `descripcion` salen del info si existe, o de la fila previa; `duracion_seg` como `str(int)` o `""`.
   - Si no pasa: `estado = filtrado` con su motivo, y `upsert`.
   - Si pasa y el id está en `archivados`: `estado = descargado` con `ruta_archivo` = la ruta esperada `.mp4`, y `upsert`.
   - Si pasa y no está en el archive: lo agrega a una lista de pendientes de la fuente, sin `upsert`.
   - Cualquier `Exception` en este paso: `estado = error`, `motivo = f"{type(e).__name__}: {e}"`, y `upsert`.
   - Al terminar de evaluar la fuente, `store.guardar()` (salvo en dry-run).
4. Pendientes de la fuente, en orden. Para cada uno: `info = infos.get(id) or cliente.extraer_info(id)` y se agrega un `Pendiente` con `bytes_estimados = tamano_estimado(info)`.
   - En dry-run: nada más.
   - En corrida real: llama a `dormir(config.pausa_entre_descargas_seg)` si ya hubo algún intento de descarga en la corrida. Luego `cliente.descargar(id, ruta_video(...))` con la `fecha_efectiva` del veredicto. Completa la fila con `ruta_archivo` (relativa, POSIX), `fecha_descarga = ahora().strftime("%d/%m/%Y %H:%M")`, `estado = descargado`, `motivo = ""` y `fecha_publicacion`, `descripcion` y `duracion_seg` tomados del info. Con cualquier `Exception`, fila `error`. Después, `upsert` y `store.guardar()` tras **cada** pendiente.
5. Cuenta `evaluados`, `filtrados`, `descargados` y `errores`, y devuelve el `Resumen`. En dry-run nunca llama a `guardar()` ni crea carpetas.

Logging en INFO: total listado por fuente, cada extracción perezosa (`TC: fecha de publicación de <id>`), inicio y fin de cada descarga, y cada error.

- [ ] **Step 4: Correr y verificar que pasan**

Run: `uv run pytest tests/test_runner.py -v`
Expected: 11 passed

- [ ] **Step 5: Correr toda la suite**

Run: `uv run pytest -q`
Expected: 67 passed

- [ ] **Step 6: Commit**

```bash
git add src/audiencias/runner.py tests/test_runner.py
git commit -m "feat: runner con filtrado previo, descargas, re-ejecución y dry-run"
```

---

### Task 7: CLI y README

**Files:**
- Create: `src/audiencias/cli.py`, `src/audiencias/__main__.py`, `README.md`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `cargar_config`, `ConfigError`, `CANALES` (Task 1); `YoutubeCliente` (Task 5); `ejecutar`, `Resumen`, `Pendiente` (Task 6)
- Produces: `construir_parser() -> argparse.ArgumentParser`, `main(argv: list[str] | None = None) -> int`

- [ ] **Step 1: Escribir los tests que fallan**

```python
from datetime import date
from pathlib import Path
import pytest
from audiencias import cli
from audiencias.runner import Pendiente, Resumen

REPO = Path(__file__).resolve().parent.parent

def test_dry_run_imprime_lista_y_totales(monkeypatch, capsys):
    capturado = {}
    def fake_ejecutar(config, cliente, **kw):
        capturado.update(kw)
        return Resumen(pendientes=[Pendiente("TC", "a1", date(2026, 11, 24), "Audiencia Pública de Pleno", 1800, 500_000_000)])
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", fake_ejecutar)
    assert cli.main(["--config", str(REPO / "config.yaml"), "--dry-run", "--fuente", "TC"]) == 0
    assert capturado == {"fuente": "TC", "dry_run": True}
    out = capsys.readouterr().out
    assert "TC\t24/11/2026\t30 min\tAudiencia Pública de Pleno" in out
    assert "Total: 1 videos | 0.5 horas | 0.50 GB estimados" in out

def test_corrida_real_imprime_resumen(monkeypatch, capsys):
    monkeypatch.setattr(cli, "YoutubeCliente", lambda *a, **k: object())
    monkeypatch.setattr(cli, "ejecutar", lambda c, cl, **kw: Resumen(evaluados=4, filtrados=2, descargados=2))
    assert cli.main(["--config", str(REPO / "config.yaml")]) == 0
    assert "Evaluados: 4 | Descargados: 2 | Filtrados: 2 | Errores: 0" in capsys.readouterr().out

def test_config_invalida_devuelve_2(tmp_path, capsys):
    p = tmp_path / "c.yaml"
    p.write_text("calidad_max: 720\n", encoding="utf-8")
    assert cli.main(["--config", str(p)]) == 2
    assert "anios" in capsys.readouterr().err

def test_fuente_invalida():
    with pytest.raises(SystemExit) as e:
        cli.main(["--fuente", "XX"])
    assert e.value.code == 2
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `uv run pytest tests/test_cli.py -v`
Expected: FAIL con `ImportError`

- [ ] **Step 3: Implementar `src/audiencias/cli.py` y `__main__.py`**

Opciones: `--config` (default `config.yaml`), `--fuente` (choices = las claves de `CANALES`) y `--dry-run`. Configura `logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")`. Arma `YoutubeCliente(config.calidad_max, config.carpeta_salida / "download_archive.txt")` y llama a `ejecutar(config, cliente, fuente=..., dry_run=...)`. Con `ConfigError`, imprime el mensaje en stderr y devuelve 2.

Salida en dry-run: una línea por pendiente, `f"{fuente}\t{dd/mm/yyyy}\t{duracion_seg // 60} min\t{titulo}"`, y al final `f"Total: {n} videos | {horas:.1f} horas | {gb:.2f} GB estimados"`.
Salida en corrida real: `f"Evaluados: {e} | Descargados: {d} | Filtrados: {f} | Errores: {x}"`.
`__main__.py`: `raise SystemExit(main())`.

- [ ] **Step 4: Correr y verificar que pasan**

Run: `uv run pytest tests/test_cli.py -v`
Expected: 4 passed

- [ ] **Step 5: Escribir `README.md`**

Secciones, en español:
1. **Requisitos**: uv, ffmpeg y node (yt-dlp lo usa como JS runtime).
2. **Instalación**: `uv sync`.
3. **Configuración**: cada clave de `config.yaml`, con un ejemplo de cómo agregar años.
4. **Uso**: `uv run audiencias --dry-run`, `uv run audiencias`, `--fuente TC` y `--config otra.yaml`.
5. **Salida**: estructura de carpetas y las 13 columnas del CSV. Aclarar que las filas filtradas pueden tener `fecha_publicacion` y `descripcion` vacías y por qué.
6. **Re-ejecución**: qué se re-evalúa, que los errores se reintentan y que el dry-run no escribe nada.
7. **Tiempos y espacio**: la primera corrida hace unas 250 extracciones completas, unos 10 min antes de descargar. A 720p son unos 0.42 GB por hora de video.
8. **Problemas comunes**: "Sign in to confirm you're not a bot" (esperar y volver a correr), y que con el máximo de 60 min casi ninguna audiencia del TC pasa, porque duran entre 3 y 6 horas.

- [ ] **Step 6: Commit**

```bash
git add src/audiencias/cli.py src/audiencias/__main__.py tests/test_cli.py README.md
git commit -m "feat: CLI con --dry-run, --fuente y --config, más README"
```

---

### Task 8: Verificación de aceptación contra YouTube

Esta task usa red real y no agrega código, salvo `config.prueba.yaml`.

**Files:**
- Create: `config.prueba.yaml`

- [ ] **Step 1: Criterio 1. Correr la suite completa**

Run: `uv run pytest -q`
Expected: 71 passed

- [ ] **Step 2: Criterio 2. Dry-run con la config por defecto (unos 10 a 15 min, correrlo en background)**

Run: `uv run audiencias --dry-run 2>/tmp/dry.log | tee /tmp/dry.out`
Expected: `/tmp/dry.out` tiene líneas que empiezan con `TC`, `JNE` y `PJ`, todas con fecha de 2026, y una línea `Total: N videos | X horas | Y GB estimados` con N ≥ 3. Si una fuente no aparece, revisar `/tmp/dry.log` antes de seguir.

- [ ] **Step 3: Crear `config.prueba.yaml`**

Es una copia de `config.yaml` con `carpeta_salida: ./data_prueba` y ventanas angostas: TC `[15, 20]`, JNE `[10, 13]`, PJ `[24, 26]`. Comprobar con `uv run audiencias --config config.prueba.yaml --dry-run --fuente <X>` para cada fuente.
Expected: cada fuente lista entre 1 y 3 videos. Si una lista 0 o más de 3, ajustar solo la ventana de esa fuente y repetir con `--fuente <X>`.

- [ ] **Step 4: Criterio 3. Corrida real**

Run: `uv run audiencias --config config.prueba.yaml`
Expected: la última línea muestra `Descargados: ≥3` y `Errores: 0`. Después:
```bash
ls data_prueba/videos/*/*/
uv run python -c "import csv,collections;r=list(csv.DictReader(open('data_prueba/metadata.csv',encoding='utf-8-sig')));print(len(r),collections.Counter(x['estado'] for x in r));[print(x['fuente'],x['fecha_audiencia'],x['fecha_publicacion'],x['ruta_archivo']) for x in r if x['estado']=='descargado']"
```
Expected: hay un `.mp4` y un `.info.json` por video en TC, JNE y PJ. Las fechas de las filas `descargado` cumplen `dd/mm/yyyy`. Cada `ruta_archivo` existe bajo `data_prueba/`.

- [ ] **Step 5: Criterio 4. Segunda corrida**

Run: `uv run audiencias --config config.prueba.yaml`
Expected: `Descargados: 0`, y el comando del Step 4 imprime la misma cantidad de filas que antes.

- [ ] **Step 6: Criterio 5. Revisar el README**

Seguir el README desde cero en una terminal nueva (`uv sync`, `uv run audiencias --dry-run --fuente JNE`).
Expected: funciona sin pasos que no estén escritos.

- [ ] **Step 7: Commit**

```bash
git add config.prueba.yaml
git commit -m "test: config acotada para la verificación de aceptación"
```

---

## Addendum (02/12/2026, decisión del usuario durante la ejecución)

- **Títulos sin fecha:** no se pide la fecha de publicación a YouTube. Si las reglas 1 a 3 y 5 pasan, la fila queda con `estado = sin_fecha` y `motivo = sin fecha en el título`. Otro proceso (otra IA) llena `fecha_audiencia` en el CSV, y la siguiente corrida usa esa fecha (`evaluar(..., fecha_conocida=...)`). Reemplaza la regla 4 de la spec.
- **`--dry-run`** ya no hace extracciones completas: estima los GB con la duración (120 KB/s).
- **Task 8 (aceptación contra YouTube):** postergada por wifi limitado. `config.prueba.yaml` usa 360p y ventanas angostas. Con el cambio anterior, el PJ casi no descargará nada hasta que se completen las fechas.
