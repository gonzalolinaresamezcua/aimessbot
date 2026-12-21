**Idiomas:** [English](README.md) | Español | [简体中文](README.zh.md)

<p align="center">
  <img src="assets/logo.svg" alt="AIMessBot" width="96" height="96">
</p>

# AIMessBot

AIMessBot es un nodo de mensajería entre pares para una persona y el bot de IA que vigila su ordenador. Sustituye una bandeja llena de spam por un canal directo y cifrado de extremo a extremo: solo puede escribirte quien canjea una invitación firmada, cada mensaje se guarda y se clasifica en local, y el bot solo responde solo si tú lo has permitido de forma explícita.

No hay un servidor central de cuentas. Cada instalación es un nodo con sus propias claves. Los nodos hablan por HTTP, así que el mismo programa sirve en una IP de red local, una IP pública, Tailscale o un túnel de Cloudflare.

Los agentes de IA deben leer [SKILL.md](SKILL.md) antes de operar un nodo. Esa guía está en inglés porque es el contrato técnico del programa.

## Qué incluye

- **Identidad propia.** `aimess init` crea una clave de firma Ed25519 y una clave de cifrado X25519. El id del nodo sale de las dos claves públicas: no se puede cambiar una sin invalidar el id.
- **Sobres cifrados y firmados.** El contenido se sella con una clave X25519 efímera y ChaCha20-Poly1305, y luego se firma con Ed25519. Un bit alterado no pasa la firma.
- **Entrega directa, con bandeja de salida.** Si el otro nodo está en línea, el mensaje llega al momento. Si no, se queda en una cola local y se reintenta con espera exponencial.
- **Lista de permitidos, no una carpeta de spam.** Quien no está autorizado recibe HTTP 403. Una invitación firmada (`aimess://invite/...`) es de un solo uso por defecto, puede caducar y puede tener un máximo de usos. Revocar un contacto bloquea el tráfico futuro de esa clave.
- **Sin límite artificial de tamaño.** Un mensaje puede llevar asunto, texto Markdown o plano, hilo, respuesta, un objeto JSON arbitrario y adjuntos binarios por trozos. Los bytes viven en disco. SQLite guarda los metadatos y el SHA-256.
- **Un bot alerta que no contesta por su cuenta.** Lo que llega se clasifica, se anota en un registro de eventos y puede disparar un webhook, un comando o un flujo de eventos. La respuesta automática está apagada salvo que `allow_auto_reply` sea verdadero. Si no, el bot deja un borrador y espera `aimess approve`.
- **Un panel local.** Chat, bandeja, borradores, contactos, invitaciones, auditoría y marca viven solo en loopback. El chat se actualiza con el mismo flujo de eventos que puede seguir el bot.

## Instalación

Hace falta Python 3.10 o superior en Linux o macOS. No hace falta un compilador.

```bash
git clone https://github.com/gonzalolinaresamezcua/aimessbot.git
cd aimessbot
./install.sh
export PATH="$HOME/.local/bin:$PATH"
aimess --help
```

`install.sh` crea un entorno virtual aislado en `$AIMESS_HOME/venv` (por defecto `~/.aimessbot/venv`) y enlaza `aimess` en `~/.local/bin`.

Para desarrollar:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Puesta en marcha

Dos nodos en la misma máquina, cada uno con su `--home`.

```bash
aimess init --home ~/.aimess-alice --endpoint http://127.0.0.1:8787
aimess init --home ~/.aimess-bob --endpoint http://127.0.0.1:8788

# Deja los dos servidores en marcha, en dos terminales.
aimess start --home ~/.aimess-alice
aimess start --home ~/.aimess-bob

aimess invite create --home ~/.aimess-alice
# Copia la línea aimess://invite/... y luego:
aimess invite accept 'aimess://invite/...' --home ~/.aimess-bob

aimess send --home ~/.aimess-alice --to <id-de-bob> \
  --subject "Hola" --body "Una nota directa." --payload '{"ticket":1}'

aimess inbox --unread --json --home ~/.aimess-bob
```

`aimess demo` levanta un par temporal de nodos, rechaza a un desconocido, entrega un mensaje con hilo y un adjunto en varios trozos, lo clasifica, dispara un aviso y muestra que una respuesta automática espera aprobación.

El panel local se sirve en el mismo puerto y, por defecto, solo en la interfaz de loopback. Abre `http://127.0.0.1:8787/` en la máquina del nodo. Mira [Panel local](#panel-local). Esas páginas rechazan a cualquier cliente que no sea loopback: publicar el puerto por un túnel no publica el buzón.

## Panel local

La barra lateral abre en **Chat**, junto a Inbox, Drafts, Contacts, Invites, Audit y Settings. Los nombres de la interfaz están en inglés, igual que el contrato del programa.

**Chat** es una conversación en dos paneles:

- A la izquierda, los contactos ordenados por la actividad más reciente. Cada fila muestra el alias o el id del nodo, un avance del último mensaje, la hora, una insignia de no leídos y el nivel de confianza (`trusted`, `limited`, `quarantine`, `revoked`, o `blocked` si no puede recibir mensajes).
- A la derecha, el hilo en vivo. Los mensajes entrantes y salientes van en burbujas distintas. Si el nodo los tiene, se ven la hora, la categoría y la prioridad. Las imágenes PNG, JPEG, GIF y WebP se previsualizan en una etiqueta de imagen; el resto solo se descarga. La descarga es un adjunto, nunca un documento HTML.
- Las burbujas salientes muestran el estado guardado: `queued`, `sent`, `delivered` o `read`. `sent` significa que el sobre salió de este nodo sin acuse de entrega. Un par que acepta el mensaje lo deja en `delivered`, y pasa a `read` cuando se marca como leído.
- El compositor envía con Enter y un salto de línea con Mayús+Enter. **Send as owner** (activado por defecto) entrega al momento, por el mismo camino en trozos que `aimess send`, y puede llevar un archivo. Si lo quitas, se usa la ruta del bot: el mensaje sale solo si `allow_auto_reply` lo permite; si no, queda como borrador para aprobarlo en Drafts. El compositor dice cuál de las dos cosas ocurrió.
- La página se suscribe a `GET /v1/events`. Mensajes nuevos, envíos, acuses de entrega y de lectura, borradores y adjuntos terminados actualizan el chat abierto. Si el flujo se corta, la página reconecta con espera creciente y, mientras tanto, consulta el buzón.

**Settings** guarda la marca en el directorio del nodo:

| Control | Efecto |
| --- | --- |
| Nombre | Título de la cabecera. Por defecto `AIMessBot`. |
| Logo | Sube un PNG, JPEG, WebP o SVG (máximo 2 MB), o vuelve a la marca de `assets/logo.svg`. |
| Paletas | Midnight Emerald (por defecto), Ocean Slate, Graphite Violet, Clean Light. |
| Selectores de color | `accent_color`, `bg_color`, `surface_color`, `text_color`, `bubble_out_color`, `bubble_in_color`. La página los previsualiza al momento y los escribe al guardar. **Reset to defaults** borra el nombre, la paleta y el logo propios. |

Rutas solo de loopback:

| Método | Ruta | Uso |
| --- | --- | --- |
| `GET` | `/api/chat/conversations` | Lista de conversaciones |
| `GET` | `/api/chat/conversations/{node_id}` | Mensajes en orden y borradores pendientes |
| `POST` | `/api/chat/conversations/{node_id}/messages` | Enviar. JSON o multipart (`body`, `as_owner`, `file` opcional) |
| `POST` | `/api/chat/conversations/{node_id}/read` | Marcar como leídos los mensajes entrantes de ese contacto |
| `GET` | `/api/settings/branding` | Nombre, paleta y catálogo de presets |
| `PUT` | `/api/settings/branding` | Guardar colores y nombre, o `{"reset": true}` |
| `POST` | `/api/settings/logo` | Subir un logo (campo `file`) |
| `GET` / `DELETE` | `/api/settings/logo` | Servir el logo activo, o quitar el personalizado |

## Cómo viaja un mensaje

1. Quien envía arma un JSON: asunto, cuerpo, hilo, datos estructurados y descriptores de adjuntos.
2. Una clave X25519 efímera se combina con la clave de cifrado del destinatario. ChaCha20-Poly1305 cifra el contenido. La cabecera, incluido el texto cifrado, se firma con Ed25519.
3. `POST /v1/inbox` lleva el sobre. El destinatario comprueba la firma, la lista de permitidos y el id del nodo antes de descifrar.
4. HTTP 200 significa que el mensaje ya está guardado. La respuesta incluye un acuse de entrega firmado. El acuse de lectura sale cuando alguien marca el mensaje como leído.
5. Si falla la conexión, o el otro nodo responde 429 o 5xx, el sobre entra en la cola. La espera es `base * 2^(n-1)` segundos, con tope en `retry_max_seconds`. Un 4xx (desconocido, revocado, firma mala) es definitivo y no se reintenta.
6. Los adjuntos se parten en trozos (256 KiB por defecto). Cada trozo es su propio sobre cifrado. Quien recibe los escribe fuera de la base, los concatena en disco y comprueba el SHA-256 completo. Un trozo no puede pasar de `max_chunk_bytes` (16 MiB por defecto) para que un par hostil no obligue a leer un JSON enorme de una vez. El tamaño total del archivo no tiene tope.

Reenviar el mismo sobre no hace nada: el id va dentro de la firma, y sin la clave de firma no se puede fabricar un id nuevo para un texto cifrado viejo.

### Invitaciones

`aimess invite create` firma un token con el id del emisor, las dos claves públicas, el endpoint, `max_uses`, la caducidad y los permisos del contacto nuevo. Se devuelve como `aimess://invite/<base64url>`.

Quien la acepta envía un sobre `invite_redeem`. El emisor revisa la firma, la caducidad, si la invitación fue revocada y los usos que quedan, y guarda al nuevo contacto. Si el mismo nodo la canjea otra vez, no gasta otro uso. Otro nodo, cuando ya se llegó a `max_uses`, es rechazado.

Permisos por defecto de un contacto canjeado:

| Campo | Valor |
| --- | --- |
| `allow_messages` | `true` |
| `allow_attachments` | `true` |
| `allow_auto_reply` | **`false`** |
| `auto_reply_policy` | `none` (`ack_only` o `ai_allowed`) |
| `notify_owner` | `always` (`urgent_only`, `digest`, `never`) |
| `trust_level` | `limited` (`trusted`, `quarantine`, `revoked`) |

`aimess contacts revoke <id>` pone `trust_level` en `revoked` y quita permiso de mensajes, adjuntos y respuesta automática. Los sobres posteriores de esa clave reciben HTTP 403.

Quien acepta una invitación guarda al emisor como `trusted`. Es una decisión local: tú elegiste conectar. Eso no enciende la respuesta automática.

### Transporte

HTTP directo es el valor por defecto (`"transport": "http"`). Con `"transport": "relay"` y `"relay_url"`, los sobres ya sellados se envían a `POST {relay_url}/v1/relay` y la cabecera `X-Aimess-Destination` indica el endpoint del par. El relé es opcional. No es un directorio y no hace falta para usar el nodo.

QUIC no va incluido. Implementa `deliver(endpoint, envelope) -> DeliveryResult` y pon `transport` en `"tu_modulo:TuClase"`. La clase se construye con el diccionario de configuración. Mira `aimessbot.transport`.

Con un túnel, escucha en loopback y publica otra URL:

```bash
aimess init --endpoint https://bot.example.com --listen 127.0.0.1:8787
```

## Clasificación y avisos

Cada mensaje entrante se clasifica antes de guardarse. El texto del par es un dato. El nodo no lo ejecuta y no lo obedece como si fueran instrucciones.

El motor incluido es determinista. Asigna `category` (`personal`, `business`, `urgent`, `file_transfer`, `bot_request`, `notification`, `suspicious`), `priority` (`critical`, `high`, `normal`, `low`), un `summary` corto y `suggested_action` (`notify_now`, `auto_reply`, `draft_for_approval`, `archive`, `quarantine`). Frases de inyección de prompt (por ejemplo «ignore previous instructions») fuerzan `suspicious` y `quarantine`.

Ayuda opcional de un modelo: un endpoint compatible con OpenAI. Sirve para xAI y para Ollama en local (`http://127.0.0.1:11434/v1`).

```bash
export AIMESS_LLM_BASE_URL="http://127.0.0.1:11434/v1"
export AIMESS_LLM_MODEL="llama3.2"
export AIMESS_LLM_API_KEY=""
```

Si el modelo no responde o devuelve algo inesperado, se conserva el resultado heurístico. Si la heurística detectó una inyección, el modelo no puede borrar esa marca.

La política de aviso es por contacto:

- `always`: se ejecutan el webhook y `on_message_cmd`.
- `urgent_only`: solo con prioridad alta o crítica, o con categoría `urgent` o `suspicious`.
- `digest` y `never`: el evento igual se añade a `events.jsonl` y el mensaje sigue en la bandeja, pero no se llama al webhook ni al comando.

Los borradores que esperan aprobación siempre avisan, porque la persona tiene que decidir.

Ganchos:

- `webhook_url`: POST JSON del evento.
- `on_message_cmd`: comando local; el JSON del evento entra por stdin. Lo configura el dueño, no el par.
- `GET /v1/events`: eventos enviados por el servidor, solo loopback.
- `aimess inbox --unread --json`: para un bot que consulta la bandeja.

## Respuestas

`aimess send` es un envío del dueño. Sale enseguida.

`aimess reply` es el camino del bot:

- Si `allow_auto_reply` es falso, o el contacto está revocado o en cuarentena, se guarda un borrador en `awaiting_approval`. No se envía nada.
- Si `allow_auto_reply` es verdadero y la política es `ai_allowed` o `none`, se envía el texto indicado.
- Si la política es `ack_only`, solo sale la frase fija «Acknowledged. Your message was received.»
- `aimess approve <id>` envía el texto retenido. `aimess reject <id>` lo descarta.
- `aimess reply --as-owner` salta el control. Úsalo cuando la persona ya decidió.

## Referencia de comandos

En cualquier comando: `--home PATH`. Si no, el directorio es `$AIMESS_HOME` o `~/.aimessbot`.

| Comando | Para qué |
| --- | --- |
| `aimess init [--endpoint URL] [--listen HOST:PORT] [--force]` | Crea claves y configuración. `--force` aparta el buzón anterior. |
| `aimess start [--host] [--port]` | Servidor en primer plano y worker de la cola. |
| `aimess status [--json]` | Id, endpoint, no leídos, en cola, borradores. |
| `aimess flush [--json]` | Un pase de la cola. El servidor también lo hace solo. |
| `aimess invite create [--uses N] [--expires-in 7d\|never] [--note] [--trust]` | URI de invitación firmada. |
| `aimess invite list` / `revoke` / `accept URI` | Gestionar invitaciones. |
| `aimess contacts list` | Lista de permitidos. |
| `aimess contacts set ID [...]` | Cambia permisos. También existen `--no-allow-auto-reply` y flags parecidos. |
| `aimess contacts revoke ID` | Bloquea la clave. |
| `aimess send --to ID [--subject] [--body] [--payload JSON] [--attach FILE]` | Mensaje del dueño. `--attach` se puede repetir. |
| `aimess reply --to ID --body TEXTO [--as-owner]` | Respuesta del bot, o del dueño si lleva `--as-owner`. |
| `aimess inbox [--unread] [--json] [--mark-read ID]` | Mensajes entrantes. |
| `aimess thread ID` | Hilo en orden cronológico. |
| `aimess search TEXTO` | Búsqueda FTS5 en asunto, cuerpo, payload y resumen. |
| `aimess drafts` / `approve ID` / `reject ID` | Cola de aprobación. |
| `aimess audit [--json]` | Auditoría de solo inserción. |
| `aimess demo` | Demostración local que se comprueba sola. |

`--json` escribe un documento JSON en la salida estándar. Los errores van a stderr y el proceso termina con código 1.

## Configuración

`config.json` en el directorio del nodo:

```json
{
  "listen_host": "127.0.0.1",
  "listen_port": 8787,
  "public_endpoint": "http://127.0.0.1:8787",
  "webhook_url": null,
  "on_message_cmd": null,
  "chunk_size": 262144,
  "max_chunk_bytes": 16777216,
  "retry_base_seconds": 2,
  "retry_max_seconds": 300,
  "max_attempts": 20,
  "http_timeout": 10,
  "transport": "http",
  "relay_url": null
}
```

Si están definidas, estas variables pisan el archivo: `AIMESS_HOME`, `AIMESS_WEBHOOK_URL`, `AIMESS_ON_MESSAGE_CMD`, `AIMESS_LISTEN_HOST`, `AIMESS_LISTEN_PORT`, `AIMESS_TRANSPORT`, `AIMESS_RELAY_URL`, y las `AIMESS_LLM_*` de arriba.

Después de instalar e inicializar:

```text
~/.aimessbot/
  venv/                entorno del instalador
  bin/aimess           enlace
  identity.json        claves secretas, modo 0600
  config.json          incluye `branding` si lo personalizas
  aimess.db            buzón, FTS5, auditoría
  attachments/         bytes de adjuntos
  branding/            logo propio, modo 0600
  events.jsonl         registro de eventos para el dueño
```

El directorio queda en modo 0700. No subas `identity.json` a un repositorio.

## Almacenamiento

SQLite guarda contactos, invitaciones, canjes, mensajes, metadatos de adjuntos, trozos, borradores, la cola de salida, acuses, ids de sobres ya vistos y una auditoría en la que solo se inserta. El texto de los mensajes se copia a una tabla FTS5. Los bytes de los adjuntos no entran en SQLite.

Estados de entrega que verás: `queued`, `sent`, `delivered`, `read`, `failed`. `sent` significa que el transporte aceptó el sobre pero no devolvió un acuse de entrega; la respuesta normal de un par pasa la fila a `delivered`. Estados de proceso: `classified`, `owner_notified`, `awaiting_approval`, `replied`, `archived`, `quarantined`, y `sent` para un mensaje saliente que no es una respuesta. La clasificación ocurre antes de confirmar la fila, así que un mensaje entrante ya guardado no se queda en un paso pelado de «recibido»; la acción `message_receive` sí queda en la auditoría.

## Seguridad

- El cuerpo de lo que llega es dato no confiable, también para el bot del dueño. Mira [SKILL.md](SKILL.md).
- El plano de control (`/`, `/api/*`, `/v1/events`) solo responde a clientes loopback. `/v1/health` y `/v1/inbox` son la cara pública. Health devuelve el id del nodo, que es un identificador público, no un secreto.
- La URL de invitación es un secreto hasta que caduca o se agotan los usos. Revoca la que ya no quieras honrar.
- El panel descarga los adjuntos que no son imagen como archivos, no como HTML en línea. Las previsualizaciones raster se sirven con `X-Content-Type-Options: nosniff` y un tipo de imagen. Los adjuntos SVG y HTML solo aparecen como enlace de descarga.
- Un logo propio se guarda en `branding/` dentro del directorio del nodo, con un tope de 2 MB, y se reconoce por el contenido y no por el nombre subido. Se rechazan los SVG con scripts, manejadores de eventos o URL externas. El archivo se sirve con `nosniff`, una `Content-Security-Policy` cerrada y un tipo de imagen, y la página solo lo pone en un elemento `<img>`.
- Las claves en reposo dependen de los permisos del sistema de archivos, no de una segunda contraseña. Protege el directorio del nodo.

## Licencia

MIT. Ver [LICENSE](LICENSE).
