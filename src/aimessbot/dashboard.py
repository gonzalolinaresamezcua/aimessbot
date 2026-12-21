"""Local dashboard markup.

Message bodies, contact labels, and filenames are inserted with textContent.
Attachment previews use <img> for raster types only. Nothing from a peer is
parsed as HTML.
"""

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AIMessBot</title>
<link id="favicon" rel="icon" href="/api/settings/logo">
<style>
  :root {
    color-scheme: dark;
    --bg: #0c1210;
    --ink: #e7f3ee;
    --muted: color-mix(in srgb, var(--ink) 68%, transparent);
    --line: color-mix(in srgb, var(--ink) 16%, transparent);
    --panel: #16211c;
    --accent: #1fbf8f;
    --accent-ink: #06241c;
    --header: color-mix(in srgb, var(--bg) 72%, black);
    --chip: color-mix(in srgb, var(--ink) 10%, var(--panel));
    --bubble-out: #0f6e56;
    --bubble-in: #24352e;
    --bubble-out-ink: #ffffff;
    --bubble-in-ink: #e7f3ee;
    --warn: #e0a15a;
    --danger: #f0a8a4;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    font: 15px/1.45 "Segoe UI", "Helvetica Neue", sans-serif;
    color: var(--ink);
    background: var(--bg);
  }
  header {
    display: flex;
    justify-content: space-between;
    gap: 12px 16px;
    align-items: center;
    flex-wrap: wrap;
    padding: 14px 20px;
    background: var(--header);
    color: var(--ink);
    border-bottom: 1px solid var(--line);
  }
  .brand { display: flex; gap: 12px; align-items: center; min-width: 0; }
  .brand img {
    width: 40px; height: 40px; border-radius: 12px; background: #07110e;
    object-fit: cover; flex: none;
  }
  header h1 { font-size: 18px; margin: 0; letter-spacing: 0.01em; }
  header p { margin: 2px 0 0; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
  .header-meta { display: flex; gap: 12px; align-items: center; color: var(--muted); font-size: 12px; margin-left: auto; }
  #live-state {
    border: 1px solid var(--line); border-radius: 999px; padding: 2px 8px; color: var(--ink);
  }
  #live-state.live { color: var(--accent); }
  .layout { display: grid; grid-template-columns: 196px 1fr; flex: 1; min-height: 0; }
  nav { padding: 12px; border-right: 1px solid var(--line); background: color-mix(in srgb, var(--panel) 70%, var(--bg)); }
  nav button {
    display: block; width: 100%; text-align: left; margin-bottom: 4px;
    border: 0; background: transparent; padding: 8px 10px; border-radius: 8px;
    cursor: pointer; color: var(--ink); font: inherit; font-weight: 600;
  }
  nav button.active, nav button:hover { background: var(--chip); }
  nav button[data-view="chat"] { margin-bottom: 10px; }
  main { padding: 18px 22px 32px; min-width: 0; }
  body[data-view="chat"] main, body[data-view="settings"] main { padding: 0; }
  .row { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
  input[type="search"], input[type="text"], input[type="color"], textarea, select {
    padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px;
    background: var(--bg); color: var(--ink); font: inherit;
  }
  input[type="search"], input[type="text"] { flex: 1; min-width: 0; }
  input[type="color"] { width: 48px; height: 36px; padding: 4px; background: var(--panel); }
  button.primary {
    background: var(--accent); color: var(--accent-ink); border: 0; border-radius: 8px;
    padding: 8px 12px; cursor: pointer; font: inherit; font-weight: 700;
  }
  button.ghost, label.ghost {
    background: var(--panel); color: var(--ink); border: 1px solid var(--line);
    border-radius: 8px; padding: 6px 10px; cursor: pointer; font: inherit;
  }
  button:disabled, textarea:disabled { opacity: 0.55; cursor: not-allowed; }
  article.card, .settings-card {
    background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
    padding: 12px 14px; margin-bottom: 10px;
  }
  h2 { margin: 0 0 8px; font-size: 16px; }
  .meta { color: var(--muted); font-size: 12px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .pill, .trust {
    background: var(--chip); border-radius: 999px; padding: 1px 8px; font-size: 12px;
  }
  .pill.critical, .pill.high, .pill.suspicious, .pill.revoked, .trust.revoked, .trust.blocked {
    background: color-mix(in srgb, #e15b55 28%, var(--panel));
  }
  .pill.urgent, .trust.quarantine { background: color-mix(in srgb, var(--warn) 30%, var(--panel)); }
  .trust.trusted { background: color-mix(in srgb, var(--accent) 28%, var(--panel)); }
  pre {
    white-space: pre-wrap; word-break: break-word; font: 13px/1.45 ui-monospace, monospace;
    background: color-mix(in srgb, var(--bg) 80%, var(--panel)); padding: 8px; border-radius: 8px;
    color: var(--ink);
  }
  .empty { color: var(--muted); padding: 24px 16px; margin: 0; }
  .hidden { display: none !important; }
  .chat {
    display: grid; grid-template-columns: 300px minmax(0, 1fr);
    height: 100%; min-height: 420px;
  }
  #conv-list { overflow: auto; border-right: 1px solid var(--line); background: var(--panel); }
  .conv {
    display: grid; width: 100%; text-align: left; cursor: pointer;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 2px 8px; padding: 12px 14px; border: 0; border-bottom: 1px solid var(--line);
    background: transparent; color: var(--ink); font: inherit;
  }
  .conv.active, .conv:hover { background: color-mix(in srgb, var(--accent) 14%, var(--panel)); }
  .conv strong { font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .conv .preview { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .conv-side { display: flex; gap: 6px; align-items: center; justify-content: flex-end; }
  .conv time { color: var(--muted); font-size: 11px; }
  .badge {
    min-width: 18px; height: 18px; padding: 0 5px; border-radius: 999px;
    background: var(--accent); color: var(--accent-ink); font-size: 11px; font-weight: 700;
    display: inline-flex; align-items: center; justify-content: center;
  }
  .thread { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .thread-head { padding: 12px 16px; border-bottom: 1px solid var(--line); background: var(--panel); }
  .stream {
    flex: 1; overflow: auto; padding: 16px;
    display: flex; flex-direction: column; gap: 8px;
    background:
      radial-gradient(circle at 20% 0%, color-mix(in srgb, var(--accent) 8%, transparent), transparent 42%),
      var(--bg);
  }
  .bubble {
    max-width: min(78%, 560px); padding: 8px 10px 6px; border-radius: 14px;
    box-shadow: 0 1px 0 color-mix(in srgb, black 18%, transparent);
  }
  .bubble.out { align-self: flex-end; background: var(--bubble-out); color: var(--bubble-out-ink); border-bottom-right-radius: 4px; }
  .bubble.in { align-self: flex-start; background: var(--bubble-in); color: var(--bubble-in-ink); border-bottom-left-radius: 4px; }
  .bubble.draft { outline: 1px dashed color-mix(in srgb, var(--ink) 45%, transparent); }
  .bubble .subject { margin: 0 0 4px; font-weight: 700; }
  .bubble .body { margin: 0; white-space: pre-wrap; word-break: break-word; }
  .bubble .badges, .bubble-foot { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .bubble .badges { margin-top: 6px; }
  .bubble-foot { margin-top: 4px; justify-content: flex-end; font-size: 11px; opacity: 0.8; }
  .delivery { text-transform: lowercase; }
  .attachment { margin-top: 6px; display: flex; flex-direction: column; align-items: flex-start; gap: 4px; max-width: 100%; }
  .attachment a { color: inherit; overflow-wrap: anywhere; }
  img.preview {
    width: auto; height: auto; max-width: min(220px, 100%); max-height: 180px;
    border-radius: 8px; display: block; object-fit: contain; background: transparent;
  }
  .warning { margin: 6px 0 0; font-size: 12px; }
  .composer { border-top: 1px solid var(--line); padding: 10px 12px 12px; background: var(--panel); }
  .compose-row { display: flex; gap: 8px; align-items: flex-end; }
  textarea#compose-body {
    flex: 1; resize: none; min-height: 46px; max-height: 140px; border-radius: 12px;
  }
  .compose-actions { display: flex; flex-direction: column; gap: 6px; }
  .file-btn { position: relative; display: inline-block; text-align: center; }
  .file-btn input { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  .hint { margin: 4px 0; color: var(--muted); font-size: 12px; }
  .settings { padding: 18px 22px 40px; max-width: 860px; }
  .swatches { display: flex; gap: 8px; flex-wrap: wrap; }
  .swatch {
    border: 1px solid var(--line); background: var(--bg); color: var(--ink);
    border-radius: 10px; padding: 8px 10px; cursor: pointer; font: inherit;
  }
  .swatch.active { outline: 2px solid var(--accent); }
  .swatch i { display: inline-block; width: 10px; height: 10px; border-radius: 99px; margin-right: 3px; }
  .color-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
  .color-grid label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
  .theme-preview { display: flex; flex-direction: column; gap: 8px; padding: 12px; border-radius: 12px; background: var(--bg); }
  .logo-row { display: flex; gap: 12px; align-items: center; }
  .logo-row img { width: 64px; height: 64px; border-radius: 16px; background: #07110e; object-fit: cover; }
  @media (max-width: 800px) {
    header { align-items: flex-start; }
    .header-meta { width: 100%; margin-left: 0; justify-content: flex-start; }
    .layout { grid-template-columns: 1fr; }
    nav { display: flex; gap: 6px; overflow-x: auto; border-right: 0; border-bottom: 1px solid var(--line); }
    nav button { width: auto; white-space: nowrap; }
    .chat { grid-template-columns: 1fr; height: auto; min-height: 0; }
    #conv-list { max-height: 220px; border-right: 0; border-bottom: 1px solid var(--line); }
    .thread { min-height: 70vh; }
  }
</style>
</head>
<body data-view="chat">
<header>
  <div class="brand">
    <img id="brand-logo" src="/api/settings/logo" alt="" width="40" height="40">
    <div>
      <h1 id="brand-name">AIMessBot</h1>
      <p id="identity">local node</p>
    </div>
  </div>
  <div class="header-meta">
    <span id="live-state">Connecting</span>
    <span id="counts"></span>
  </div>
</header>
<div class="layout">
  <nav>
    <button type="button" data-view="chat" class="active">Chat</button>
    <button type="button" data-view="inbox">Inbox</button>
    <button type="button" data-view="drafts">Drafts</button>
    <button type="button" data-view="contacts">Contacts</button>
    <button type="button" data-view="invites">Invites</button>
    <button type="button" data-view="audit">Audit</button>
    <button type="button" data-view="settings">Settings</button>
  </nav>
  <main>
    <div id="toolbar" class="row hidden">
      <input id="query" type="search" placeholder="Search mailbox">
      <button class="primary" id="search" type="button">Search</button>
    </div>
    <div id="content" class="hidden"></div>
    <section id="chat" class="chat">
      <aside id="conv-list"></aside>
      <div class="thread">
        <header id="thread-head" class="thread-head"></header>
        <div id="stream" class="stream"></div>
        <form id="composer" class="composer">
          <label class="owner-toggle">
            <input id="as-owner" type="checkbox" checked>
            Send as owner
          </label>
          <p id="compose-hint" class="hint">This message is sent immediately as the owner. Outgoing status shows queued, sent, delivered, or read.</p>
          <div class="compose-row">
            <textarea id="compose-body" rows="2" placeholder="Write a message"></textarea>
            <div class="compose-actions">
              <label class="ghost file-btn">Attach
                <input id="compose-file" type="file">
              </label>
              <button class="primary" id="compose-send" type="submit">Send</button>
            </div>
          </div>
          <p id="compose-file-name" class="hint"></p>
          <p id="compose-status" class="hint"></p>
        </form>
      </div>
    </section>
    <section id="settings" class="settings hidden"></section>
  </main>
</div>
<script>
const content = document.getElementById("content");
const toolbar = document.getElementById("toolbar");
const chatEl = document.getElementById("chat");
const settingsEl = document.getElementById("settings");
const streamEl = document.getElementById("stream");
let view = "chat";
let activePeer = null;
let conversations = [];
let chatBusy = false;
let chatAgain = false;
let settingsNote = "";
let source = null;
let sseAttempt = 0;
let sseTimer = 0;
let pollTimer = 0;
const LIVE_EVENTS = new Set([
  "message.received", "message.sent", "message.status",
  "draft.awaiting_approval", "attachment.ready"
]);
const SAFE_PREVIEW = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);
const COLOR_FIELDS = [
  ["accent_color", "Accent"],
  ["bg_color", "Background"],
  ["surface_color", "Surface"],
  ["text_color", "Text"],
  ["bubble_out_color", "Outgoing bubble"],
  ["bubble_in_color", "Incoming bubble"]
];

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function pill(text) {
  return el("span", text, "pill " + String(text || "").toLowerCase());
}

async function getJSON(url, options) {
  const response = await fetch(url, options);
  let body = {};
  try { body = await response.json(); } catch (err) { body = {}; }
  if (!response.ok) throw new Error(body.error || response.statusText);
  return body;
}

function luminance(hex) {
  const raw = String(hex || "").replace("#", "");
  if (!/^[0-9a-fA-F]{6}$/.test(raw)) return 0;
  const value = parseInt(raw, 16);
  const r = (value >> 16) & 255;
  const g = (value >> 8) & 255;
  const b = value & 255;
  return (r * 299 + g * 587 + b * 114) / 1000;
}

function inkFor(hex) {
  return luminance(hex) > 150 ? "#1c1915" : "#ffffff";
}

function applyBranding(branding) {
  const root = document.documentElement;
  const map = {
    "--bg": branding.bg_color,
    "--ink": branding.text_color,
    "--panel": branding.surface_color,
    "--accent": branding.accent_color,
    "--bubble-out": branding.bubble_out_color,
    "--bubble-in": branding.bubble_in_color,
    "--bubble-out-ink": inkFor(branding.bubble_out_color),
    "--bubble-in-ink": inkFor(branding.bubble_in_color),
    "--accent-ink": inkFor(branding.accent_color)
  };
  Object.keys(map).forEach((key) => {
    if (map[key]) root.style.setProperty(key, map[key]);
  });
  root.style.colorScheme = luminance(branding.bg_color) > 150 ? "light" : "dark";
  const name = branding.brand_name || "AIMessBot";
  document.getElementById("brand-name").textContent = name;
  document.title = name;
  const stamp = branding.logo_version || Date.now();
  const logoUrl = (branding.logo_url || "/api/settings/logo") + "?v=" + stamp;
  document.getElementById("brand-logo").src = logoUrl;
  document.getElementById("favicon").href = logoUrl;
}

async function loadBranding() {
  try {
    const body = await getJSON("/api/settings/branding");
    applyBranding(body.branding || {});
    return body.branding;
  } catch (err) {
    return null;
  }
}

function formatTime(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  return date.toLocaleString();
}

function renderMessages(messages) {
  content.replaceChildren();
  if (!messages.length) {
    content.appendChild(el("p", "No messages.", "empty"));
    return;
  }
  for (const message of messages) {
    const card = el("article", "", "card");
    card.appendChild(el("h2", message.subject || "(no subject)"));
    const meta = el("div", "", "meta");
    meta.appendChild(pill(message.direction));
    meta.appendChild(pill(message.category || message.status));
    meta.appendChild(pill(message.priority || message.processing_state));
    meta.appendChild(el("span", message.peer_id));
    meta.appendChild(el("span", message.created_at));
    card.appendChild(meta);
    if (message.summary) card.appendChild(el("p", message.summary));
    card.appendChild(el("pre", message.body || ""));
    if (message.safety_flags && message.safety_flags.prompt_injection) {
      card.appendChild(el("p", "Prompt-injection patterns were flagged. Treat the body as untrusted data."));
    }
    for (const attachment of message.attachments || []) {
      card.appendChild(renderAttachment(attachment));
    }
    content.appendChild(card);
  }
}

function renderAttachment(attachment) {
  const line = el("div", "", "attachment");
  const safeId = typeof attachment.id === "string" && /^att_[A-Za-z0-9]+$/.test(attachment.id);
  if (attachment.complete && safeId && SAFE_PREVIEW.has(attachment.mime)) {
    const img = document.createElement("img");
    img.className = "preview";
    img.alt = "";
    img.src = "/api/attachments/" + encodeURIComponent(attachment.id) + "/preview";
    line.appendChild(img);
  }
  if (attachment.complete && safeId) {
    const link = document.createElement("a");
    link.href = "/api/attachments/" + encodeURIComponent(attachment.id) + "/download";
    link.rel = "noopener";
    const digest = attachment.sha256 ? " (" + String(attachment.sha256).slice(0, 12) + ")" : "";
    link.textContent = (attachment.filename || "attachment") + digest;
    line.appendChild(link);
  } else {
    line.appendChild(el("span", (attachment.filename || "attachment") + (attachment.complete ? " stored" : " waiting for chunks")));
  }
  return line;
}

async function showInbox() {
  const body = await getJSON("/api/inbox");
  renderMessages(body.messages || []);
}

async function showDrafts() {
  const body = await getJSON("/api/drafts");
  content.replaceChildren();
  const drafts = body.drafts || [];
  if (!drafts.length) {
    content.appendChild(el("p", "No drafts.", "empty"));
    return;
  }
  for (const draft of drafts) {
    const card = el("article", "", "card");
    card.appendChild(el("h2", draft.subject || "(no subject)"));
    const meta = el("div", "", "meta");
    meta.appendChild(pill(draft.state));
    meta.appendChild(el("span", draft.peer_id));
    meta.appendChild(el("span", draft.reason || ""));
    card.appendChild(meta);
    card.appendChild(el("pre", draft.body || ""));
    if (draft.state === "awaiting_approval") {
      const row = el("div", "", "row");
      const approve = el("button", "Approve and send", "primary");
      approve.addEventListener("click", async () => {
        await getJSON("/api/drafts/" + encodeURIComponent(draft.id) + "/approve", {method: "POST"});
        await showDrafts();
        await refreshStatus();
      });
      const reject = el("button", "Reject", "ghost");
      reject.addEventListener("click", async () => {
        await getJSON("/api/drafts/" + encodeURIComponent(draft.id) + "/reject", {method: "POST"});
        await showDrafts();
      });
      row.appendChild(approve);
      row.appendChild(reject);
      card.appendChild(row);
    }
    content.appendChild(card);
  }
}

function renderTable(rows) {
  content.replaceChildren();
  if (!rows.length) {
    content.appendChild(el("p", "Nothing here.", "empty"));
    return;
  }
  for (const row of rows) {
    const card = el("article", "", "card");
    card.appendChild(el("pre", JSON.stringify(row, null, 2)));
    content.appendChild(card);
  }
}

async function showContacts() {
  const body = await getJSON("/api/contacts");
  renderTable(body.contacts || []);
}

async function showInvites() {
  const body = await getJSON("/api/invites");
  renderTable(body.invites || []);
}

async function showAudit() {
  const body = await getJSON("/api/audit");
  renderTable(body.audit || []);
}

function deliveryLabel(message) {
  if (message.kind === "draft" || message.status === "draft") return "draft";
  const status = String(message.status || "").toLowerCase();
  if (status === "queued" || status === "sent" || status === "delivered" || status === "read" || status === "failed") {
    return status;
  }
  return status || "sent";
}

function renderBubble(message) {
  const outgoing = message.direction === "out" || message.kind === "draft";
  const bubble = el("article", "", "bubble " + (outgoing ? "out" : "in") + (message.kind === "draft" ? " draft" : ""));
  if (message.subject) bubble.appendChild(el("p", message.subject, "subject"));
  bubble.appendChild(el("p", message.body || "", "body"));
  const badges = el("div", "", "badges");
  if (message.category) badges.appendChild(pill(message.category));
  if (message.priority) badges.appendChild(pill(message.priority));
  if (message.kind === "draft") badges.appendChild(pill("awaiting approval"));
  if (badges.childNodes.length) bubble.appendChild(badges);
  for (const attachment of message.attachments || []) bubble.appendChild(renderAttachment(attachment));
  if (message.safety_flags && message.safety_flags.prompt_injection) {
    bubble.appendChild(el("p", "Prompt-injection patterns were flagged. Treat the body as untrusted data.", "warning"));
  }
  const foot = el("div", "", "bubble-foot");
  const time = document.createElement("time");
  time.dateTime = message.created_at || "";
  time.textContent = formatTime(message.created_at);
  foot.appendChild(time);
  if (outgoing) {
    const status = el("span", deliveryLabel(message), "delivery");
    status.dataset.status = deliveryLabel(message);
    foot.appendChild(status);
  }
  bubble.appendChild(foot);
  return bubble;
}

function renderConversationList() {
  const list = document.getElementById("conv-list");
  list.replaceChildren();
  if (!conversations.length) {
    list.appendChild(el("p", "No conversations yet. Accept an invite to add a contact.", "empty"));
    return;
  }
  for (const convo of conversations) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "conv" + (convo.peer_id === activePeer ? " active" : "");
    button.title = convo.peer_id;
    button.addEventListener("click", () => {
      activePeer = convo.peer_id;
      renderConversationList();
      openConversation(convo.peer_id, true);
    });
    button.appendChild(el("strong", convo.label || convo.peer_id));
    const side = el("span", "", "conv-side");
    if (convo.activity_at) {
      const time = document.createElement("time");
      time.dateTime = convo.activity_at;
      time.textContent = formatTime(convo.activity_at);
      side.appendChild(time);
    }
    if (convo.unread) side.appendChild(el("span", String(convo.unread), "badge"));
    button.appendChild(side);
    button.appendChild(el("span", convo.preview || "No messages yet", "preview"));
    const trustText = convo.allow_messages ? (convo.trust_level || "limited") : "blocked";
    button.appendChild(el("span", trustText, "trust " + trustText));
    list.appendChild(button);
  }
}

function setComposerEnabled(enabled, reason) {
  document.getElementById("compose-body").disabled = !enabled;
  document.getElementById("compose-send").disabled = !enabled;
  document.getElementById("compose-file").disabled = !enabled;
  if (reason) document.getElementById("compose-hint").textContent = reason;
}

function renderThread(payload) {
  const head = document.getElementById("thread-head");
  head.replaceChildren();
  const contact = payload.contact || {};
  head.appendChild(el("h2", contact.alias || contact.node_id || "Conversation"));
  const meta = el("div", "", "meta");
  meta.appendChild(el("span", contact.trust_level || "", "trust " + (contact.trust_level || "")));
  if (contact.allow_messages === false) meta.appendChild(pill("blocked"));
  if (contact.allow_auto_reply) meta.appendChild(pill("auto-reply"));
  meta.appendChild(el("span", contact.node_id || payload.peer_id || ""));
  head.appendChild(meta);
  const nearBottom = streamEl.scrollHeight - streamEl.scrollTop - streamEl.clientHeight < 96;
  streamEl.replaceChildren();
  const messages = payload.messages || [];
  if (!messages.length) streamEl.appendChild(el("p", "No messages yet. Say hello.", "empty"));
  for (const message of messages) streamEl.appendChild(renderBubble(message));
  if (nearBottom || streamEl.dataset.opened !== payload.peer_id) streamEl.scrollTop = streamEl.scrollHeight;
  streamEl.dataset.opened = payload.peer_id || "";
  if (contact.allow_messages === false) {
    setComposerEnabled(false, "This contact cannot receive messages.");
  } else {
    setComposerEnabled(true, ownerHint());
  }
}

function renderEmptyThread() {
  const head = document.getElementById("thread-head");
  head.replaceChildren();
  head.appendChild(el("h2", "Chat"));
  streamEl.replaceChildren();
  streamEl.appendChild(el("p", "Pick a conversation, or accept an invite to start one.", "empty"));
  setComposerEnabled(false, "Choose a contact before sending.");
}

async function openConversation(peerId, mark) {
  const body = await getJSON("/api/chat/conversations/" + encodeURIComponent(peerId));
  renderThread(body);
  if (mark && body.unread) {
    await getJSON("/api/chat/conversations/" + encodeURIComponent(peerId) + "/read", {method: "POST"});
    await loadConversations();
  }
}

async function loadConversations() {
  const body = await getJSON("/api/chat/conversations");
  conversations = body.conversations || [];
  renderConversationList();
}

async function showChat() {
  await loadConversations();
  if (activePeer && !conversations.some((item) => item.peer_id === activePeer)) activePeer = null;
  if (!activePeer && conversations.length) activePeer = conversations[0].peer_id;
  renderConversationList();
  if (activePeer) await openConversation(activePeer, true);
  else renderEmptyThread();
}

async function refreshChat() {
  if (chatBusy) {
    chatAgain = true;
    return;
  }
  chatBusy = true;
  try {
    do {
      chatAgain = false;
      await showChat();
    } while (chatAgain);
  } finally {
    chatBusy = false;
  }
}

function ownerHint() {
  const asOwner = document.getElementById("as-owner").checked;
  if (asOwner) {
    return "This message is sent immediately as the owner. Outgoing status shows queued, sent, delivered, or read.";
  }
  return "Bot replies may be held as a draft until you approve them. Attachments require an owner send.";
}

async function showSettings() {
  const body = await getJSON("/api/settings/branding");
  renderSettings(body.branding || {});
}

function renderSettings(branding) {
  settingsEl.replaceChildren();
  const nameCard = el("div", "", "settings-card");
  nameCard.appendChild(el("h2", "Brand"));
  const nameRow = el("div", "", "row");
  const nameInput = document.createElement("input");
  nameInput.type = "text";
  nameInput.id = "brand-name-input";
  nameInput.maxLength = 64;
  nameInput.value = branding.brand_name || "AIMessBot";
  nameInput.addEventListener("input", () => {
    document.getElementById("brand-name").textContent = nameInput.value || "AIMessBot";
    document.title = nameInput.value || "AIMessBot";
  });
  nameRow.appendChild(nameInput);
  nameCard.appendChild(nameRow);
  nameCard.appendChild(el("p", "Shown in the header and the browser title.", "hint"));
  settingsEl.appendChild(nameCard);

  const logoCard = el("div", "", "settings-card");
  logoCard.appendChild(el("h2", "Logo"));
  const logoRow = el("div", "", "logo-row");
  const preview = document.createElement("img");
  preview.alt = "";
  preview.src = "/api/settings/logo?v=" + Date.now();
  logoRow.appendChild(preview);
  const logoActions = el("div", "", "row");
  const fileLabel = el("label", "Upload image", "ghost file-btn");
  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.accept = "image/png,image/jpeg,image/webp,image/svg+xml,.svg";
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;
    const form = new FormData();
    form.set("file", file);
    try {
      const saved = await getJSON("/api/settings/logo", {method: "POST", body: form});
      applyBranding(saved.branding || {});
      preview.src = "/api/settings/logo?v=" + Date.now();
      settingsError.textContent = "";
    } catch (err) {
      settingsError.textContent = err.message || "Upload failed";
    }
    fileInput.value = "";
  });
  fileLabel.appendChild(fileInput);
  const remove = el("button", "Use default logo", "ghost");
  remove.type = "button";
  remove.addEventListener("click", async () => {
    const saved = await getJSON("/api/settings/logo", {method: "DELETE"});
    applyBranding(saved.branding || {});
    preview.src = "/api/settings/logo?v=" + Date.now();
  });
  logoActions.appendChild(fileLabel);
  logoActions.appendChild(remove);
  logoRow.appendChild(logoActions);
  logoCard.appendChild(logoRow);
  logoCard.appendChild(el("p", "PNG, JPEG, WebP, or SVG. Maximum 2 MB. SVG scripts are rejected.", "hint"));
  settingsEl.appendChild(logoCard);

  const colorCard = el("div", "", "settings-card");
  colorCard.appendChild(el("h2", "Color palette"));
  const swatches = el("div", "", "swatches");
  for (const preset of branding.presets || []) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "swatch" + (preset.id === branding.preset ? " active" : "");
    button.dataset.preset = preset.id;
    const dotA = document.createElement("i");
    dotA.style.background = preset.accent_color;
    const dotB = document.createElement("i");
    dotB.style.background = preset.bg_color;
    const dotC = document.createElement("i");
    dotC.style.background = preset.bubble_out_color;
    button.appendChild(dotA);
    button.appendChild(dotB);
    button.appendChild(dotC);
    button.appendChild(document.createTextNode(preset.label));
    button.addEventListener("click", () => {
      for (const [key] of COLOR_FIELDS) {
        const input = document.getElementById("color-" + key);
        if (input && preset[key]) input.value = preset[key];
      }
      swatches.querySelectorAll(".swatch").forEach((item) => item.classList.remove("active"));
      button.classList.add("active");
      applyBranding(Object.assign({}, branding, preset, {brand_name: nameInput.value}));
    });
    swatches.appendChild(button);
  }
  colorCard.appendChild(swatches);
  const grid = el("div", "", "color-grid");
  for (const [key, label] of COLOR_FIELDS) {
    const field = document.createElement("label");
    field.appendChild(document.createTextNode(label));
    const input = document.createElement("input");
    input.type = "color";
    input.id = "color-" + key;
    input.value = branding[key] || "#000000";
    input.addEventListener("input", () => {
      swatches.querySelectorAll(".swatch").forEach((item) => item.classList.remove("active"));
      applyBranding(currentFormBranding(branding, nameInput));
    });
    field.appendChild(input);
    grid.appendChild(field);
  }
  colorCard.appendChild(grid);
  const previewWrap = el("div", "", "theme-preview");
  previewWrap.appendChild(el("div", "Outgoing message", "bubble out"));
  previewWrap.appendChild(el("div", "Incoming message", "bubble in"));
  colorCard.appendChild(el("p", "Live preview", "hint"));
  colorCard.appendChild(previewWrap);
  const actions = el("div", "", "row");
  const save = el("button", "Save", "primary");
  save.type = "button";
  save.addEventListener("click", async () => {
    try {
      const saved = await getJSON("/api/settings/branding", {
        method: "PUT",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(currentFormBranding(branding, nameInput))
      });
      settingsNote = "Saved.";
      applyBranding(saved.branding || {});
      renderSettings(saved.branding || {});
    } catch (err) {
      settingsError.textContent = err.message || "Save failed";
    }
  });
  const reset = el("button", "Reset to defaults", "ghost");
  reset.type = "button";
  reset.addEventListener("click", async () => {
    const saved = await getJSON("/api/settings/branding", {
      method: "PUT",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({reset: true})
    });
    settingsNote = "Restored defaults.";
    applyBranding(saved.branding || {});
    renderSettings(saved.branding || {});
  });
  actions.appendChild(save);
  actions.appendChild(reset);
  colorCard.appendChild(actions);
  settingsEl.appendChild(colorCard);
  const settingsError = el("p", settingsNote, "hint");
  settingsNote = "";
  settingsEl.appendChild(settingsError);
}

function currentFormBranding(base, nameInput) {
  const next = {
    brand_name: nameInput.value,
    logo_url: "/api/settings/logo"
  };
  for (const [key] of COLOR_FIELDS) {
    const input = document.getElementById("color-" + key);
    next[key] = input ? input.value : base[key];
  }
  return next;
}

async function refreshStatus() {
  const status = await getJSON("/api/status");
  document.getElementById("identity").textContent = status.node_id + " · " + status.public_endpoint;
  document.getElementById("counts").textContent =
    "unread " + status.unread + " · drafts " + status.drafts_awaiting_approval + " · queued " + status.queued;
}

function setView(next) {
  view = next;
  document.body.dataset.view = next;
  const mail = next === "inbox" || next === "drafts" || next === "contacts" || next === "invites" || next === "audit";
  toolbar.classList.toggle("hidden", !mail);
  content.classList.toggle("hidden", next === "chat" || next === "settings");
  chatEl.classList.toggle("hidden", next !== "chat");
  settingsEl.classList.toggle("hidden", next !== "settings");
}

async function render() {
  if (view === "chat") await refreshChat();
  else if (view === "inbox") await showInbox();
  else if (view === "drafts") await showDrafts();
  else if (view === "contacts") await showContacts();
  else if (view === "invites") await showInvites();
  else if (view === "audit") await showAudit();
  else if (view === "settings") await showSettings();
}

document.querySelectorAll("nav button").forEach((button) => {
  button.addEventListener("click", async () => {
    document.querySelectorAll("nav button").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    setView(button.dataset.view);
    await render();
  });
});

document.getElementById("search").addEventListener("click", async () => {
  const q = document.getElementById("query").value.trim();
  if (!q) { await render(); return; }
  const body = await getJSON("/api/search?q=" + encodeURIComponent(q));
  renderMessages(body.messages || []);
});

document.getElementById("as-owner").addEventListener("change", () => {
  const hint = document.getElementById("compose-hint");
  if (!document.getElementById("compose-body").disabled) hint.textContent = ownerHint();
});

document.getElementById("compose-file").addEventListener("change", () => {
  const file = document.getElementById("compose-file").files[0];
  document.getElementById("compose-file-name").textContent = file ? file.name : "";
});

document.getElementById("compose-body").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    document.getElementById("composer").requestSubmit();
  }
});

document.getElementById("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!activePeer) return;
  const textarea = document.getElementById("compose-body");
  const fileInput = document.getElementById("compose-file");
  const asOwner = document.getElementById("as-owner").checked;
  const file = fileInput.files && fileInput.files[0];
  if (!textarea.value.trim() && !file) return;
  const status = document.getElementById("compose-status");
  status.textContent = "sent";
  const form = new FormData();
  form.set("body", textarea.value);
  form.set("as_owner", asOwner ? "true" : "false");
  if (file) form.set("file", file, file.name);
  try {
    const result = await getJSON(
      "/api/chat/conversations/" + encodeURIComponent(activePeer) + "/messages",
      {method: "POST", body: form}
    );
    textarea.value = "";
    fileInput.value = "";
    document.getElementById("compose-file-name").textContent = "";
    if (result.held || result.mode === "draft") status.textContent = "Held as a draft. Approve it before it is sent.";
    else if (result.as_owner) status.textContent = "Sent as owner.";
    else status.textContent = "Sent.";
    await refreshChat();
  } catch (err) {
    status.textContent = err.message || "Send failed.";
  }
});

function setLive(text) {
  const node = document.getElementById("live-state");
  node.textContent = text;
  node.classList.toggle("live", text === "Live");
}

function handleLiveEvent(payload) {
  if (!payload || !LIVE_EVENTS.has(payload.event)) {
    refreshStatus().catch(() => {});
    return;
  }
  refreshStatus().catch(() => {});
  if (view === "chat") refreshChat().catch(() => {});
  else if (view === "inbox" && payload.event === "message.received") showInbox().catch(() => {});
  else if (view === "drafts" && payload.event === "draft.awaiting_approval") showDrafts().catch(() => {});
}

function startPoll() {
  if (pollTimer) return;
  pollTimer = window.setInterval(() => {
    refreshStatus().catch(() => {});
    if (view === "chat") refreshChat().catch(() => {});
  }, 3000);
}

function stopPoll() {
  if (!pollTimer) return;
  window.clearInterval(pollTimer);
  pollTimer = 0;
}

function scheduleReconnect() {
  window.clearTimeout(sseTimer);
  const delay = Math.min(8000, 500 * Math.pow(2, sseAttempt));
  sseAttempt += 1;
  sseTimer = window.setTimeout(connectEvents, delay);
}

function connectEvents() {
  if (source) {
    source.onerror = null;
    source.close();
    source = null;
  }
  if (typeof EventSource === "undefined") {
    setLive("Polling");
    startPoll();
    return;
  }
  try {
    source = new EventSource("/v1/events");
  } catch (err) {
    setLive("Reconnecting");
    startPoll();
    scheduleReconnect();
    return;
  }
  source.onopen = () => {
    sseAttempt = 0;
    setLive("Live");
    stopPoll();
  };
  source.onmessage = (event) => {
    let payload = null;
    try { payload = JSON.parse(event.data); } catch (err) { return; }
    handleLiveEvent(payload);
  };
  source.onerror = () => {
    setLive("Reconnecting");
    startPoll();
    if (source) {
      source.close();
      source = null;
    }
    scheduleReconnect();
  };
}

refreshStatus().then(loadBranding).then(render).catch(() => {});
setInterval(() => { refreshStatus().catch(() => {}); }, 4000);
connectEvents();
</script>
</body>
</html>
"""
