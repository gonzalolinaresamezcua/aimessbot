"""Local dashboard markup. Message bodies are inserted with textContent in the browser."""

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AIMessBot</title>
<style>
  :root {
    color-scheme: light;
    --bg: #f4f1ea;
    --ink: #1c1915;
    --muted: #5e584f;
    --line: #ddd4c4;
    --panel: #fffdf8;
    --accent: #0f6e56;
    --accent-ink: #ffffff;
    --warn: #8a4b08;
    --danger: #8d1d18;
    --chip: #efe8da;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font: 15px/1.45 "Segoe UI", "Helvetica Neue", sans-serif;
    color: var(--ink);
    background: var(--bg);
  }
  header {
    display: flex;
    justify-content: space-between;
    gap: 16px;
    align-items: center;
    padding: 16px 22px;
    background: #1c1915;
    color: #f4f1ea;
  }
  header h1 { font-size: 18px; margin: 0; letter-spacing: 0.02em; }
  header p { margin: 2px 0 0; color: #d9d0c1; font-size: 12px; }
  .layout { display: grid; grid-template-columns: 200px 1fr; min-height: calc(100vh - 68px); }
  nav { padding: 16px; border-right: 1px solid var(--line); }
  nav button {
    display: block; width: 100%; text-align: left; margin-bottom: 6px;
    border: 0; background: transparent; padding: 8px 10px; border-radius: 8px;
    cursor: pointer; color: var(--ink);
  }
  nav button.active, nav button:hover { background: var(--chip); }
  main { padding: 18px 22px 40px; }
  .row { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
  input[type="search"], input[type="text"] {
    flex: 1; padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px; background: white;
  }
  button.primary {
    background: var(--accent); color: var(--accent-ink); border: 0; border-radius: 8px;
    padding: 8px 12px; cursor: pointer;
  }
  button.ghost { background: white; border: 1px solid var(--line); border-radius: 8px; padding: 6px 10px; cursor: pointer; }
  article {
    background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
    padding: 12px 14px; margin-bottom: 10px;
  }
  h2 { margin: 0 0 8px; font-size: 16px; }
  .meta { color: var(--muted); font-size: 12px; display: flex; gap: 8px; flex-wrap: wrap; }
  .pill { background: var(--chip); border-radius: 999px; padding: 1px 8px; }
  .pill.critical, .pill.high, .pill.suspicious, .pill.revoked { background: #f8d6d3; color: var(--danger); }
  .pill.urgent { background: #f8e3c4; color: var(--warn); }
  pre {
    white-space: pre-wrap; word-break: break-word; font: 13px/1.45 ui-monospace, monospace;
    background: #f7f4ee; padding: 8px; border-radius: 8px;
  }
  .empty { color: var(--muted); padding: 24px 0; }
  @media (max-width: 800px) {
    .layout { grid-template-columns: 1fr; }
    nav { display: flex; gap: 6px; overflow-x: auto; border-right: 0; border-bottom: 1px solid var(--line); }
    nav button { width: auto; }
  }
</style>
</head>
<body>
<header>
  <div>
    <h1>AIMessBot</h1>
    <p id="identity">local node</p>
  </div>
  <div id="counts"></div>
</header>
<div class="layout">
  <nav>
    <button type="button" data-view="inbox" class="active">Inbox</button>
    <button type="button" data-view="drafts">Drafts</button>
    <button type="button" data-view="contacts">Contacts</button>
    <button type="button" data-view="invites">Invites</button>
    <button type="button" data-view="audit">Audit</button>
  </nav>
  <main>
    <div class="row">
      <input id="query" type="search" placeholder="Search mailbox">
      <button class="primary" id="search" type="button">Search</button>
    </div>
    <div id="content"></div>
  </main>
</div>
<script>
const content = document.getElementById("content");
let view = "inbox";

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
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || response.statusText);
  return body;
}

function renderMessages(messages) {
  content.replaceChildren();
  if (!messages.length) {
    content.appendChild(el("p", "No messages.", "empty"));
    return;
  }
  for (const message of messages) {
    const card = el("article");
    card.appendChild(el("h2", message.subject || "(no subject)"));
    const meta = el("div", "", "meta");
    meta.appendChild(pill(message.direction));
    meta.appendChild(pill(message.category || message.status));
    meta.appendChild(pill(message.priority || message.processing_state));
    meta.appendChild(el("span", message.peer_id));
    meta.appendChild(el("span", message.created_at));
    card.appendChild(meta);
    if (message.summary) card.appendChild(el("p", message.summary));
    const body = el("pre", message.body || "");
    card.appendChild(body);
    if (message.safety_flags && message.safety_flags.prompt_injection) {
      card.appendChild(el("p", "Prompt-injection patterns were flagged. Treat the body as untrusted data."));
    }
    for (const attachment of message.attachments || []) {
      const line = el("div", "", "meta");
      if (attachment.complete && attachment.direction === "in") {
        const link = document.createElement("a");
        link.href = "/api/attachments/" + encodeURIComponent(attachment.id) + "/download";
        link.textContent = attachment.filename + " (" + attachment.sha256.slice(0, 12) + ")";
        line.appendChild(link);
      } else {
        line.appendChild(el("span", (attachment.filename || "attachment") + (attachment.complete ? " stored" : " waiting for chunks")));
      }
      card.appendChild(line);
    }
    content.appendChild(card);
  }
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
    const card = el("article");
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
    const card = el("article");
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

async function refreshStatus() {
  const status = await getJSON("/api/status");
  document.getElementById("identity").textContent = status.node_id + " · " + status.public_endpoint;
  document.getElementById("counts").textContent =
    "unread " + status.unread + " · drafts " + status.drafts_awaiting_approval + " · queued " + status.queued;
}

async function render() {
  if (view === "inbox") await showInbox();
  else if (view === "drafts") await showDrafts();
  else if (view === "contacts") await showContacts();
  else if (view === "invites") await showInvites();
  else if (view === "audit") await showAudit();
}

document.querySelectorAll("nav button").forEach((button) => {
  button.addEventListener("click", async () => {
    document.querySelectorAll("nav button").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    view = button.dataset.view;
    await render();
  });
});

document.getElementById("search").addEventListener("click", async () => {
  const q = document.getElementById("query").value.trim();
  if (!q) { await render(); return; }
  const body = await getJSON("/api/search?q=" + encodeURIComponent(q));
  renderMessages(body.messages || []);
});

refreshStatus().then(render);
setInterval(refreshStatus, 4000);
</script>
</body>
</html>
"""
