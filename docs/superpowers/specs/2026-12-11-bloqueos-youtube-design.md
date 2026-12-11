# Bloqueos de YouTube (429) en corridas largas — diseño

## Intención

El usuario quiere dejar el script corriendo toda la tarde y la noche sin vigilarlo. En la primera corrida
completa YouTube respondió `HTTP Error 429: Too Many Requests` al pedir subtítulos. Hoy eso marca
`subtitulos=error` (se reintenta en la próxima corrida) y el script sigue pidiendo cada 5 s, lo que alarga
el bloqueo y, de noche, puede convertir toda la cola en errores. Además el mensaje trae códigos de color
ANSI (`[0;31mERROR:[0m`) que ensucian la consola y la columna `motivo` del CSV.

Éxito: a la mañana siguiente el CSV tiene lo máximo posible bajado, los bloqueos se esperaron en vez de
quemarse, y los mensajes se leen limpios.

## Enfoques

1. **Solo subir la pausa.** Baja la probabilidad de 429, pero una vez bloqueado no se recupera. Descartado
   como solución única (sí se sube la pausa, ver Config).
2. **Cortar los subtítulos al primer 429.** No martilla a YouTube, pero pierde el resto de la noche.
3. **Elegido: esperar y reintentar el mismo pedido, con esperas que crecen.** Se recupera solo cuando
   YouTube levanta el bloqueo y, mientras dura, pide muy poco.

## Diseño

- Esperas por bloqueo: 2, 5, 15 y 30 min (`ESPERAS_BLOQUEO_SEG = (120, 300, 900, 1800)` en el runner).
- Aplica a todo pedido a YouTube: listar canal, `extraer_info`, `descargar` y `bajar_subtitulos`.
- Solo reintenta `ErrorYoutube` con `transitorio=True` (429, 5xx, "not a bot", rate-limited, red caída).
  Lo permanente (video privado, sin subtítulos) y los errores que no son de YouTube no esperan.
- Cada pedido se reintenta hasta 4 veces. Si sigue fallando, sigue el camino de error de hoy
  (`estado=error` o `subtitulos=error`, se reintenta en la próxima corrida) y el script pasa al siguiente.
- El nivel de espera es de la corrida, no del video: si el video siguiente también choca, arranca en la
  espera donde quedó (tope 30 min). Un pedido exitoso lo vuelve a 0.
- Mensajes:
  - log warning por cada espera: `⏸ srt oicIQ52ix6U: ErrorYoutube: HTTP Error 429: Too Many Requests →
    reintento 1/4 a las 18:45` (`audio <id>` / `srt <id>` / `lista <FUENTE>`);
  - estado de la barra mientras espera: `YouTube bloqueó: reintento a las 18:45`;
  - `Resumen.bloqueos` cuenta las esperas y la tabla final lo muestra como fila "Bloqueos".
- `listar_canal`: si fallan todas las pestañas, el `ErrorYoutube` que lanza es transitorio cuando alguna
  de las fallas lo fue (así el listado también espera y reintenta).
- Limpieza de mensajes de yt-dlp: se quitan códigos ANSI y el prefijo `ERROR:` / `WARNING:` en las
  excepciones envueltas y en los warnings que yt-dlp manda al logger.

## Config

- `pausa_entre_descargas_seg: 15` en `config.yaml` (antes 5): de noche sobra tiempo y un ritmo más lento
  provoca menos 429. Decisión del agente, propuesta al usuario y aceptada.
- Keywords ampliadas en `config.yaml` tras revisar los 3.143 títulos rechazados por keyword (pedido del
  usuario): TC `Audiencia`; JNE `Audiencia` más typos reales y `Sesión de deliberación`; PJ tipos de
  audiencia penal (`#EnVivo`, `#Diferido`, `control de acusación`, `tutela de derechos`, …) y
  `Plataforma Judicial` en excluir.

## Fuera de alcance

Jitter en la pausa, esperas configurables por YAML, cookies o PO token para subtítulos.
