# Prompt: scraper de audiencias públicas del Perú

## Contexto

Estoy haciendo una tesis de maestría y necesito armar un dataset de videos de audiencias públicas de temas legales del Perú. Las instituciones las publican en sus canales oficiales de YouTube. Quiero un scraper que **descargue los videos y guarde metadata básica**. No incluye transcripción ni análisis de contenido.

## Objetivo

Construye en Python 3.12 una herramienta de línea de comandos que:

1. Liste los videos de 3 canales oficiales de YouTube.
2. Los filtre por fuente, año y duración, todo configurable.
3. Descargue solo los videos que pasen los filtros.
4. Registre todos los videos evaluados en un `metadata.csv`, también los que se filtraron.

Usa `yt-dlp`, como librería o CLI, para listar, leer metadata y descargar. `ffmpeg` ya está instalado en la máquina. No uses la YouTube Data API: pide API key y tiene cuota.

## Fuentes

Revisa las dos pestañas de cada canal (`/videos` y `/streams`) y elimina duplicados por `video_id`, porque las audiencias suelen publicarse como transmisiones en vivo. Usa las URLs con channel ID: el handle del PJ tiene tilde y se rompe al codificarlo.

| Fuente | Canal | Channel ID | Filtro de título |
|---|---|---|---|
| `TC`: Tribunal Constitucional | https://www.youtube.com/@tribunalconstitucionaldelperu | `UCsJUUlnSgzaIFeA_ZAyz4lA` | Incluir: `Audiencia Pública`. Excluir: `Noticiero` |
| `JNE`: Jurado Nacional de Elecciones | https://www.youtube.com/@jneperu | `UCxWXQ1Ma8gHkMRxtOMc6K_Q` | Incluir: `Audiencia Pública` |
| `PJ`: Poder Judicial | https://www.youtube.com/channel/UCvCLoltBg5y32b0oBG8j0EQ | `UCvCLoltBg5y32b0oBG8j0EQ` | Incluir: `juicio oral`, `audiencia`, `prisión preventiva`, `investigación preparatoria`, `apelación`, `casación`, `lectura de sentencia`. Excluir: `Poder Judicial Responde` |

Las keywords de inclusión y exclusión deben compararse sin distinguir mayúsculas ni tildes, y deben ser configurables por fuente.

Ten en cuenta lo que ya se observó en los canales:

- **TC:** el mismo título puede aparecer en 2 videos distintos, porque la transmisión a veces se corta en partes. Guarda ambos, ya que se distinguen por `video_id`.
- **PJ:** el canal mezcla juicios orales con clips de divulgación de 1 a 4 minutos. Esos clips los elimina el filtro de duración mínima.
- **Todas las fuentes:** salta las transmisiones en vivo, las programadas y las que tengan duración 0 o desconocida. Márcalas como `filtrado`.

## Configuración (`config.yaml`)

```yaml
anios: [2026]            # array: se pueden agregar más años, ej. [2024, 2025, 2026]
calidad_max: 720         # altura máxima del video en px
pausa_entre_descargas_seg: 5
carpeta_salida: ./data

fuentes:
  TC:
    activa: true
    duracion_min_min: 10
    duracion_max_min: 60
    incluir: ["Audiencia Pública"]
    excluir: ["Noticiero"]
  JNE:
    activa: true
    duracion_min_min: 10
    duracion_max_min: 60
    incluir: ["Audiencia Pública"]
    excluir: []
  PJ:
    activa: true
    duracion_min_min: 10
    duracion_max_min: 60
    incluir: ["juicio oral", "audiencia", "prisión preventiva", "investigación preparatoria", "apelación", "casación", "lectura de sentencia"]
    excluir: ["Poder Judicial Responde"]
```

## Reglas de filtrado

Aplica las reglas en este orden y anota en `motivo` la primera que falle:

1. La fuente está `activa`.
2. El título cumple las keywords de `incluir` y no tiene ninguna de `excluir`.
3. No es una transmisión en vivo ni programada, y su duración es mayor a 0.
4. El año de `fecha_audiencia` está en `anios`. Si el título no tiene fecha, usa la fecha de publicación de YouTube.
5. `duracion_min_min ≤ duración ≤ duracion_max_min` (en minutos).

Filtra **antes** de descargar. Para listar, usa metadata plana (flat) siempre que sea posible.

## Metadata (`data/metadata.csv`)

Escribe una fila por cada video evaluado. Codifica el archivo en UTF-8 con BOM para que Excel muestre bien las tildes.

| Columna | Contenido |
|---|---|
| `fuente` | `TC` / `JNE` / `PJ` |
| `video_id` | ID de YouTube |
| `url` | `https://www.youtube.com/watch?v=<video_id>` |
| `titulo` | Título original |
| `fecha_audiencia` | **Formato `dd/mm/yyyy`**, sacada del título. Vacía si el título no trae fecha |
| `fecha_publicacion` | Fecha de publicación en YouTube, en `dd/mm/yyyy` |
| `organo` | TC: `Pleno` / `Sala Primera` / `Sala Segunda` (del título). JNE: `Pleno`. PJ: vacío |
| `duracion_seg` | Duración en segundos |
| `descripcion` | Descripción del video |
| `ruta_archivo` | Ruta local del video. Vacía si no se descargó |
| `fecha_descarga` | `dd/mm/yyyy HH:MM` |
| `estado` | `descargado` / `filtrado` / `error` |
| `motivo` | Por qué se filtró o el mensaje de error. Vacío si se descargó |

Además, guarda el JSON completo que devuelve yt-dlp para cada video descargado, junto al archivo de video.

### Parser de fechas: casos que deben pasar como tests

| Título | `fecha_audiencia` | `organo` |
|---|---|---|
| `Transmisión \| 🎥📡📶 Audiencia Pública de Sala Primera, Lima 01 de diciembre de 2026 🎥📡📶 \| 9:00 A. M.` | `01/12/2026` | `Sala Primera` |
| `Transmisión \| 🎥📡📶 Audiencia Pública de Pleno, Lima 24 de noviembre de 2026 🎥📡📶 \| 9:15 A. M.` | `24/11/2026` | `Pleno` |
| `Transmisión \| 🎥📡📶 Audiencia Pública de Sala Segunda, Lima 4 de noviembre de 2026 🎥📡📶 \| 9:15 A. M` | `04/11/2026` | `Sala Segunda` |
| `18 de Agosto 2026 _Audiencia Pública 9:30 AM` (JNE: no tiene "de" antes del año) | `18/08/2026` | `Pleno` |
| `🔴#EnVivo \| JUICIO ORAL CONTRA <NOMBRE> Y OTROS` (PJ: sin fecha) | vacío; el año se toma de `fecha_publicacion` | vacío |

Los meses vienen en español y pueden estar en mayúscula o minúscula. Acepta `setiembre` y `septiembre`.

Casos que deben quedar como `filtrado`:

- `Transmisión | Programa # 47 | 🎥📡📶 Noticiero Constitucional 30-11-2026` (TC, keyword excluida)
- `🔴#EnVivo | Poder Judicial Responde Tema: Derechos laborales.` (PJ, keyword excluida)

## Estructura de salida

```
data/
  metadata.csv
  videos/
    TC/2026/2026-11-24_Pleno_<video_id>.mp4
    TC/2026/2026-11-24_Pleno_<video_id>.info.json
    JNE/2026/2026-08-18_Pleno_<video_id>.mp4
    PJ/2026/2025-10-24_<video_id>.mp4
```

## Comportamiento

- **Re-ejecutable:** si se corre de nuevo, no vuelve a descargar lo que ya está. Usa el download archive de yt-dlp y actualiza el CSV sin duplicar filas.
- **Modo `--dry-run`:** lista qué se descargaría, cuántos videos son y cuánto suman en horas y en GB estimados, sin descargar nada. Úsalo antes de cada corrida grande.
- **Pausa** configurable entre descargas, para no saturar YouTube.
- **Errores:** si un video falla, regístralo como `error` con el mensaje y sigue con el siguiente. Una falla no detiene la corrida.
- **Opciones del CLI:** `--fuente TC` para correr una sola fuente y `--config otra.yaml` para usar otra configuración.

## Fuera de alcance

- Transcripción, resúmenes o cualquier análisis del contenido.
- Facebook (Justicia TV) y otras fuentes que no sean estos 3 canales.
- Interfaz gráfica.

## Criterios de aceptación

1. Los tests del parser de fechas y de los filtros pasan con los títulos de arriba.
2. `--dry-run` con `anios: [2026]` lista videos reales de los 3 canales.
3. Una corrida real descarga al menos 1 video por fuente y el CSV muestra `fecha_audiencia` en `dd/mm/yyyy`.
4. Una segunda corrida no descarga nada nuevo y no duplica filas en el CSV.
5. Un `README.md` explica cómo instalar, configurar y correr la herramienta.
