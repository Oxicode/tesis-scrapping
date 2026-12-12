# Audio de los videos sin fecha y subtítulos de YouTube apagados — diseño corto

## Intención

YouTube bloquea (429) los pedidos de subtítulos y el usuario no confía en las transcripciones automáticas
de YouTube. La transcripción se hará después con Whisper sobre todos los audios (tarea pendiente en el
README). Ahora el objetivo es bajar audio de YouTube, incluidos los videos sin fecha en el título, que hoy
no se bajan.

## Enfoques

1. Solo apagar los subtítulos: deja sin audio a los videos sin fecha, que Whisper necesita para fecharlos.
2. **Elegido:** bajar también el audio de los sin fecha en una carpeta aparte y apagar los subtítulos de
   YouTube con una clave de config (el código queda).
3. Usar la fecha de publicación como fecha de la audiencia: descartado por el usuario desde el inicio.

## Diseño (aprobado por el usuario)

1. Los videos `sin_fecha` (pasan keywords y duración, falta la fecha) se bajan a
   `<carpeta_salida>/<audios|videos>/<FUENTE>/sin_fecha/<video_id>.<ext>`. En el CSV siguen con
   `estado = sin_fecha` y `motivo = sin fecha en el título`, con `ruta_archivo`, `fecha_descarga`,
   `fecha_publicacion` y `descripcion` llenos. No se filtran por año: la fecha no se conoce.
2. Si después se llena `fecha_audiencia` (otra IA, Whisper o a mano), la corrida siguiente mueve el audio y
   sus archivos hermanos (`.info.json`, `.es.srt`) a la ruta con fecha y marca `descargado`, sin volver a
   bajarlo. Si con esa fecha no pasa el filtro (por ejemplo, otro año), queda `filtrado` conservando
   `ruta_archivo`; el archivo no se toca. El script nunca borra archivos.
3. `subtitulos_sin_fecha` se reemplaza por `subtitulos_youtube` (bool, obligatoria). En `false` no se pide
   ningún subtítulo a YouTube. En `true`, cada audio (con o sin fecha) pide su `.es.srt` al lado. La carpeta
   `subtitulos_sin_fecha/` deja de usarse; lo ya bajado no se toca. Una config con la clave vieja da un
   error que nombra la nueva.
4. README: sección "Tarea pendiente: transcribir con Whisper" para todos los audios.

## Decisiones del agente

- La línea de conteo pasa a `TC: N videos → B para bajar (S sin fecha) · F filtrados · Y ya bajados`.
- "Descargados" del resumen incluye los audios sin fecha bajados en la corrida.
- Un sin fecha que está en el download archive pero cuyo archivo no está en `sin_fecha/` no se intenta
  bajar (yt-dlp lo saltaría): queda `sin_fecha` sin ruta.
