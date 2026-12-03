# audiencias

Descarga los videos de audiencias públicas que publican en YouTube el Tribunal Constitucional (TC), el Jurado Nacional de Elecciones (JNE) y el Poder Judicial (PJ), y registra la metadata de cada video evaluado en un CSV.

## Requisitos

- [uv](https://docs.astral.sh/uv/)
- `ffmpeg`, para unir el video y el audio en un `.mp4`
- `node`. yt-dlp lo usa como JS runtime para resolver los formatos de YouTube.

Puedes comprobarlos con `uv --version && ffmpeg -version | head -1 && node --version`.

## Instalación

```bash
uv sync
```

## Configuración

Todo se configura en `config.yaml`:

| Clave | Qué hace |
|---|---|
| `anios` | Años a descargar. Ej.: `[2024, 2025, 2026]` |
| `calidad_max` | Altura máxima del video en px (720 → 720p) |
| `pausa_entre_descargas_seg` | Segundos de espera entre descargas, para no saturar YouTube |
| `carpeta_salida` | Dónde se guarda todo. Si es relativa, se resuelve contra la carpeta del `config.yaml` |
| `fuentes.<X>.activa` | `false` para ignorar esa fuente |
| `fuentes.<X>.duracion_min_min` / `duracion_max_min` | Rango de duración aceptado, en minutos (inclusivo) |
| `fuentes.<X>.incluir` | El título debe tener al menos una de estas keywords |
| `fuentes.<X>.excluir` | Si el título tiene alguna, se descarta |

Las keywords se comparan sin distinguir mayúsculas ni tildes.

## Uso

```bash
uv run audiencias --dry-run            # qué se descargaría, cuántas horas y cuántos GB. No escribe nada.
uv run audiencias                      # corrida real
uv run audiencias --fuente TC          # una sola fuente (TC, JNE o PJ)
uv run audiencias --config otra.yaml   # otra configuración
```

Antes de cada corrida grande, corre primero `--dry-run`.

## Cómo se filtra

Cada video se evalúa con estas reglas, en orden. En `motivo` queda la primera que falla:

1. La fuente está activa.
2. El título no tiene keywords de `excluir` y sí tiene alguna de `incluir`.
3. No es una transmisión en vivo ni programada, y su duración es mayor a 0.
4. El año de la audiencia está en `anios`. La fecha se saca del título; si el título no trae fecha, se usa la fecha de publicación en YouTube.
5. La duración está dentro del rango de la fuente.

## Salida

```
data/
  metadata.csv
  download_archive.txt
  videos/
    TC/2026/2026-11-24_Pleno_<video_id>.mp4
    TC/2026/2026-11-24_Pleno_<video_id>.info.json
    JNE/2026/2026-08-18_Pleno_<video_id>.mp4
    PJ/2025/2025-10-24_<video_id>.mp4
```

La carpeta del año y la fecha del nombre salen de la fecha de la audiencia, o de la de publicación si el título no trae fecha. Junto a cada video queda el `.info.json` completo que devuelve yt-dlp.

`metadata.csv` va en UTF-8 con BOM, para que Excel muestre bien las tildes. Tiene una fila por video evaluado, incluidos los filtrados:

| Columna | Contenido |
|---|---|
| `fuente` | `TC` / `JNE` / `PJ` |
| `video_id`, `url` | ID y URL de YouTube |
| `titulo` | Título original |
| `fecha_audiencia` | `dd/mm/yyyy`, sacada del título. Vacía si el título no trae fecha |
| `fecha_publicacion` | `dd/mm/yyyy`, fecha de publicación en YouTube |
| `organo` | TC: `Pleno` / `Sala Primera` / `Sala Segunda`. JNE: `Pleno`. PJ: vacío |
| `duracion_seg` | Duración en segundos |
| `descripcion` | Descripción del video |
| `ruta_archivo` | Ruta del `.mp4`, relativa a `carpeta_salida`. Vacía si no se descargó |
| `fecha_descarga` | `dd/mm/yyyy HH:MM` |
| `estado` | `descargado` / `filtrado` / `error` |
| `motivo` | Por qué se filtró o el mensaje de error |

**Columnas que pueden quedar vacías en las filas filtradas.** El listado rápido de YouTube trae título y duración, pero no la fecha de publicación ni la descripción. Pedirlas cuesta unos 2 segundos por video, y los 3 canales suman más de 5000. Por eso solo se piden cuando hacen falta: cuando el título no trae fecha (para aplicar la regla 4) y cuando el video pasó todos los filtros. Las demás filas filtradas quedan con `fecha_publicacion` y `descripcion` vacías.

## Re-ejecución

- Se puede correr las veces que haga falta. Lo descargado no se vuelve a descargar (usa el download archive de yt-dlp) y el CSV no duplica filas.
- Las filas `filtrado` y `error` se re-evalúan en cada corrida. Si cambias la config, por ejemplo subiendo `duracion_max_min`, la siguiente corrida descarga lo que ahora pasa. Los errores se reintentan solos.
- El CSV guarda la fecha de publicación ya obtenida, así que las corridas siguientes no la vuelven a pedir.
- Si cortas una corrida con Ctrl+C, lo ya descargado queda registrado en el CSV.
- `--dry-run` no escribe nada.

## Tiempos y espacio

- La primera corrida pide la fecha de publicación de unos 250 videos que no la traen en el título. Son unos 10 minutos antes de empezar a descargar. Las siguientes corridas lo hacen más rápido porque reutilizan el CSV.
- A 720p, cada hora de video ocupa unos 0.42 GB.

## Problemas comunes

- **"Sign in to confirm you're not a bot"**: YouTube está limitando los requests. Espera un rato y vuelve a correr; los videos con error se reintentan.
- **Casi no se descargan audiencias del TC**: las audiencias del TC duran entre 3 y 6 horas, y con `duracion_max_min: 60` casi ninguna pasa. Sube ese valor en `fuentes.TC` si las necesitas. Revisa antes cuánto espacio ocupan con `--dry-run`.
- **Un video falla siempre**: revisa su `motivo` en el CSV. Los videos privados o eliminados quedan como `error`.

## Tests

```bash
uv run pytest
```
