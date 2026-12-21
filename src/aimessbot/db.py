"""SQLite mailbox: contacts, invites, messages, attachments, drafts, audit, FTS5."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from aimessbot.errors import ConfigError
from aimessbot.util import utcnow_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contacts (
    node_id TEXT PRIMARY KEY,
    alias TEXT,
    sign_public TEXT NOT NULL,
    enc_public TEXT NOT NULL,
    endpoint TEXT,
    allow_messages INTEGER NOT NULL DEFAULT 1,
    allow_attachments INTEGER NOT NULL DEFAULT 1,
    allow_auto_reply INTEGER NOT NULL DEFAULT 0,
    auto_reply_policy TEXT NOT NULL DEFAULT 'none',
    notify_owner TEXT NOT NULL DEFAULT 'always',
    trust_level TEXT NOT NULL DEFAULT 'limited',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS invites (
    invite_id TEXT PRIMARY KEY,
    token_json TEXT NOT NULL,
    uri TEXT NOT NULL,
    max_uses INTEGER NOT NULL,
    use_count INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,
    created_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    note TEXT
);

CREATE TABLE IF NOT EXISTS invite_redemptions (
    invite_id TEXT NOT NULL,
    redeemer_id TEXT NOT NULL,
    redeemed_at TEXT NOT NULL,
    PRIMARY KEY (invite_id, redeemer_id)
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    thread_id TEXT,
    peer_id TEXT NOT NULL,
    direction TEXT NOT NULL,
    subject TEXT,
    body TEXT,
    body_format TEXT,
    in_reply_to TEXT,
    payload_json TEXT,
    status TEXT NOT NULL,
    processing_state TEXT NOT NULL,
    category TEXT,
    priority TEXT,
    summary TEXT,
    suggested_action TEXT,
    safety_flags_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    delivered_at TEXT,
    read_at TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    last_error TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    subject,
    body,
    payload_json,
    summary,
    content='messages',
    content_rowid='rowid',
    tokenize = 'unicode61'
);

CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, subject, body, payload_json, summary)
    VALUES (
        new.rowid,
        coalesce(new.subject, ''),
        coalesce(new.body, ''),
        coalesce(new.payload_json, ''),
        coalesce(new.summary, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, subject, body, payload_json, summary)
    VALUES (
        'delete',
        old.rowid,
        coalesce(old.subject, ''),
        coalesce(old.body, ''),
        coalesce(old.payload_json, ''),
        coalesce(old.summary, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, subject, body, payload_json, summary)
    VALUES (
        'delete',
        old.rowid,
        coalesce(old.subject, ''),
        coalesce(old.body, ''),
        coalesce(old.payload_json, ''),
        coalesce(old.summary, '')
    );
    INSERT INTO messages_fts(rowid, subject, body, payload_json, summary)
    VALUES (
        new.rowid,
        coalesce(new.subject, ''),
        coalesce(new.body, ''),
        coalesce(new.payload_json, ''),
        coalesce(new.summary, '')
    );
END;

CREATE TABLE IF NOT EXISTS attachments (
    id TEXT PRIMARY KEY,
    message_id TEXT,
    peer_id TEXT,
    direction TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime TEXT,
    size INTEGER,
    sha256 TEXT NOT NULL,
    chunk_size INTEGER,
    total_chunks INTEGER,
    received_chunks INTEGER NOT NULL DEFAULT 0,
    path TEXT,
    complete INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attachment_chunks (
    attachment_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    path TEXT NOT NULL,
    PRIMARY KEY (attachment_id, idx)
);

CREATE TABLE IF NOT EXISTS drafts (
    id TEXT PRIMARY KEY,
    peer_id TEXT NOT NULL,
    thread_id TEXT,
    in_reply_to TEXT,
    subject TEXT,
    body TEXT,
    body_format TEXT,
    payload_json TEXT,
    state TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outbox (
    id TEXT PRIMARY KEY,
    peer_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS receipts (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    peer_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seen_envelopes (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    received_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, created_at);
CREATE INDEX IF NOT EXISTS idx_messages_inbox ON messages(direction, created_at);
CREATE INDEX IF NOT EXISTS idx_messages_peer ON messages(peer_id, created_at);
CREATE INDEX IF NOT EXISTS idx_outbox_due ON outbox(status, next_attempt_at);
"""

MESSAGE_FIELDS = {
    "thread_id",
    "peer_id",
    "direction",
    "subject",
    "body",
    "body_format",
    "in_reply_to",
    "payload_json",
    "status",
    "processing_state",
    "category",
    "priority",
    "summary",
    "suggested_action",
    "safety_flags_json",
    "updated_at",
    "delivered_at",
    "read_at",
    "attempt_count",
    "next_attempt_at",
    "last_error",
}

CONTACT_FIELDS = {
    "alias",
    "sign_public",
    "enc_public",
    "endpoint",
    "allow_messages",
    "allow_attachments",
    "allow_auto_reply",
    "auto_reply_policy",
    "notify_owner",
    "trust_level",
    "updated_at",
    "revoked_at",
}

BOOL_CONTACT_FIELDS = ("allow_messages", "allow_attachments", "allow_auto_reply")


def _dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}


def _contact_out(row: dict | None) -> dict | None:
    if row is None:
        return None
    for field in BOOL_CONTACT_FIELDS:
        row[field] = bool(row[field])
    row["revoked"] = row.get("trust_level") == "revoked"
    return row


class Database:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.executescript(SCHEMA)
            self._conn.commit()
        except sqlite3.OperationalError as exc:
            raise ConfigError(
                "SQLite failed to initialize the mailbox. FTS5 support is required. "
                f"Underlying error: {exc}"
            ) from exc

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def audit(self, actor: str, action: str, detail: dict | None = None) -> None:
        payload = json.dumps(detail or {}, sort_keys=True, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_log(ts, actor, action, detail_json) VALUES (?, ?, ?, ?)",
                (utcnow_iso(), actor, action, payload),
            )
            self._conn.commit()

    def list_audit(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result = []
        for row in rows:
            item = _dict(row)
            item["detail"] = json.loads(item.pop("detail_json") or "{}")
            result.append(item)
        return result

    def upsert_contact(self, contact: dict) -> dict:
        now = utcnow_iso()
        record = {
            "node_id": contact["node_id"],
            "alias": contact.get("alias"),
            "sign_public": contact["sign_public"],
            "enc_public": contact["enc_public"],
            "endpoint": contact.get("endpoint"),
            "allow_messages": int(bool(contact.get("allow_messages", True))),
            "allow_attachments": int(bool(contact.get("allow_attachments", True))),
            "allow_auto_reply": int(bool(contact.get("allow_auto_reply", False))),
            "auto_reply_policy": contact.get("auto_reply_policy", "none"),
            "notify_owner": contact.get("notify_owner", "always"),
            "trust_level": contact.get("trust_level", "limited"),
            "created_at": contact.get("created_at") or now,
            "updated_at": now,
            "revoked_at": contact.get("revoked_at"),
        }
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO contacts(
                    node_id, alias, sign_public, enc_public, endpoint,
                    allow_messages, allow_attachments, allow_auto_reply,
                    auto_reply_policy, notify_owner, trust_level,
                    created_at, updated_at, revoked_at
                ) VALUES (
                    :node_id, :alias, :sign_public, :enc_public, :endpoint,
                    :allow_messages, :allow_attachments, :allow_auto_reply,
                    :auto_reply_policy, :notify_owner, :trust_level,
                    :created_at, :updated_at, :revoked_at
                )
                ON CONFLICT(node_id) DO UPDATE SET
                    alias=excluded.alias,
                    sign_public=excluded.sign_public,
                    enc_public=excluded.enc_public,
                    endpoint=excluded.endpoint,
                    allow_messages=excluded.allow_messages,
                    allow_attachments=excluded.allow_attachments,
                    allow_auto_reply=excluded.allow_auto_reply,
                    auto_reply_policy=excluded.auto_reply_policy,
                    notify_owner=excluded.notify_owner,
                    trust_level=excluded.trust_level,
                    updated_at=excluded.updated_at,
                    revoked_at=excluded.revoked_at
                """,
                record,
            )
            self._conn.commit()
        return self.get_contact(record["node_id"])

    def update_contact(self, node_id: str, **fields: Any) -> dict | None:
        unknown = set(fields) - CONTACT_FIELDS
        if unknown:
            raise ValueError(f"unknown contact fields: {sorted(unknown)}")
        for field in BOOL_CONTACT_FIELDS:
            if field in fields:
                fields[field] = int(bool(fields[field]))
        fields["updated_at"] = utcnow_iso()
        assignments = ", ".join(f"{name}=?" for name in fields)
        values = list(fields.values()) + [node_id]
        with self._lock:
            cursor = self._conn.execute(
                f"UPDATE contacts SET {assignments} WHERE node_id=?",
                values,
            )
            self._conn.commit()
            if cursor.rowcount == 0:
                return None
        return self.get_contact(node_id)

    def get_contact(self, node_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM contacts WHERE node_id=?",
                (node_id,),
            ).fetchone()
        return _contact_out(_dict(row))

    def list_contacts(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM contacts ORDER BY created_at ASC"
            ).fetchall()
        return [_contact_out(_dict(row)) for row in rows]

    def insert_invite(self, invite: dict) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO invites(
                    invite_id, token_json, uri, max_uses, use_count,
                    expires_at, created_at, revoked, note
                ) VALUES (?, ?, ?, ?, 0, ?, ?, 0, ?)
                """,
                (
                    invite["invite_id"],
                    invite["token_json"],
                    invite["uri"],
                    invite["max_uses"],
                    invite.get("expires_at"),
                    invite["created_at"],
                    invite.get("note"),
                ),
            )
            self._conn.commit()

    def get_invite(self, invite_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM invites WHERE invite_id=?",
                (invite_id,),
            ).fetchone()
        item = _dict(row)
        if item:
            item["revoked"] = bool(item["revoked"])
            item["token"] = json.loads(item["token_json"])
        return item

    def list_invites(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM invites ORDER BY created_at DESC"
            ).fetchall()
        items = []
        for row in rows:
            item = _dict(row)
            item["revoked"] = bool(item["revoked"])
            item["token"] = json.loads(item["token_json"])
            items.append(item)
        return items

    def revoke_invite(self, invite_id: str) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE invites SET revoked=1 WHERE invite_id=?",
                (invite_id,),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def get_redemption(self, invite_id: str, redeemer_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM invite_redemptions
                WHERE invite_id=? AND redeemer_id=?
                """,
                (invite_id, redeemer_id),
            ).fetchone()
        return _dict(row)

    def list_queued(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM outbox
                WHERE status='queued'
                ORDER BY created_at ASC, rowid ASC
                """
            ).fetchall()
        return [_dict(row) for row in rows]

    def try_redeem(self, invite_id: str, redeemer_id: str) -> str:
        """Consume one invite use. Returns ok, replay, exhausted, missing, or revoked."""
        now = utcnow_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM invites WHERE invite_id=?",
                (invite_id,),
            ).fetchone()
            if row is None:
                return "missing"
            if row["revoked"]:
                return "revoked"
            existing = self._conn.execute(
                """
                SELECT 1 FROM invite_redemptions
                WHERE invite_id=? AND redeemer_id=?
                """,
                (invite_id, redeemer_id),
            ).fetchone()
            if existing is not None:
                return "replay"
            if int(row["use_count"]) >= int(row["max_uses"]):
                return "exhausted"
            self._conn.execute(
                """
                INSERT INTO invite_redemptions(invite_id, redeemer_id, redeemed_at)
                VALUES (?, ?, ?)
                """,
                (invite_id, redeemer_id, now),
            )
            self._conn.execute(
                "UPDATE invites SET use_count = use_count + 1 WHERE invite_id=?",
                (invite_id,),
            )
            self._conn.commit()
            return "ok"

    def is_seen(self, envelope_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM seen_envelopes WHERE id=?",
                (envelope_id,),
            ).fetchone()
        return row is not None

    def mark_seen(self, envelope_id: str, kind: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO seen_envelopes(id, kind, received_at) VALUES (?, ?, ?)",
                (envelope_id, kind, utcnow_iso()),
            )
            self._conn.commit()

    def insert_message(self, message: dict) -> None:
        now = utcnow_iso()
        message = dict(message)
        message.setdefault("created_at", now)
        message.setdefault("updated_at", now)
        message.setdefault("attempt_count", 0)
        columns = [
            "id",
            "thread_id",
            "peer_id",
            "direction",
            "subject",
            "body",
            "body_format",
            "in_reply_to",
            "payload_json",
            "status",
            "processing_state",
            "category",
            "priority",
            "summary",
            "suggested_action",
            "safety_flags_json",
            "created_at",
            "updated_at",
            "delivered_at",
            "read_at",
            "attempt_count",
            "next_attempt_at",
            "last_error",
        ]
        placeholders = ", ".join("?" for _ in columns)
        with self._lock:
            self._conn.execute(
                f"INSERT INTO messages({', '.join(columns)}) VALUES ({placeholders})",
                [message.get(column) for column in columns],
            )
            self._conn.commit()

    def get_message(self, message_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM messages WHERE id=?",
                (message_id,),
            ).fetchone()
        return self._message_out(_dict(row))

    def update_message(self, message_id: str, **fields: Any) -> dict | None:
        unknown = set(fields) - MESSAGE_FIELDS
        if unknown:
            raise ValueError(f"unknown message fields: {sorted(unknown)}")
        fields["updated_at"] = utcnow_iso()
        assignments = ", ".join(f"{name}=?" for name in fields)
        values = list(fields.values()) + [message_id]
        with self._lock:
            cursor = self._conn.execute(
                f"UPDATE messages SET {assignments} WHERE id=?",
                values,
            )
            self._conn.commit()
            if cursor.rowcount == 0:
                return None
        return self.get_message(message_id)

    def list_inbox(self, *, unread: bool = False, limit: int = 100) -> list[dict]:
        query = "SELECT * FROM messages WHERE direction='in'"
        if unread:
            query += " AND read_at IS NULL"
        query += " ORDER BY created_at DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(query, (limit,)).fetchall()
        return [self._message_out(_dict(row)) for row in rows]

    def list_thread(self, thread_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE thread_id=? ORDER BY created_at ASC",
                (thread_id,),
            ).fetchall()
        return [self._message_out(_dict(row)) for row in rows]

    def list_peer_messages(self, peer_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE peer_id=?
                ORDER BY created_at ASC, rowid ASC
                """,
                (peer_id,),
            ).fetchall()
        return [self._message_out(_dict(row)) for row in rows]

    def peer_activity(self) -> dict[str, dict]:
        """Per-peer unread counts plus the latest message and pending draft."""
        with self._lock:
            messages = self._conn.execute(
                """
                SELECT peer_id, direction, subject, body, status, created_at, read_at
                FROM messages
                ORDER BY created_at ASC, rowid ASC
                """
            ).fetchall()
            drafts = self._conn.execute(
                """
                SELECT peer_id, subject, body, created_at, state
                FROM drafts
                WHERE state='awaiting_approval'
                ORDER BY created_at ASC
                """
            ).fetchall()
        activity: dict[str, dict] = {}
        for row in messages:
            item = activity.setdefault(
                row["peer_id"],
                {"unread": 0, "pending_drafts": 0, "last_message": None, "last_draft": None},
            )
            item["last_message"] = _dict(row)
            if row["direction"] == "in" and row["read_at"] is None:
                item["unread"] += 1
        for row in drafts:
            item = activity.setdefault(
                row["peer_id"],
                {"unread": 0, "pending_drafts": 0, "last_message": None, "last_draft": None},
            )
            item["pending_drafts"] += 1
            item["last_draft"] = _dict(row)
        return activity

    def search(self, query: str, limit: int = 50) -> list[dict]:
        if not query:
            return []
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT m.* FROM messages_fts
                JOIN messages m ON m.rowid = messages_fts.rowid
                WHERE messages_fts MATCH ?
                ORDER BY m.created_at DESC
                LIMIT ?
                """,
                (query, limit),
            ).fetchall()
        return [self._message_out(_dict(row)) for row in rows]

    def _message_out(self, item: dict | None) -> dict | None:
        if item is None:
            return None
        raw = item.get("payload_json")
        item["data"] = json.loads(raw) if raw else {}
        flags = item.get("safety_flags_json")
        item["safety_flags"] = json.loads(flags) if flags else {}
        item["attachments"] = self.list_attachments(message_id=item["id"])
        return item

    def insert_attachment(self, attachment: dict) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO attachments(
                    id, message_id, peer_id, direction, filename, mime, size,
                    sha256, chunk_size, total_chunks, received_chunks, path,
                    complete, error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    attachment["id"],
                    attachment.get("message_id"),
                    attachment.get("peer_id"),
                    attachment["direction"],
                    attachment["filename"],
                    attachment.get("mime"),
                    attachment.get("size"),
                    attachment["sha256"],
                    attachment.get("chunk_size"),
                    attachment.get("total_chunks"),
                    attachment.get("received_chunks", 0),
                    attachment.get("path"),
                    int(bool(attachment.get("complete", False))),
                    attachment.get("error"),
                    attachment.get("created_at") or utcnow_iso(),
                ),
            )
            self._conn.commit()

    def get_attachment(self, attachment_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM attachments WHERE id=?",
                (attachment_id,),
            ).fetchone()
        item = _dict(row)
        if item:
            item["complete"] = bool(item["complete"])
        return item

    def list_attachments(self, message_id: str | None = None) -> list[dict]:
        with self._lock:
            if message_id is None:
                rows = self._conn.execute(
                    "SELECT * FROM attachments ORDER BY created_at DESC"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM attachments WHERE message_id=? ORDER BY created_at ASC",
                    (message_id,),
                ).fetchall()
        items = []
        for row in rows:
            item = _dict(row)
            item["complete"] = bool(item["complete"])
            items.append(item)
        return items

    def update_attachment(self, attachment_id: str, **fields: Any) -> None:
        if "complete" in fields:
            fields["complete"] = int(bool(fields["complete"]))
        assignments = ", ".join(f"{name}=?" for name in fields)
        values = list(fields.values()) + [attachment_id]
        with self._lock:
            self._conn.execute(
                f"UPDATE attachments SET {assignments} WHERE id=?",
                values,
            )
            self._conn.commit()

    def record_chunk(self, attachment_id: str, index: int, digest: str, path: str) -> str:
        """Store a chunk. Returns ``inserted``, ``duplicate``, or ``conflict``."""
        with self._lock:
            existing = self._conn.execute(
                "SELECT sha256 FROM attachment_chunks WHERE attachment_id=? AND idx=?",
                (attachment_id, index),
            ).fetchone()
            if existing is not None:
                return "duplicate" if existing["sha256"] == digest else "conflict"
            self._conn.execute(
                """
                INSERT INTO attachment_chunks(attachment_id, idx, sha256, path)
                VALUES (?, ?, ?, ?)
                """,
                (attachment_id, index, digest, path),
            )
            self._conn.execute(
                """
                UPDATE attachments
                SET received_chunks = (
                    SELECT COUNT(*) FROM attachment_chunks WHERE attachment_id=?
                )
                WHERE id=?
                """,
                (attachment_id, attachment_id),
            )
            self._conn.commit()
        return "inserted"

    def chunk_count(self, attachment_id: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM attachment_chunks WHERE attachment_id=?",
                (attachment_id,),
            ).fetchone()
        return int(row["n"])

    def list_chunk_paths(self, attachment_id: str) -> list[tuple[int, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT idx, path FROM attachment_chunks WHERE attachment_id=? ORDER BY idx ASC",
                (attachment_id,),
            ).fetchall()
        return [(int(row["idx"]), row["path"]) for row in rows]

    def insert_draft(self, draft: dict) -> None:
        now = utcnow_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO drafts(
                    id, peer_id, thread_id, in_reply_to, subject, body,
                    body_format, payload_json, state, reason, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    draft["id"],
                    draft["peer_id"],
                    draft.get("thread_id"),
                    draft.get("in_reply_to"),
                    draft.get("subject"),
                    draft.get("body"),
                    draft.get("body_format") or "markdown",
                    draft.get("payload_json"),
                    draft["state"],
                    draft.get("reason"),
                    now,
                    now,
                ),
            )
            self._conn.commit()

    def get_draft(self, draft_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM drafts WHERE id=?",
                (draft_id,),
            ).fetchone()
        return self._draft_out(_dict(row))

    def list_drafts(self, state: str | None = None) -> list[dict]:
        with self._lock:
            if state:
                rows = self._conn.execute(
                    "SELECT * FROM drafts WHERE state=? ORDER BY created_at DESC",
                    (state,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM drafts ORDER BY created_at DESC"
                ).fetchall()
        return [self._draft_out(_dict(row)) for row in rows]

    def update_draft(self, draft_id: str, **fields: Any) -> dict | None:
        fields["updated_at"] = utcnow_iso()
        assignments = ", ".join(f"{name}=?" for name in fields)
        values = list(fields.values()) + [draft_id]
        with self._lock:
            cursor = self._conn.execute(
                f"UPDATE drafts SET {assignments} WHERE id=?",
                values,
            )
            self._conn.commit()
            if cursor.rowcount == 0:
                return None
        return self.get_draft(draft_id)

    def _draft_out(self, item: dict | None) -> dict | None:
        if item is None:
            return None
        raw = item.get("payload_json")
        item["data"] = json.loads(raw) if raw else {}
        return item

    def enqueue(self, item: dict) -> None:
        now = utcnow_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO outbox(
                    id, peer_id, kind, payload_json, status, attempt_count,
                    next_attempt_at, last_error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status='queued',
                    attempt_count=excluded.attempt_count,
                    next_attempt_at=excluded.next_attempt_at,
                    last_error=excluded.last_error,
                    updated_at=excluded.updated_at
                """,
                (
                    item["id"],
                    item["peer_id"],
                    item["kind"],
                    item["payload_json"],
                    item.get("attempt_count", 0),
                    item["next_attempt_at"],
                    item.get("last_error"),
                    item.get("created_at") or now,
                    now,
                ),
            )
            self._conn.commit()

    def update_outbox(self, item_id: str, **fields: Any) -> None:
        fields["updated_at"] = utcnow_iso()
        assignments = ", ".join(f"{name}=?" for name in fields)
        values = list(fields.values()) + [item_id]
        with self._lock:
            self._conn.execute(
                f"UPDATE outbox SET {assignments} WHERE id=?",
                values,
            )
            self._conn.commit()

    def get_outbox(self, item_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM outbox WHERE id=?",
                (item_id,),
            ).fetchone()
        return _dict(row)

    def count_outbox(self, status: str = "queued") -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM outbox WHERE status=?",
                (status,),
            ).fetchone()
        return int(row["n"])

    def insert_receipt(self, receipt: dict) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO receipts(id, message_id, peer_id, kind, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    receipt["id"],
                    receipt["message_id"],
                    receipt["peer_id"],
                    receipt["kind"],
                    receipt.get("created_at") or utcnow_iso(),
                ),
            )
            self._conn.commit()

    def counts(self) -> dict:
        with self._lock:
            unread = self._conn.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE direction='in' AND read_at IS NULL"
            ).fetchone()["n"]
            contacts = self._conn.execute("SELECT COUNT(*) AS n FROM contacts").fetchone()["n"]
            queued = self._conn.execute(
                "SELECT COUNT(*) AS n FROM outbox WHERE status='queued'"
            ).fetchone()["n"]
            drafts = self._conn.execute(
                "SELECT COUNT(*) AS n FROM drafts WHERE state='awaiting_approval'"
            ).fetchone()["n"]
        return {
            "unread": int(unread),
            "contacts": int(contacts),
            "queued": int(queued),
            "drafts_awaiting_approval": int(drafts),
        }


def fts_query(text: str) -> str:
    import re

    tokens = re.findall(r"[\w]+", text, flags=re.UNICODE)
    if not tokens:
        return ""
    return " AND ".join(f'"{token}"' for token in tokens)
