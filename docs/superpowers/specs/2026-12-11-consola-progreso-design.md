# Mensajes y barra de progreso en la consola

Fecha: 11/12/2026. Diseño corto (cambio chico), aprobado por el usuario en la conversación.

## Por qué

El usuario corrió el scraper y sintió que faltaban mensajes. Hay tramos mudos: el listado de cada canal (10 s o más), las pausas de 5 s, la descarga del audio (la barra de yt-dlp está apagada) y los subtítulos que salen bien. Además, el aviso "no impersonate target is available" se repite en cada subtítulo y no aporta.

## Objetivos

- Ver en todo momento qué está haciendo el script: spinner mientras lista, barra por fuente, barra por archivo con bytes, velocidad y tiempo restante, y un mensaje por cada audio o subtítulo terminado.
- Avisos y errores en color, impresos encima de las barras.
- Resumen final en tabla. La lista del `--dry-run` también en tabla.

## No objetivos

- Cambiar qué se descarga o cómo se filtra.
- Interfaz interactiva o TUI.

## Anti-objetivos

- Que los tests necesiten red o una terminal real.
- Que el runner dependa de la librería de consola.
- Que la salida redirigida a un archivo quede llena de códigos de barra.

## Enfoques

1. **`rich`, con un objeto de progreso inyectado en el runner** (elegido). El runner avisa de los pasos a un `Progreso` y los mensajes siguen saliendo por `logging`. La CLI implementa `Progreso` con `rich` y usa `RichHandler` para los logs. El runner y los tests no conocen `rich`.
2. **`rich` usado directamente dentro del runner.** Es más simple, pero acopla el runner a la pantalla y complica los tests.
3. **`tqdm`.** Solo hace barras: los mensajes y los colores quedarían aparte o mezclados.

## Diseño

- **Dependencia nueva:** `rich`.
- **Banner inicial:** `audiencias · audio · /mnt/e/audiencias · fuentes: JNE, PJ`, y `· dry-run` cuando corresponda.
- **Listado:** un spinner `<fuente>: listando canal…`. Al terminar la evaluación, una línea por fuente: `JNE: 825 videos → 1 para bajar · 0 sin fecha · 824 filtrados · 0 ya bajados`.
- **Barra de la fuente:**
  - El total de tareas es 2 por cada audio a bajar (el audio y sus subtítulos) más los subtítulos ya encolados.
  - Si una descarga falla, avanza 2, porque sus subtítulos no se piden.
  - La descripción de la barra cambia durante la pausa (`esperando 5 s`) y durante cada consulta (`subtítulos <id>`).
- **Barra del archivo:** usa los `progress_hooks` de yt-dlp (`downloaded_bytes`, `total_bytes` o `total_bytes_estimate`). En `formato: video` se reinicia con cada archivo (video y audio); se acepta así.
- **Mensajes por log:**
  - `✓ audio <archivo> (<MB>)` y `✗ audio <id>: <error>`.
  - `✓ srt <archivo>`, `– srt <id>: sin subtítulos en español` y `✗ srt <id>: <error>`.
- **El aviso "impersonate" de yt-dlp** pasa a nivel debug.
- **Resumen final:** tabla con evaluados, descargados, filtrados, sin fecha, subtítulos y errores.
- **Dry-run:** tabla con fuente, fecha, duración y título. Las líneas de totales siguen siendo texto.
- **Sin terminal** (salida redirigida): `rich` no anima las barras y los mensajes salen igual.

## Lo que queda al builder

Columnas exactas de las barras, colores y nombres internos del protocolo `Progreso`.
