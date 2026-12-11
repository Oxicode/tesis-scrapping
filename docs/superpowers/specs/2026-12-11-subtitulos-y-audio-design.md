# Subtítulos automáticos, descarga solo audio y salida en el disco E

Fecha: 11/12/2026. Rama: `feat/scraper-audiencias`. Base: el scraper `audiencias` ya implementado (73 tests, cambio sin_fecha incluido).

## Por qué

1. **Resolver los sin_fecha.** Muchos títulos, sobre todo los del PJ, no traen la fecha de la audiencia. Hoy quedan en el CSV como `sin_fecha` y otra IA tiene que llenar `fecha_audiencia`. Esa IA solo tiene el título. Con los subtítulos automáticos (lo que se dice en la audiencia, por ejemplo "siendo el día 5 de marzo…") y la descripción del video tiene de dónde sacar la fecha.
2. **Transcripción para la tesis.** Los subtítulos de los videos descargados sirven como transcripción sin correr Whisper.
3. **Ahorrar datos.** El usuario tiene wifi limitado. La tesis analiza lo que se dice, no la imagen: con solo audio una audiencia de 2 h pesa unos 115 MB en vez de unos 860 MB a 720p.
4. **Disco nuevo.** La salida pasa al disco `E:` (476 GB libres), carpeta `E:\audiencias`, que en WSL es `/mnt/e/audiencias`. Ya está creada y vacía. Todavía no hay descargas en `./data`, así que no hay nada que mover.

## Objetivos

- Bajar subtítulos automáticos en español de **todos** los videos `sin_fecha` (los que pasan keywords y duración y solo les falta la fecha), sin importar el año. Decisión del usuario (opción B).
- Bajar subtítulos de cada video que se descarga, junto al archivo.
- Bajar solo audio por defecto.
- Escribir la salida en `/mnt/e/audiencias`.
- Que el `--dry-run` muestre cuántas consultas de subtítulos quedan pendientes, para ver el costo antes de gastar.

## No objetivos

- Sacar la fecha de los subtítulos. Lo hace otra IA, fuera del scraper, llenando `fecha_audiencia` en el CSV como hoy.
- Transcribir con Whisper u otro modelo.
- Filtrar los sin_fecha por año aproximado (`youtubetab:approximate_date`). Se descartó (opción A).
- Usar la fecha de publicación como fecha de la audiencia. Sigue prohibido: `fecha_publicacion` se llena como columna aparte, nunca alimenta `fecha_audiencia` ni la carpeta del año.

## Anti-objetivos (sería un fracaso aunque funcione)

- Gastar datos más de una vez en los subtítulos del mismo video sin_fecha en corridas sucesivas.
- Perder la descarga de un audio porque falló la de sus subtítulos.
- Escribir en el disco de WSL sin avisar si el disco E no está montado.

## Restricciones

- Wifi limitado: cualquier corrida que toque YouTube se le pregunta antes al usuario, con el gasto estimado.
- yt-dlp 2026.11.23 como librería; ffmpeg y node ya instalados. No agregar dependencias.
- Se mantienen las reglas globales del plan anterior: `extractor_args={"youtube": {"lang": ["es"]}}`, `js_runtimes={"node": {}}`, tests sin red, identificadores en español.
- Config estricta como hoy: toda clave es obligatoria.

## Enfoques considerados

1. **Todo en la misma corrida** (elegido por el usuario). `uv run audiencias` baja audios con subtítulos y, en la misma pasada, los subtítulos de los sin_fecha. Una clave de config los apaga los días de mala conexión. Un solo comando que recordar.
2. **Comando aparte** (`audiencias subtitulos`). Más control sobre cuándo gastar datos, pero es un paso más que recordar y, si se olvida, los sin_fecha no se resuelven. La clave de config del enfoque 1 da el mismo control.

Alcance de los subtítulos de sin_fecha: A (solo los de año aproximado en `anios`), B (todos) o C (ninguno). El usuario eligió **B**.

## Diseño

### Config

Dos claves nuevas, obligatorias, en `config.yaml` y `config.prueba.yaml`:

```yaml
formato: audio                 # audio | video
subtitulos_sin_fecha: true     # bajar subtítulos de los videos sin fecha en el título
carpeta_salida: /mnt/e/audiencias
```

- `formato` acepta solo `audio` o `video`; otro valor es `ConfigError`.
- `calidad_max` se mantiene y solo aplica con `formato: video`.
- `config.yaml` → `carpeta_salida: /mnt/e/audiencias`. `config.prueba.yaml` → `/mnt/e/audiencias/prueba`.
- **`carpeta_salida` debe existir** al cargar la config; si no, `ConfigError` con un mensaje que sugiera revisar que el disco esté conectado. Motivo: si E: no está montado, `/mnt/e` sigue existiendo como carpeta vacía en WSL y el scraper escribiría en el disco de WSL sin avisar. Esto reemplaza el `mkdir(parents=True)` implícito de la carpeta raíz (las subcarpetas sí se siguen creando solas). La subcarpeta `prueba` se crea como parte del trabajo.

### Audio

- Con `formato: audio`: formato `ba[ext=m4a]/ba` y el postprocessor `FFmpegExtractAudio` con `preferredcodec: m4a`. El archivo final siempre es `.m4a`.
- Con `formato: video`: se mantiene el formato y el `.mp4` actuales.
- Carpeta: `audios/<fuente>/<año>/` con audio, `videos/<fuente>/<año>/` con video. El nombre del archivo no cambia (`{yyyy-mm-dd}_{organo}_{video_id}`).
- Estimación de tamaño para el dry-run con audio: 16 000 bytes/s (128 kbps, unos 58 MB por hora).
- El `download_archive.txt` no distingue audio de video: si se cambia `formato` con la misma `carpeta_salida`, lo ya bajado en el otro formato no se vuelve a bajar. Se documenta en el README: usar otra `carpeta_salida` al cambiar de formato.

### Subtítulos

- Idioma: español, original. Se piden con `writesubtitles` y `writeautomaticsub`; yt-dlp prefiere los subtítulos subidos por el canal cuando existen para ese idioma y si no usa los automáticos.
- Formato de archivo: `srt` (texto plano con tiempos, legible por cualquier IA).
- Debe quedar **un solo archivo de subtítulos en español por video**.
- **Videos descargados:** el `.srt` queda junto al audio, con el mismo nombre base. Ese video ya se extrae para descargarlo, así que los subtítulos casi no cuestan datos extra.
- **Videos sin_fecha** (si `subtitulos_sin_fecha: true`): se hace una extracción sin descarga de media y se guarda el `.srt` en `subtitulos_sin_fecha/<fuente>/<video_id>.<ext>`. Esa misma extracción trae `upload_date` y `description`: se llenan `fecha_publicacion` y `descripcion` de la fila, que también le sirven a la otra IA.
- Orden dentro de cada fuente: primero las descargas de audio, después los subtítulos de los sin_fecha.
- Antes de cada consulta de subtítulos de un sin_fecha se respeta `pausa_entre_descargas_seg`, igual que entre descargas.
- Cuando a un sin_fecha se le llena la fecha y pasa a descargarse, su `.srt` se vuelve a bajar junto al audio. Es un costo mínimo y deja cada audio con su transcripción al lado.

### CSV

Dos columnas nuevas, después de `ruta_archivo`:

| Columna | Contenido |
|---|---|
| `subtitulos` | vacío (no se intentó) / `descargado` / `no_disponible` / `error` |
| `ruta_subtitulos` | ruta del `.srt` relativa a `carpeta_salida`; vacía si no hay |

Reglas de re-ejecución. Aplican igual a las filas `sin_fecha` (si `subtitulos_sin_fecha: true`) y a las `descargado`:

- `descargado` con el archivo presente → no se vuelve a pedir.
- `no_disponible` → no se vuelve a pedir (ahorro de datos). Si el usuario borra la celda, se reintenta en la siguiente corrida. Esto cubre transmisiones recientes cuyos subtítulos YouTube genera después.
- `error` o vacío → se pide.
- Para una fila `descargado` (incluidas las que se marcan como descargadas por estar en `download_archive.txt`), "pedir" es una extracción sin descarga de media que deja el `.srt` junto al audio ya bajado. El audio no se vuelve a bajar. Estas consultas corren después de las descargas y cuentan en la línea de pendientes del `--dry-run`. *(Decisión del diseñador: sin esto, un audio bajado justo después de una transmisión quedaría sin transcripción para siempre.)*
- El `estado` de la fila no cambia por los subtítulos.

Clasificación de fallos *(decisión del diseñador, para cumplir el anti-objetivo de no gastar datos repetidos)*:

- `error` (se reintenta): solo fallos transitorios. Son HTTP 429 o 5xx, "Sign in to confirm you're not a bot", y timeouts o errores de conexión.
- `no_disponible` (no se reintenta): todo lo demás. Eso incluye un video sin subtítulos en español, privado, members-only o con restricción de edad, y un subtítulo que falla con un error no transitorio.
- El mensaje de yt-dlp queda en `motivo` en los dos casos, con un prefijo `subtítulos:`, sin pisar el motivo de la fila (`sin fecha en el título`).

Un CSV viejo de 13 columnas se lee sin problema: las columnas nuevas quedan vacías.

### Dry-run y resumen

- `--dry-run` agrega una línea: `Subtítulos de sin_fecha pendientes: N consultas (~N MB)`, con 1 MB por consulta (la cifra del README). Si `subtitulos_sin_fecha` es `false`, la línea lo dice. El total de GB usa la estimación de audio cuando `formato: audio`.
- La corrida real agrega `Subtítulos: X` al resumen final.

### README

Actualizar Configuración (claves nuevas y la nota sobre cambiar de formato), Salida (árbol con `audios/`, `.srt` y `subtitulos_sin_fecha/`, ruta en E:), la tabla de columnas, la sección de sin_fecha (los subtítulos y la descripción ayudan a la otra IA a sacar la fecha), Re-ejecución (reglas de `subtitulos`) y Tiempos y espacio (unos 58 MB por hora de audio). Corregir la frase de Salida que todavía dice que la carpeta del año sale de la fecha de publicación cuando el título no trae fecha: ya no es así desde el cambio sin_fecha.

## Lo que queda al builder

- El código de idioma exacto que pide yt-dlp para el español original (`es`, `es-orig` u otro) y cómo garantizar un solo archivo. Se verifica en la prueba en vivo con un video. Criterio: un `.srt` en español por video, el original antes que una traducción.
- Cómo encontrar el archivo de subtítulos que generó yt-dlp para guardar su ruta.
- Cómo aislar el fallo de los subtítulos de la descarga del audio. yt-dlp aborta la descarga si falla un subtítulo, salvo que se configure lo contrario; el requisito es el anti-objetivo de arriba, no un mecanismo en particular.
- La forma de los cambios en `YoutubeCliente`, el protocolo `Cliente` y el `FakeCliente` de los tests.

## Aceptación

1. Suite completa verde, sin red.
2. Con permiso del usuario (wifi): `uv run audiencias --config config.prueba.yaml --dry-run` y luego la corrida real. Se verifica: los `.m4a` en `/mnt/e/audiencias/prueba/audios/…`, un `.srt` junto a cada uno, `.srt` de algunos sin_fecha en `subtitulos_sin_fecha/`, y que una segunda corrida no vuelva a pedir subtítulos de los sin_fecha ya resueltos.
