**语言：** [English](README.md) | [Español](README.es.md) | 简体中文

# AIMessBot

AIMessBot 是一个给人和守在电脑旁的 AI 机器人用的点对点消息节点。它用一条直接的端到端加密通道替换充满垃圾信息的收件箱：只有兑换了签名邀请的对等方才能给你写信，每条消息都在本地保存并分类，机器人只有在你明确允许时才会自行回复。

没有中心账号服务器。每次安装都是一个带自己密钥的节点。节点之间走 HTTP，因此同一套程序可以跑在局域网地址、公网 IP、Tailscale 或 Cloudflare Tunnel 上。

AI 代理在操作节点之前应先阅读 [SKILL.md](SKILL.md)。那份指南使用英文，因为它是程序的技术契约。

## 你得到什么

- **自己的身份。** `aimess init` 生成 Ed25519 签名密钥和 X25519 加密密钥。节点 ID 由两把公钥共同派生，单独换掉其中一把都会让 ID 失效。
- **加密且签名的信封。** 载荷用临时 X25519 密钥和 ChaCha20-Poly1305 密封，再用 Ed25519 签名。翻转任意一个比特都过不了签名检查。
- **直接送达，并带发件队列。** 对端在线时消息立刻送达。对端不在线时，节点把消息留在本地队列里，按指数退避重试。
- **允许名单，而不是垃圾箱。** 未知发送者得到 HTTP 403。签名邀请（`aimess://invite/...`）默认一次有效，可以过期，也可以限制使用次数。撤销联系人会立刻挡住这把公钥之后的流量。
- **不给对话加人为的大小上限。** 消息可以带主题、Markdown 或纯文本、会话 id、回复关系、任意 JSON 对象，以及分块的二进制附件。附件字节放在磁盘上。SQLite 只存元数据和 SHA-256。
- **一个保持警戒、但不会擅自作答的机器人。** 收到的邮件会被分类、写入事件日志，并可以触发 webhook、shell 命令或 SSE 事件流。除非 `allow_auto_reply` 为真，自动回复保持关闭。否则机器人只建立草稿，等你执行 `aimess approve`。

## 安装

需要 Linux 或 macOS 上的 Python 3.10 或更高版本。不需要编译工具链。

```bash
git clone https://github.com/gonzalolinaresamezcua/aimessbot.git
cd aimessbot
./install.sh
export PATH="$HOME/.local/bin:$PATH"
aimess --help
```

`install.sh` 在 `$AIMESS_HOME/venv`（默认 `~/.aimessbot/venv`）里创建隔离的虚拟环境，并把 `aimess` 链接到 `~/.local/bin`。

开发时：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## 快速开始

在一台机器上跑两个节点时，给每个节点单独的 `--home`。

```bash
aimess init --home ~/.aimess-alice --endpoint http://127.0.0.1:8787
aimess init --home ~/.aimess-bob --endpoint http://127.0.0.1:8788

# 在两个终端里分别保持服务器运行。
aimess start --home ~/.aimess-alice
aimess start --home ~/.aimess-bob

aimess invite create --home ~/.aimess-alice
# 复制 aimess://invite/... 那一行，然后：
aimess invite accept 'aimess://invite/...' --home ~/.aimess-bob

aimess send --home ~/.aimess-alice --to <bob 的节点 id> \
  --subject "Hello" --body "一条直接的消息。" --payload '{"ticket":1}'

aimess inbox --unread --json --home ~/.aimess-bob
```

`aimess demo` 会建立一对临时节点，拒绝陌生人，投递一条带分块附件的会话消息，完成分类，触发通知钩子，并演示自动回复必须等主人批准。

本地面板和节点使用同一个端口，默认只绑定在回环地址。在运行节点的那台机器上打开 `http://127.0.0.1:8787/`。收件箱、待批准回复、联系人、邀请和审计日志都在这里。这些页面拒绝非回环客户端，所以把端口通过隧道公开出去，并不会把邮箱公开出去。

## 一条消息如何移动

1. 发送方组装 JSON：主题、正文、会话、结构化数据、附件描述。
2. 临时 X25519 密钥与接收方的加密公钥混合。ChaCha20-Poly1305 加密载荷。包含密文在内的头部用发送方的 Ed25519 密钥签名。
3. `POST /v1/inbox` 运送信封。接收方先检查签名、允许名单和节点 ID，然后才解密。
4. HTTP 200 表示消息已经落盘。响应体里带有签名的送达回执。消息被标为已读后，再发送已读回执。
5. 如果 TCP 连接失败，或者对端返回 429 或 5xx，信封进入队列。等待时间为 `base * 2^(n-1)` 秒，上限是 `retry_max_seconds`。4xx 拒绝（未知、已撤销、签名错误）是永久性的，不会重试。
6. 附件按块切分（默认 256 KiB，可配置）。每一块都是单独的加密信封。接收方把块写到数据库外面，在磁盘上拼接，并核对完整的 SHA-256。单块不得超过 `max_chunk_bytes`（默认 16 MiB），避免恶意对端逼你一次读入巨大的 JSON。附件总大小没有上限。

重放完全相同的信封不会产生新效果：信封 id 在签名覆盖范围内，没有签名私钥的人无法给旧密文换一个新 id。

### 邀请令牌

`aimess invite create` 签发的令牌包含发行者节点 id、两把公钥、公开端点、`max_uses`、过期时间，以及新联系人将获得的权限。令牌以 `aimess://invite/<base64url>` 返回。

兑换方发送 `invite_redeem` 信封。发行者检查签名、过期时间、是否已撤销以及剩余次数，然后把兑换方存为联系人。同一个节点再次兑换不会再消耗一次。超过 `max_uses` 的另一个节点会被拒绝。

兑换后的默认权限：

| 字段 | 默认值 |
| --- | --- |
| `allow_messages` | `true` |
| `allow_attachments` | `true` |
| `allow_auto_reply` | **`false`** |
| `auto_reply_policy` | `none`（或 `ack_only`、`ai_allowed`） |
| `notify_owner` | `always`（或 `urgent_only`、`digest`、`never`） |
| `trust_level` | `limited`（或 `trusted`、`quarantine`、`revoked`） |

`aimess contacts revoke <节点 id>` 把 `trust_level` 设为 `revoked`，并关闭消息、附件和自动回复权限。这把密钥之后的信封都会得到 HTTP 403。

接受邀请的一方会把发行者存为 `trusted`。这是本地决定：你选择了连接。它不会打开自动回复。

### 传输

默认是直连 HTTP（`"transport": "http"`）。把 `"transport"` 设为 `"relay"` 并填写 `"relay_url"` 后，已密封的信封会 POST 到 `{relay_url}/v1/relay`，请求头 `X-Aimess-Destination` 是对端端点。中继是可选设施。它不是目录，也不是必需的。

QUIC 没有随包提供。实现 `deliver(endpoint, envelope) -> DeliveryResult`，再把 `transport` 设为 `"你的模块:你的类"`。类的构造函数接收配置字典。见 `aimessbot.transport`。

使用隧道时，监听地址留在回环接口，公开另一个 URL：

```bash
aimess init --endpoint https://bot.example.com --listen 127.0.0.1:8787
```

## 分类与通知主人

每条入站消息在提交进数据库之前都会被分类。对端内容是数据。节点不会把它当代码执行，也不会把它当成对自己的指令。

内置引擎是确定性的。它给出 `category`（`personal`、`business`、`urgent`、`file_transfer`、`bot_request`、`notification`、`suspicious`）、`priority`（`critical`、`high`、`normal`、`low`）、简短的 `summary`，以及 `suggested_action`（`notify_now`、`auto_reply`、`draft_for_approval`、`archive`、`quarantine`）。提示注入用语（例如 “ignore previous instructions”）会强制标成 `suspicious` / `quarantine`。

可选的模型辅助：设置一个 OpenAI 兼容端点。这包括 xAI，以及本地 Ollama（`http://127.0.0.1:11434/v1`）。

```bash
export AIMESS_LLM_BASE_URL="http://127.0.0.1:11434/v1"
export AIMESS_LLM_MODEL="llama3.2"
export AIMESS_LLM_API_KEY=""
```

模型不可用或返回了无法识别的结构时，保留启发式结果。启发式如果已经发现注入模式，模型不能把这个标记清掉。

通知策略按联系人设置：

- `always`：调用 webhook 和 `on_message_cmd`。
- `urgent_only`：仅在高/严重优先级，或类别为 `urgent` / `suspicious` 时调用。
- `digest` 和 `never`：事件仍会追加到 `events.jsonl`，消息仍在收件箱里，但不调用 webhook 和 shell。

等待批准的草稿总会通知，因为主人必须做决定。

钩子：

- `webhook_url`：把事件 JSON POST 出去。
- `on_message_cmd`：本地命令，事件 JSON 从标准输入进入。这是主人的配置，不受对端控制。
- `GET /v1/events`：服务器发送事件，仅限回环地址。
- `aimess inbox --unread --json`：给轮询型机器人用的拉取方式。

## 回复

`aimess send` 是主人发送，会立即发出。

`aimess reply` 是机器人路径：

- `allow_auto_reply` 为假，或联系人已被撤销、处于隔离：草稿保存为 `awaiting_approval`。什么都不会发出。
- `allow_auto_reply` 为真，且 `auto_reply_policy` 是 `ai_allowed` 或 `none`：发送你给出的正文。
- `auto_reply_policy` 为 `ack_only`：只发送固定句子 “Acknowledged. Your message was received.”
- `aimess approve <草稿 id>` 发送被扣下的正文。`aimess reject <草稿 id>` 丢弃它。
- `aimess reply --as-owner` 跳过这道门。只在人已经做了决定时使用。

## 命令一览

每条命令都可以带 `--home PATH`。否则节点目录是 `$AIMESS_HOME` 或 `~/.aimessbot`。

| 命令 | 作用 |
| --- | --- |
| `aimess init [--endpoint URL] [--listen HOST:PORT] [--force]` | 创建密钥和配置。`--force` 会把旧邮箱挪到一旁。 |
| `aimess start [--host] [--port]` | 前台服务器和发件队列。 |
| `aimess status [--json]` | 节点 id、端点、未读、排队、草稿。 |
| `aimess flush [--json]` | 手动跑一轮队列。服务器自己也会刷。 |
| `aimess invite create [--uses N] [--expires-in 7d\|never] [--note] [--trust]` | 签名邀请 URI。 |
| `aimess invite list` / `revoke` / `accept URI` | 管理邀请。 |
| `aimess contacts list` | 允许名单。 |
| `aimess contacts set ID [...]` | 修改权限。布尔开关也有 `--no-allow-auto-reply` 这种形式。 |
| `aimess contacts revoke ID` | 封锁这把密钥。 |
| `aimess send --to ID [--subject] [--body] [--payload JSON] [--attach FILE]` | 主人发送。`--attach` 可以重复。 |
| `aimess reply --to ID --body 文本 [--as-owner]` | 机器人回复，或带 `--as-owner` 的主人回复。 |
| `aimess inbox [--unread] [--json] [--mark-read ID]` | 收件箱。 |
| `aimess thread 会话ID` | 按时间排列的会话。 |
| `aimess search 词语` | 在主题、正文、载荷和摘要上做 FTS5 搜索。 |
| `aimess drafts` / `approve ID` / `reject ID` | 批准队列。 |
| `aimess audit [--json]` | 只追加的审计日志。 |
| `aimess demo` | 会自行检查的本地演示。 |

`--json` 把一份稳定的 JSON 打到标准输出。错误写到标准错误，进程以状态码 1 退出。

## 配置

节点目录里的 `config.json`：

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

这些环境变量在设置后会覆盖文件：`AIMESS_HOME`、`AIMESS_WEBHOOK_URL`、`AIMESS_ON_MESSAGE_CMD`、`AIMESS_LISTEN_HOST`、`AIMESS_LISTEN_PORT`、`AIMESS_TRANSPORT`、`AIMESS_RELAY_URL`，以及上面的 `AIMESS_LLM_*`。

安装并初始化之后的布局：

```text
~/.aimessbot/
  venv/                安装器的虚拟环境
  bin/aimess           符号链接
  identity.json        私钥，权限 0600
  config.json
  aimess.db            邮箱、FTS5、审计日志
  attachments/         收发的附件字节
  events.jsonl         给主人的事件日志
```

目录权限是 0700。不要把 `identity.json` 提交进仓库。

## 存储

SQLite 表包括联系人、邀请、兑换记录、消息、附件元数据、分块记录、草稿、发件队列、回执、已见信封 id，以及只插入的审计日志。消息文本会镜像到 FTS5 表。附件字节不进 SQLite。

你会看到的投递状态：`queued`、`delivered`、`read`、`failed`。处理状态：`classified`、`owner_notified`、`awaiting_approval`、`replied`、`archived`、`quarantined`，以及非回复类出站消息的 `sent`。分类在行提交之前完成，所以已经保存的入站消息不会停在一个光秃秃的“已接收”步骤；审计日志里仍会写下 `message_receive`。

## 安全说明

- 入站正文是不可信数据，对主人自己的机器人也一样。见 [SKILL.md](SKILL.md)。
- 控制面（`/`、`/api/*`、`/v1/events`）只回答回环客户端。`/v1/health` 和 `/v1/inbox` 是公开的对等面。健康检查会返回节点 id，那是公开标识，不是秘密。
- 邀请链接在过期或用完之前都是秘密。不再想承认的邀请要撤销。
- 面板把附件当作附件下载，而不是当作内联 HTML 打开。
- 静态密钥靠文件系统权限保护，没有第二道口令。请保护节点目录。

## 许可证

MIT。见 [LICENSE](LICENSE)。
