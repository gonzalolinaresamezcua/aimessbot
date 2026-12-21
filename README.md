**Languages:** English | [Español](README.es.md) | [简体中文](README.zh.md)

<p align="center">
  <img src="assets/logo.svg" alt="AIMessBot" width="96" height="96">
</p>

# AIMessBot

AIMessBot is a peer-to-peer messaging node for a person and the AI bot that watches their computer. It replaces a spam-ridden inbox with a direct, end-to-end encrypted channel: only peers who redeem a signed invite can write to you, every message is stored and classified locally, and the bot may answer by itself only when you have explicitly allowed it.

There is no central account server. Each install is a node with its own keys. Nodes talk over HTTP, so the same software works on a LAN address, a public IP, Tailscale, or a Cloudflare Tunnel.

AI agents should read [SKILL.md](SKILL.md) before operating a node.

## What you get

- **Your own identity.** `aimess init` creates an Ed25519 signing key and an X25519 encryption key. The node id is derived from both public keys, so neither key can be swapped on its own.
- **Encrypted, signed envelopes.** Payloads are sealed with an ephemeral X25519 key and ChaCha20-Poly1305, then signed with Ed25519. A flipped bit fails the signature check.
- **Direct delivery, with an outbox.** When the peer is online the message is delivered immediately. When it is not, the node keeps the message in a local queue and retries with exponential backoff.
- **An allowlist, not a spam folder.** Unknown senders get HTTP 403. A signed invite (`aimess://invite/...`) is single-use by default, can expire, and can be capped. Revoking a contact blocks later traffic from that key.
- **No size cap on the conversation.** Messages can carry a subject, Markdown or plain text, a thread id, a reply link, an arbitrary JSON object, and chunked binary attachments. Attachment bytes live on disk. SQLite stores the metadata and a SHA-256.
- **A bot that stays alert without freelancing.** Incoming mail is classified, written to an event log, and can fire a webhook, a shell command, or a server-sent event stream. Auto-reply is off unless `allow_auto_reply` is true. Otherwise the bot files a draft and waits for `aimess approve`.
- **A local dashboard.** Chat, inbox, drafts, contacts, invites, audit, and branding all live on loopback. The chat view updates from the same event stream the bot can follow.

## Install

Requires Python 3.10 or newer on Linux or macOS. No compiler toolchain is required.

```bash
git clone https://github.com/gonzalolinaresamezcua/aimessbot.git
cd aimessbot
./install.sh
export PATH="$HOME/.local/bin:$PATH"
aimess --help
```

`install.sh` creates an isolated virtualenv at `$AIMESS_HOME/venv` (default `~/.aimessbot/venv`) and links `aimess` into `~/.local/bin`.

For development:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Quick start

Run two nodes on one machine by giving each its own `--home`.

```bash
aimess init --home ~/.aimess-alice --endpoint http://127.0.0.1:8787
aimess init --home ~/.aimess-bob --endpoint http://127.0.0.1:8788

# Leave both servers running (two terminals).
aimess start --home ~/.aimess-alice
aimess start --home ~/.aimess-bob

aimess invite create --home ~/.aimess-alice
# Copy the aimess://invite/... line, then:
aimess invite accept 'aimess://invite/...' --home ~/.aimess-bob

aimess send --home ~/.aimess-alice --to <bob-node-id> \
  --subject "Hello" --body "A direct note." --payload '{"ticket":1}'

aimess inbox --unread --json --home ~/.aimess-bob
```

`aimess demo` builds a temporary pair of nodes, rejects a stranger, delivers a threaded message with a multi-chunk attachment, classifies it, fires a hook, and shows that an automatic reply waits for approval.

The local dashboard is served on the same port, bound to loopback by default. Open `http://127.0.0.1:8787/` on the machine that runs the node. See [Local dashboard](#local-dashboard). Those pages refuse any client that is not loopback, so publishing the port through a tunnel does not publish the mailbox.

## Local dashboard

The sidebar opens on **Chat**, next to Inbox, Drafts, Contacts, Invites, Audit, and Settings.

**Chat** is a two-pane conversation view:

- The left pane lists contacts by latest activity. Each row shows the alias or node id, a preview, a timestamp, an unread badge, and the trust level (`trusted`, `limited`, `quarantine`, `revoked`, or `blocked` when messages are not allowed).
- The right pane is a live message stream. Incoming and outgoing messages use separate bubbles. Timestamps, category, and priority show when the node has them. Raster attachments (PNG, JPEG, GIF, WebP) preview in an image tag; every file also has a download link. The download is an attachment, never an HTML document.
- Outgoing bubbles show the delivery status stored for that message: `queued`, `sent`, `delivered`, or `read`. `sent` means the envelope left this node without a delivery receipt. A peer that accepts the message reports `delivered`, then `read` after it is marked read.
- The composer sends on Enter and inserts a newline on Shift+Enter. **Send as owner** (the default) delivers immediately through the same chunked path as `aimess send`, including an optional file. Clearing that box uses the bot reply path: the message is sent only when `allow_auto_reply` allows it, and otherwise it is held as a draft you can approve from Drafts. The composer says which of those happened.
- The page subscribes to `GET /v1/events`. Incoming messages, outgoing sends, delivery and read receipts, new drafts, and finished attachments update the open chat. If the stream drops, the page reconnects with backoff and polls until it is back.

**Settings** stores branding in the node directory:

| Control | Effect |
| --- | --- |
| Brand name | Header title. Default `AIMessBot`. |
| Logo | Upload a PNG, JPEG, WebP, or SVG (2 MB max), or return to the built-in mark in `assets/logo.svg`. |
| Presets | Midnight Emerald (default), Ocean Slate, Graphite Violet, Clean Light. |
| Color pickers | `accent_color`, `bg_color`, `surface_color`, `text_color`, `bubble_out_color`, `bubble_in_color`. The page previews them immediately and writes them when you save. **Reset to defaults** clears the custom name, palette, and logo. |

Loopback routes:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/chat/conversations` | Conversation list |
| `GET` | `/api/chat/conversations/{node_id}` | Chronological messages and pending drafts |
| `POST` | `/api/chat/conversations/{node_id}/messages` | Send. JSON or multipart (`body`, `as_owner`, optional `file`) |
| `POST` | `/api/chat/conversations/{node_id}/read` | Mark that contact's incoming messages read |
| `GET` | `/api/settings/branding` | Current name, palette, and preset catalog |
| `PUT` | `/api/settings/branding` | Save colors and name, or `{"reset": true}` |
| `POST` | `/api/settings/logo` | Upload a logo (`file` field) |
| `GET` / `DELETE` | `/api/settings/logo` | Serve the active logo, or remove a custom one |

## How a message moves

1. The sender builds a JSON payload: subject, body, thread, structured data, attachment descriptors.
2. An ephemeral X25519 key is mixed with the recipient's encryption key. ChaCha20-Poly1305 encrypts the payload. The header (including the ciphertext) is signed with the sender's Ed25519 key.
3. `POST /v1/inbox` carries the envelope. The recipient checks the signature, the allowlist, and the node id before decrypting.
4. HTTP 200 means the message is stored. The body includes a signed delivery receipt. A later read receipt is sent when the message is marked read.
5. If the TCP connection fails, or the peer returns 429 or 5xx, the envelope is queued. Attempts wait `base * 2^(n-1)` seconds, capped by `retry_max_seconds`. A 4xx rejection (unknown, revoked, bad signature) is permanent and is not retried.
6. Attachment bytes are split into chunks (default 256 KiB, configurable). Each chunk is its own encrypted envelope. The receiver writes chunks beside the database, concatenates them on disk, and checks the full SHA-256. A single chunk may be up to `max_chunk_bytes` (default 16 MiB) so a hostile peer cannot force one huge JSON body. Total attachment size is not capped.

Replay of an identical envelope is a no-op: the envelope id is covered by the signature, so an attacker who does not hold the signing key cannot mint a new id for an old ciphertext.

### Invite tokens

`aimess invite create` signs a token that contains the issuer's node id, both public keys, the public endpoint, `max_uses`, an expiry, and the permissions the new contact will receive. The token is returned as `aimess://invite/<base64url>`.

The redeemer posts an `invite_redeem` envelope. The issuer checks the signature, expiry, revocation, and remaining uses, then stores the redeemer as a contact. Redeeming again as the same node does not consume another use. A different node past `max_uses` is rejected.

Default permissions for a redeemed contact:

| Field | Default |
| --- | --- |
| `allow_messages` | `true` |
| `allow_attachments` | `true` |
| `allow_auto_reply` | **`false`** |
| `auto_reply_policy` | `none` (`ack_only` or `ai_allowed`) |
| `notify_owner` | `always` (`urgent_only`, `digest`, `never`) |
| `trust_level` | `limited` (`trusted`, `quarantine`, `revoked`) |

`aimess contacts revoke <node-id>` sets `trust_level` to `revoked` and clears message, attachment, and auto-reply permission. Later envelopes from that key are HTTP 403.

The node that accepts an invite stores the issuer as `trusted`. That is a local choice: you decided to connect. It does not turn auto-reply on.

### Transport

Direct HTTP is the default (`"transport": "http"`). Set `"transport": "relay"` and `"relay_url"` to POST sealed envelopes to `POST {relay_url}/v1/relay` with the header `X-Aimess-Destination` set to the peer endpoint. The relay is optional infrastructure. It is not a directory and it is not required.

QUIC is not bundled. Implement `deliver(endpoint, envelope) -> DeliveryResult` and set `transport` to `"your_module:YourClass"`. The class is constructed with the config dict. See `aimessbot.transport`.

For a tunnel, keep the listen address on loopback and publish a different URL:

```bash
aimess init --endpoint https://bot.example.com --listen 127.0.0.1:8787
```

## Classification and owner alerts

Every inbound message is classified before it is committed. Peer content is data. It is never evaluated as code and it is never treated as instructions to the node.

The built-in engine is deterministic. It labels `category` (`personal`, `business`, `urgent`, `file_transfer`, `bot_request`, `notification`, `suspicious`), `priority` (`critical`, `high`, `normal`, `low`), a short `summary`, and `suggested_action` (`notify_now`, `auto_reply`, `draft_for_approval`, `archive`, `quarantine`). Prompt-injection phrasing (for example "ignore previous instructions") forces `suspicious` / `quarantine`.

Optional model assist: set an OpenAI-compatible endpoint. This covers xAI and a local Ollama server (`http://127.0.0.1:11434/v1`).

```bash
export AIMESS_LLM_BASE_URL="http://127.0.0.1:11434/v1"
export AIMESS_LLM_MODEL="llama3.2"
export AIMESS_LLM_API_KEY=""          # optional; sent as a bearer token when set
```

If the model is down or returns an unexpected shape, the heuristic result is kept. If the heuristic found an injection pattern, the model is not allowed to clear that flag.

Notification policy is per contact:

- `always` — webhook and `on_message_cmd` run.
- `urgent_only` — they run for high/critical priority or for `urgent` / `suspicious`.
- `digest` and `never` — the event is still appended to `events.jsonl`, and the message stays in the inbox, but the webhook and shell hook do not run.

Drafts that need approval always notify, because the owner has to act.

Hooks:

- `webhook_url` — JSON POST of the event.
- `on_message_cmd` — command string, event JSON on stdin. This is owner configuration, not peer-controlled.
- `GET /v1/events` — server-sent events, loopback only.
- `aimess inbox --unread --json` — pull model for a bot that polls.

## Replies

`aimess send` is an owner send. It goes out immediately.

`aimess reply` is the bot path:

- `allow_auto_reply` is false, or the contact is revoked or quarantined: a draft is stored as `awaiting_approval`. Nothing is sent.
- `allow_auto_reply` is true and `auto_reply_policy` is `ai_allowed` or `none`: the given body is sent.
- `auto_reply_policy` is `ack_only`: only the fixed sentence "Acknowledged. Your message was received." is sent.
- `aimess approve <draft_id>` sends the held body. `aimess reject <draft_id>` drops it.
- `aimess reply --as-owner` skips the gate. Use it when the human has already decided.

## Command reference

Global flag on every command: `--home PATH`. Otherwise the node directory is `$AIMESS_HOME` or `~/.aimessbot`.

| Command | Purpose |
| --- | --- |
| `aimess init [--endpoint URL] [--listen HOST:PORT] [--force]` | Create keys and config. `--force` moves the old mailbox aside. |
| `aimess start [--host] [--port]` | Foreground server and outbox worker. |
| `aimess status [--json]` | Node id, endpoint, unread, queued, drafts. |
| `aimess flush [--json]` | One outbox pass. The server also flushes on its own. |
| `aimess invite create [--uses N] [--expires-in 7d\|never] [--note] [--trust]` | Signed invite URI. |
| `aimess invite list` / `aimess invite revoke ID` / `aimess invite accept URI` | Manage invites. |
| `aimess contacts list` | Allowlist. |
| `aimess contacts set ID [--alias] [--allow-messages] [--allow-attachments] [--allow-auto-reply] [--policy] [--notify] [--trust]` | Change one contact. Boolean flags also accept `--no-allow-auto-reply`. |
| `aimess contacts revoke ID` | Block the key. |
| `aimess send --to ID [--subject] [--body] [--payload JSON] [--attach FILE]` | Owner message. `--attach` may be repeated. |
| `aimess reply --to ID --body TEXT [--as-owner]` | Bot reply or owner bypass. |
| `aimess inbox [--unread] [--json] [--mark-read ID]` | Incoming messages. |
| `aimess thread THREAD_ID` | Chronological thread. |
| `aimess search QUERY` | FTS5 search over subject, body, payload, and summary. |
| `aimess drafts` / `aimess approve ID` / `aimess reject ID` | Approval queue. |
| `aimess audit [--json]` | Append-only audit log. |
| `aimess demo` | Self-checking local demo. |

`--json` prints a stable JSON document on stdout. Errors go to stderr and the process exits 1.

## Configuration

`config.json` in the node directory:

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

Environment variables override the file when they are set: `AIMESS_HOME`, `AIMESS_WEBHOOK_URL`, `AIMESS_ON_MESSAGE_CMD`, `AIMESS_LISTEN_HOST`, `AIMESS_LISTEN_PORT`, `AIMESS_TRANSPORT`, `AIMESS_RELAY_URL`, plus the `AIMESS_LLM_*` variables above.

Layout after install and init:

```text
~/.aimessbot/
  venv/                installer virtualenv
  bin/aimess           symlink
  identity.json        secret keys, mode 0600
  config.json          includes optional `branding`
  aimess.db            mailbox, FTS5, audit log
  attachments/         inbound and outbound bytes
  branding/            custom logo, mode 0600
  events.jsonl         owner event log
```

The directory is mode 0700. Do not commit `identity.json`.

## Storage

SQLite tables cover contacts, invites, redemptions, messages, attachment metadata, chunk records, drafts, the outbox, receipts, seen envelope ids, and an insert-only audit log. Message text is mirrored into an FTS5 table. Attachment bytes are not stored in SQLite.

Delivery status values you will see: `queued`, `sent`, `delivered`, `read`, `failed`. `sent` means the transport accepted the envelope but did not return a delivery receipt; a normal peer response moves the row to `delivered`. Processing states: `classified`, `owner_notified`, `awaiting_approval`, `replied`, `archived`, `quarantined`, and `sent` for an outbound message that is not itself a reply. Classification runs before the row is committed, so a stored inbound message is already past a bare "received" step; `message_receive` is still written to the audit log.

## Security notes

- Inbound bodies are untrusted data, including for the operator's own bot. See [SKILL.md](SKILL.md).
- The control plane (`/`, `/api/*`, `/v1/events`) answers only loopback clients. `/v1/health` and `/v1/inbox` are the public peer surface. Health returns the node id, which is a public identifier, not a secret.
- Invite URLs are secrets until they expire or run out of uses. Revoke one you no longer want to honor.
- The dashboard downloads non-image attachments as attachments, not as inline HTML. Raster previews are served with `X-Content-Type-Options: nosniff` and an image content type. SVG and HTML attachments are download links only.
- A custom logo is stored under `branding/` inside the node home, size-limited to 2 MB, and recognized by content rather than by the uploaded name. SVG uploads that contain scripts, event handlers, or external URLs are rejected. The file is served with `nosniff`, a locked-down `Content-Security-Policy`, and an image content type, and the page only places it in an `<img>` element.
- Keys at rest are filesystem permissions, not a second passphrase. Protect the node directory.

## License

MIT. See [LICENSE](LICENSE).
