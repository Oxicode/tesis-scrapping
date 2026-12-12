# audiencias

Descarga el audio (o el video) de las audiencias públicas que publican en YouTube el Tribunal Constitucional (TC), el Jurado Nacional de Elecciones (JNE) y el Poder Judicial (PJ), junto con sus subtítulos en español, y registra la metadata de cada video evaluado en un CSV.

## Requisitos

- [uv](https://docs.astral.sh/uv/)
- `ffmpeg`, para dejar el audio en `.m4a` (o unir video y audio en un `.mp4`)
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
| `formato` | `audio` (por defecto, `.m4a`, unos 58 MB por hora) o `video` (`.mp4`) |
| `subtitulos_youtube` | `true` para pedir a YouTube los subtítulos automáticos (`.es.srt`) de cada audio. Está en `false`: YouTube bloquea esos pedidos (429) y la transcripción se hará con Whisper (ver [Tarea pendiente](#tarea-pendiente-transcribir-con-whisper)) |
| `calidad_max` | Altura máxima del video en px (720 → 720p). Solo aplica con `formato: video` |
| `pausa_entre_descargas_seg` | Segundos de espera entre requests a YouTube (descargas y subtítulos), para no saturarlo. Aparte, si YouTube bloquea (429, "not a bot") o se cae la red, el script espera 2, 5, 15 y 30 min y reintenta el mismo pedido |
| `carpeta_salida` | Dónde se guarda todo: `/mnt/e/audiencias` (el disco `E:\audiencias` visto desde WSL). Si es relativa, se resuelve contra la carpeta del `config.yaml` |
| `fuentes.<X>.activa` | `false` para ignorar esa fuente |
| `fuentes.<X>.duracion_min_min` / `duracion_max_min` | Rango de duración aceptado, en minutos (inclusivo) |
| `fuentes.<X>.incluir` | El título debe tener al menos una de estas keywords |
| `fuentes.<X>.excluir` | Si el título tiene alguna, se descarta |

Las keywords se comparan sin distinguir mayúsculas ni tildes.

`carpeta_salida` tiene que existir antes de correr. Si no existe, el comando termina con un error en vez de crearla: así, si el disco E: no está conectado, no se escribe sin avisar en el disco de WSL. `config.prueba.yaml` escribe en `/mnt/e/audiencias/prueba`.

Si cambias `formato`, usa otra `carpeta_salida`. El download archive no distingue audio de video, así que lo ya bajado en un formato no se volvería a bajar en el otro.

## Uso

```bash
uv run audiencias --dry-run            # qué se descargaría, cuántas horas y cuántos GB. No escribe nada.
uv run audiencias                      # corrida real
uv run audiencias --fuente TC          # una sola fuente (TC, JNE o PJ)
uv run audiencias --config otra.yaml   # otra configuración
```

Antes de cada corrida grande, corre primero `--dry-run`.

Mientras corre muestra un spinner al listar cada canal, una barra por fuente y otra por archivo (MB, velocidad, tiempo restante), y una línea por cada audio y subtítulo (`✓` listo, `–` no disponible, `✗` error). Si YouTube bloquea, avisa con `⏸` y la hora del reintento; si después de 4 reintentos sigue bloqueado, ese pedido queda como error para la próxima corrida y pasa al siguiente (la espera siguiente arranca en 30 min hasta que un pedido salga bien). Si lo que sigue bloqueado son los subtítulos, los que faltan quedan para la próxima corrida y el audio sigue bajando. Al final, una tabla con el resumen (la fila "Bloqueos" cuenta las esperas). Si rediriges la salida a un archivo, las barras no se animan.

## Cómo se filtra

Cada video se evalúa con estas reglas, en orden. En `motivo` queda la primera que falla:

1. La fuente está activa.
2. El título no tiene keywords de `excluir` y sí tiene alguna de `incluir`.
3. No es una transmisión en vivo ni programada, y su duración es mayor a 0.
4. El año de la audiencia está en `anios`. La fecha se saca del título. Si el título no trae fecha, el audio igual se baja, a una carpeta aparte, y la fila queda como `sin_fecha` (ver [Videos sin fecha en el título](#videos-sin-fecha-en-el-título)).
5. La duración está dentro del rango de la fuente.

Un video sin fecha cuya duración está fuera del rango queda como `filtrado`, no como `sin_fecha`. Así, `sin_fecha` lista solo los videos a los que únicamente les falta la fecha.

## Salida

```
/mnt/e/audiencias/                       (E:\audiencias)
  metadata.csv
  download_archive.txt
  audios/
    TC/2026/2026-11-24_Pleno_<video_id>.m4a
    TC/2026/2026-11-24_Pleno_<video_id>.es.srt
    TC/2026/2026-11-24_Pleno_<video_id>.info.json
    JNE/2026/2026-08-18_Pleno_<video_id>.m4a
    PJ/2025/2025-10-24_<video_id>.m4a
    PJ/sin_fecha/<video_id>.m4a          (videos sin fecha en el título)
  subtitulos_sin_fecha/                  (de corridas anteriores; ya no se usa)
```

Con `formato: video` la carpeta es `videos/` y los archivos son `.mp4`.

La carpeta del año y la fecha del nombre salen de `fecha_audiencia`. Junto a cada audio queda el `.info.json` completo que devuelve yt-dlp y, con `subtitulos_youtube: true`, sus subtítulos (`.es.srt`, si YouTube los tiene).

`metadata.csv` va en UTF-8 con BOM, para que Excel muestre bien las tildes. Tiene una fila por video evaluado, incluidos los filtrados:

| Columna | Contenido |
|---|---|
| `fuente` | `TC` / `JNE` / `PJ` |
| `video_id`, `url` | ID y URL de YouTube |
| `titulo` | Título original |
| `fecha_audiencia` | `dd/mm/yyyy`, sacada del título. Si el título no trae fecha, queda vacía hasta que otro proceso la llene |
| `fecha_publicacion` | `dd/mm/yyyy`, fecha de publicación en YouTube. Solo en videos descargados (con o sin fecha). Nunca se usa como fecha de la audiencia |
| `organo` | TC: `Pleno` / `Sala Primera` / `Sala Segunda`. JNE: `Pleno`. PJ: vacío |
| `duracion_seg` | Duración en segundos |
| `descripcion` | Descripción del video. Mismos casos que `fecha_publicacion` |
| `ruta_archivo` | Ruta del `.m4a` (o `.mp4`), relativa a `carpeta_salida`. Vacía si no se descargó. En los `sin_fecha` bajados apunta a `audios/<fuente>/sin_fecha/` |
| `subtitulos` | `descargado` / `no_disponible` (el video no tiene subtítulos en español, o falló de forma permanente) / `error` (fallo pasajero, se reintenta) / vacío (no se pidieron) |
| `ruta_subtitulos` | Ruta del `.es.srt`, relativa a `carpeta_salida`. Vacía si no hay |
| `fecha_descarga` | `dd/mm/yyyy HH:MM` |
| `estado` | `descargado` / `filtrado` / `sin_fecha` / `error` |
| `motivo` | Por qué se filtró, por qué falta la fecha o el mensaje de error. Si algo pasó con los subtítulos, se agrega al final como `… \| subtítulos: <mensaje>` |

**`fecha_publicacion` y `descripcion` solo se llenan cuando se consulta el video**: al descargarlo. El listado de YouTube trae título y duración, pero no esos dos datos. Pedirlos cuesta alrededor de 1 MB y 2 segundos por video, y los 3 canales suman más de 5000 videos.

## Videos sin fecha en el título

Muchos títulos no traen fecha, sobre todo los del PJ (`🔴#EnVivo | JUICIO ORAL CONTRA ...`). Si pasan las keywords y la duración, su audio se baja igual a `audios/<fuente>/sin_fecha/<video_id>.m4a`, y la fila queda con `estado = sin_fecha`, `motivo = sin fecha en el título` y `ruta_archivo` llena. Como no se sabe el año, no se filtran por `anios`.

Para completarlos:

1. Filtra en `metadata.csv` las filas con `estado = sin_fecha`. Saca la fecha de la transcripción de su audio (ver [Tarea pendiente](#tarea-pendiente-transcribir-con-whisper)) y de su `descripcion`.
2. Llena su columna `fecha_audiencia` con `dd/mm/yyyy`, a mano o con otra herramienta (por ejemplo, otra IA). No cambies las otras columnas y guarda el archivo en UTF-8.
3. Vuelve a correr `uv run audiencias`. Con la fecha, el video se re-evalúa:
   - si pasa los filtros, el audio y sus archivos hermanos (`.info.json`, `.es.srt`) se mueven a `audios/<fuente>/<año>/` con el nombre normal y la fila queda `descargado`, sin volver a bajarlo;
   - si no pasa (por ejemplo, el año no está en `anios`), queda `filtrado` y el audio se queda en `sin_fecha/`. El script nunca borra archivos.

## Tarea pendiente: transcribir con Whisper

No se usan los subtítulos automáticos de YouTube: no son confiables y YouTube bloquea los pedidos. La transcripción se hará localmente con Whisper, para todos los audios.

- **Entrada:** cada `ruta_archivo` de `metadata.csv` con `estado = descargado` o `sin_fecha`.
- **Salida propuesta:** junto a cada audio, `<mismo nombre>.whisper.srt` (con tiempos) y `.whisper.txt`. Si el audio se mueve de `sin_fecha/` a su carpeta con fecha, los archivos hermanos se mueven con él.
- **Usos:** sacar la fecha de los `sin_fecha` (lo que se dice al inicio de la audiencia suele tenerla) y el análisis de la tesis.
- **Por definir:** el modelo y el idioma (por ejemplo `large-v3` con `language=es`), si se corre en CPU o GPU, y cuánto tarda por hora de audio en esta máquina.

## Re-ejecución

- Se puede correr las veces que haga falta. Lo descargado no se vuelve a descargar (usa el download archive de yt-dlp) y el CSV no duplica filas.
- Las filas `filtrado`, `sin_fecha` y `error` se re-evalúan en cada corrida. Si cambias la config, por ejemplo subiendo `duracion_max_min`, la siguiente corrida descarga lo que ahora pasa. Los errores se reintentan solos.
- Una `fecha_audiencia` llenada a mano en una fila sin fecha en el título se conserva entre corridas. Si su audio ya estaba en `sin_fecha/`, se mueve a la carpeta con fecha sin volver a bajarlo.
- Subtítulos (solo con `subtitulos_youtube: true`): cada video se consulta una sola vez. Con `subtitulos = descargado` (y el `.srt` en su lugar) o `no_disponible` no se vuelve a pedir; con `error` o vacío, sí. Un audio ya descargado cuyo `.srt` falló o se borró recupera los subtítulos sin bajar de nuevo el audio.
- Para forzar que se vuelvan a pedir los subtítulos de un video `no_disponible` (por ejemplo, una transmisión reciente a la que YouTube todavía no les había generado subtítulos), borra su celda `subtitulos` en el CSV.
- Si cortas una corrida con Ctrl+C, lo ya descargado queda registrado en el CSV.
- `--dry-run` no escribe nada.

## Tiempos y espacio

- `--dry-run` solo lista los canales; no pide la metadata de cada video. Estima los GB con la duración y, con `subtitulos_youtube: true`, cuántas consultas de subtítulos quedan pendientes. Tarda unos minutos, sobre todo por el TC, que tiene unos 3500 videos.
- En la corrida real, además, se pide la metadata de cada video que se descarga (alrededor de 1 MB), luego el audio y, con `subtitulos_youtube: true`, sus subtítulos (alrededor de 1 MB por consulta).
- En audio, cada hora ocupa unos 58 MB. Con `formato: video` a 720p, unos 0.42 GB; con `calidad_max: 360`, bastante menos.

## Problemas comunes

- **"Sign in to confirm you're not a bot"**: YouTube está limitando los requests. Espera un rato y vuelve a correr; los videos con error se reintentan.
- **Casi no se descargan audiencias del TC**: las audiencias del TC duran entre 3 y 6 horas, y con `duracion_max_min: 60` casi ninguna pasa. Sube ese valor en `fuentes.TC` si las necesitas. Revisa antes cuánto espacio ocupan con `--dry-run`.
- **Un video falla siempre**: revisa su `motivo` en el CSV. Los videos privados o eliminados quedan como `error`.
- **"no existe carpeta_salida"**: el disco E: no está conectado o la carpeta no existe. Conéctalo o crea la carpeta y vuelve a correr.

## Tests

```bash
uv run pytest
```
