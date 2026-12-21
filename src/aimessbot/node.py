"""The local AIMessBot node: invites, mailbox, outbox, and reply policy."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import uuid
from datetime import timedelta
from pathlib import Path

import httpx

from aimessbot import __version__
from aimessbot.attachments import AttachmentStore
from aimessbot.chat import conversation_summary, merge_timeline, public_draft, public_message
from aimessbot.classifier import classify_message
from aimessbot.codec import b64d, b64e, canonical
from aimessbot.config import (
    DEFAULT_CONFIG,
    apply_endpoint,
    default_home,
    load_config,
    save_config,
)
from aimessbot.crypto import decrypt_payload, seal, sign_bytes, verify_bytes, verify_envelope_signature
from aimessbot.db import Database, fts_query
from aimessbot.errors import (
    AimessError,
    ConfigError,
    NotFoundError,
    PermanentError,
    ProtocolError,
    TemporaryError,
)
from aimessbot.hooks import Notifier, should_notify
from aimessbot.identity import (
    derive_node_id,
    generate_identity,
    identity_path,
    load_identity,
    save_identity,
)
from aimessbot.queue import compute_backoff_seconds
from aimessbot.transport import build_transport
from aimessbot.util import parse_iso, safe_filename, sha256_bytes, utcnow, utcnow_iso

logger = logging.getLogger("aimessbot.node")

INVITE_PREFIX = "aimess://invite/"
TRUST_LEVELS = {"trusted", "limited", "quarantine", "revoked"}
AUTO_REPLY_POLICIES = {"none", "ack_only", "ai_allowed"}
NOTIFY_MODES = {"always", "urgent_only", "digest", "never"}
ACK_BODY = "Acknowledged. Your message was received."

DATA_FILES = (
    "identity.json",
    "config.json",
    "aimess.db",
    "aimess.db-wal",
    "aimess.db-shm",
    "events.jsonl",
    "aimess.pid",
)


class Node:
    """One AIMessBot installation: identity, SQLite mailbox, and peer endpoint."""

    def __init__(self, home: Path):
        self.home = Path(home)
        self.config = load_config(self.home)
        self.identity = load_identity(self.home)
        self.db = Database(self.home / "aimess.db")
        self.attachments = AttachmentStore(self.home)
        self.notifier = Notifier(self.home, lambda: self.config)
        self.transport = build_transport(self.config)
        self._flush_lock = threading.Lock()

    @classmethod
    def open(cls, home: Path | None = None) -> "Node":
        return cls(Path(home) if home is not None else default_home())

    @classmethod
    def initialize(
        cls,
        home: Path,
        *,
        endpoint: str | None = None,
        listen: str | None = None,
        force: bool = False,
    ) -> "Node":
        home = Path(home)
        home.mkdir(parents=True, exist_ok=True)
        os.chmod(home, 0o700)
        if identity_path(home).exists():
            if not force:
                raise ConfigError(
                    f"already initialized at {home}; pass --force to replace the identity"
                )
            _backup_node_data(home)
        identity = generate_identity()
        save_identity(home, identity)
        config = dict(DEFAULT_CONFIG)
        if endpoint:
            apply_endpoint(config, endpoint, listen=listen)
        elif listen:
            apply_endpoint(config, f"http://{listen}", listen=listen)
        save_config(home, config)
        node = cls(home)
        node.db.audit("local", "node_init", {"node_id": identity.node_id, "home": str(home)})
        logger.info("Initialized AIMessBot node %s at %s", identity.node_id, home)
        return node

    def save_config(self) -> None:
        save_config(self.home, self.config)
        self.transport = build_transport(self.config)

    def status(self) -> dict:
        counts = self.db.counts()
        return {
            "ok": True,
            "version": __version__,
            "node_id": self.identity.node_id,
            "home": str(self.home),
            "public_endpoint": self.config.get("public_endpoint"),
            "listen": f"{self.config['listen_host']}:{self.config['listen_port']}",
            "running": self.running_pid() is not None,
            "pid": self.running_pid(),
            "sign_public": b64e(self.identity.sign_public),
            "enc_public": b64e(self.identity.enc_public),
            **counts,
        }

    def running_pid(self) -> int | None:
        path = self.home / "aimess.pid"
        if not path.is_file():
            return None
        try:
            pid = int(path.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
        except Exception:
            return None
        return pid

    # --- invites ---------------------------------------------------------

    def create_invite(
        self,
        *,
        max_uses: int = 1,
        ttl_seconds: int | None = 7 * 24 * 3600,
        note: str = "",
        permissions: dict | None = None,
    ) -> dict:
        if max_uses < 1:
            raise ConfigError("max_uses must be at least 1")
        perms = _default_permissions()
        if permissions:
            unknown = set(permissions) - set(perms)
            if unknown:
                raise ConfigError(f"unknown permission fields: {sorted(unknown)}")
            perms.update(permissions)
            _validate_permission_values(perms)
        expires_at = None
        if ttl_seconds is not None:
            expires_at = (utcnow() + timedelta(seconds=ttl_seconds)).isoformat()
        invite_id = "inv_" + uuid.uuid4().hex
        body = {
            "v": 1,
            "invite_id": invite_id,
            "issuer_id": self.identity.node_id,
            "issuer_sign_pub": b64e(self.identity.sign_public),
            "issuer_enc_pub": b64e(self.identity.enc_public),
            "issuer_endpoint": self.config["public_endpoint"],
            "max_uses": max_uses,
            "expires_at": expires_at,
            "note": note or "",
            "permissions": perms,
        }
        body["sig"] = b64e(sign_bytes(self.identity.sign_private, canonical(body)))
        uri = INVITE_PREFIX + b64e(canonical(body))
        created_at = utcnow_iso()
        self.db.insert_invite(
            {
                "invite_id": invite_id,
                "token_json": json.dumps(body, ensure_ascii=False),
                "uri": uri,
                "max_uses": max_uses,
                "expires_at": expires_at,
                "created_at": created_at,
                "note": note or "",
            }
        )
        self.db.audit(
            "local",
            "invite_create",
            {"invite_id": invite_id, "max_uses": max_uses, "expires_at": expires_at},
        )
        return {
            "invite_id": invite_id,
            "uri": uri,
            "max_uses": max_uses,
            "expires_at": expires_at,
            "note": note or "",
            "permissions": perms,
        }

    def list_invites(self) -> list[dict]:
        items = []
        for invite in self.db.list_invites():
            items.append(
                {
                    "invite_id": invite["invite_id"],
                    "uri": invite["uri"],
                    "max_uses": invite["max_uses"],
                    "use_count": invite["use_count"],
                    "expires_at": invite["expires_at"],
                    "revoked": invite["revoked"],
                    "note": invite["note"],
                    "created_at": invite["created_at"],
                }
            )
        return items

    def revoke_invite(self, invite_id: str) -> dict:
        if not self.db.revoke_invite(invite_id):
            raise NotFoundError(f"invite {invite_id} not found")
        self.db.audit("local", "invite_revoke", {"invite_id": invite_id})
        invite = self.db.get_invite(invite_id)
        return {"invite_id": invite_id, "revoked": True, "use_count": invite["use_count"]}

    def accept_invite(self, uri: str) -> dict:
        token = parse_invite_uri(uri)
        _check_expiry(token.get("expires_at"), "invite_expired")
        if token["issuer_id"] == self.identity.node_id:
            raise ProtocolError("cannot_redeem_own_invite", 400)
        payload = {
            "invite": token,
            "card": self.identity.public_card(self.config["public_endpoint"]),
        }
        envelope = seal(
            self.identity,
            token["issuer_id"],
            b64d(token["issuer_enc_pub"]),
            "invite_redeem",
            payload,
        )
        try:
            result = self._deliver(token["issuer_endpoint"], envelope)
        except PermanentError as exc:
            raise ProtocolError(str(exc), 403) from exc
        except TemporaryError as exc:
            raise AimessError(f"issuer is unreachable: {exc}") from exc
        self.db.upsert_contact(
            {
                "node_id": token["issuer_id"],
                "alias": token.get("note") or None,
                "sign_public": token["issuer_sign_pub"],
                "enc_public": token["issuer_enc_pub"],
                "endpoint": token["issuer_endpoint"],
                "allow_messages": True,
                "allow_attachments": True,
                "allow_auto_reply": False,
                "auto_reply_policy": "none",
                "notify_owner": "always",
                "trust_level": "trusted",
            }
        )
        self.db.audit("local", "invite_accept", {"issuer_id": token["issuer_id"]})
        logger.info("Accepted invite from %s", token["issuer_id"])
        return {"ok": True, "contact": self.db.get_contact(token["issuer_id"]), "issuer": result.body}

    # --- contacts --------------------------------------------------------

    def list_contacts(self) -> list[dict]:
        return self.db.list_contacts()

    def update_contact(self, node_id: str, **changes) -> dict:
        current = self.db.get_contact(node_id)
        if current is None:
            raise NotFoundError(f"contact {node_id} not found")
        if "auto_reply_policy" in changes and changes["auto_reply_policy"] not in AUTO_REPLY_POLICIES:
            raise ConfigError("auto_reply_policy must be none, ack_only, or ai_allowed")
        if "notify_owner" in changes and changes["notify_owner"] not in NOTIFY_MODES:
            raise ConfigError("notify_owner must be always, urgent_only, digest, or never")
        if "trust_level" in changes and changes["trust_level"] not in TRUST_LEVELS:
            raise ConfigError("trust_level must be trusted, limited, quarantine, or revoked")
        if changes.get("trust_level") == "revoked":
            changes["allow_messages"] = False
            changes["allow_attachments"] = False
            changes["allow_auto_reply"] = False
            changes["revoked_at"] = utcnow_iso()
        updated = self.db.update_contact(node_id, **changes)
        self.db.audit("local", "contact_update", {"node_id": node_id, "changes": changes})
        return updated

    def revoke_contact(self, node_id: str) -> dict:
        updated = self.update_contact(node_id, trust_level="revoked")
        self.db.audit("local", "contact_revoke", {"node_id": node_id})
        logger.info("Revoked contact %s", node_id)
        return updated

    # --- mailbox ---------------------------------------------------------

    def send_message(
        self,
        peer_id: str,
        *,
        body: str = "",
        subject: str | None = None,
        body_format: str = "markdown",
        thread_id: str | None = None,
        in_reply_to: str | None = None,
        data: dict | None = None,
        attachment_paths: list[str | Path] | None = None,
    ) -> dict:
        contact = self._require_live_contact(peer_id, attachments=bool(attachment_paths))
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ConfigError("structured payload must be a JSON object")
        message_id = str(uuid.uuid4())
        if thread_id is None and in_reply_to:
            parent = self.db.get_message(in_reply_to)
            thread_id = parent["thread_id"] if parent and parent.get("thread_id") else in_reply_to
        thread_id = thread_id or message_id
        descriptors = []
        imported = []
        for raw in attachment_paths or []:
            meta = self.attachments.import_outgoing(Path(raw), int(self.config["chunk_size"]))
            imported.append(meta)
            descriptors.append(
                {
                    "id": meta["id"],
                    "filename": meta["filename"],
                    "mime": meta["mime"],
                    "size": meta["size"],
                    "sha256": meta["sha256"],
                    "chunk_size": meta["chunk_size"],
                    "total_chunks": meta["total_chunks"],
                }
            )
            self.db.insert_attachment(
                {
                    "id": meta["id"],
                    "message_id": message_id,
                    "peer_id": peer_id,
                    "direction": "out",
                    "filename": meta["filename"],
                    "mime": meta["mime"],
                    "size": meta["size"],
                    "sha256": meta["sha256"],
                    "chunk_size": meta["chunk_size"],
                    "total_chunks": meta["total_chunks"],
                    "received_chunks": meta["total_chunks"],
                    "path": meta["path"],
                    "complete": True,
                }
            )
        payload = {
            "subject": subject,
            "body": body or "",
            "body_format": body_format,
            "thread_id": thread_id,
            "in_reply_to": in_reply_to,
            "data": data,
            "attachments": descriptors,
        }
        self.db.insert_message(
            {
                "id": message_id,
                "thread_id": thread_id,
                "peer_id": peer_id,
                "direction": "out",
                "subject": subject,
                "body": body or "",
                "body_format": body_format,
                "in_reply_to": in_reply_to,
                "payload_json": json.dumps(data, ensure_ascii=False),
                "status": "queued",
                "processing_state": "replied" if in_reply_to else "sent",
            }
        )
        items = [
            {
                "id": message_id,
                "peer_id": peer_id,
                "kind": "message",
                "payload_json": json.dumps({"payload": payload}, ensure_ascii=False),
            }
        ]
        for meta in imported:
            for chunk in meta["chunks"]:
                chunk_id = str(
                    uuid.uuid5(uuid.NAMESPACE_URL, f"{message_id}:{meta['id']}:{chunk['index']}")
                )
                items.append(
                    {
                        "id": chunk_id,
                        "peer_id": peer_id,
                        "kind": "attachment_chunk",
                        "payload_json": json.dumps(
                            {
                                "attachment_id": meta["id"],
                                "message_id": message_id,
                                "filename": meta["filename"],
                                "mime": meta["mime"],
                                "index": chunk["index"],
                                "total": meta["total_chunks"],
                                "total_size": meta["size"],
                                "sha256": meta["sha256"],
                                "chunk_size": meta["chunk_size"],
                                "chunk_sha256": chunk["sha256"],
                                "chunk_path": chunk["path"],
                            }
                        ),
                    }
                )
        status = self._transmit_items(contact, items)
        logger.info("Message %s to %s status=%s", message_id, peer_id, status)
        message = self.db.get_message(message_id)
        self._publish_chat("message.sent", public_message(message))
        return message

    def request_reply(
        self,
        peer_id: str,
        *,
        body: str,
        subject: str | None = None,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
        data: dict | None = None,
        as_owner: bool = False,
    ) -> dict:
        """Bot reply path. Owner sends bypass the auto-reply flag via ``as_owner``."""
        contact = self._require_contact(peer_id)
        if as_owner:
            message = self.send_message(
                peer_id,
                body=body,
                subject=subject,
                thread_id=thread_id,
                in_reply_to=in_reply_to,
                data=data,
            )
            return {"mode": "sent", "message": message}
        allowed = (
            bool(contact["allow_auto_reply"])
            and bool(contact["allow_messages"])
            and contact["trust_level"] in {"trusted", "limited"}
        )
        if allowed:
            outbound_body = body
            outbound_data = dict(data or {})
            if contact["auto_reply_policy"] == "ack_only":
                outbound_body = ACK_BODY
                outbound_data = {"auto_reply": "ack_only"}
            message = self.send_message(
                peer_id,
                body=outbound_body,
                subject=subject,
                thread_id=thread_id,
                in_reply_to=in_reply_to,
                data=outbound_data,
            )
            if in_reply_to and self.db.get_message(in_reply_to):
                self.db.update_message(in_reply_to, processing_state="replied")
            return {"mode": "sent", "message": message}
        draft_id = "dft_" + uuid.uuid4().hex
        reason = (
            "allow_auto_reply is false"
            if not contact["allow_auto_reply"]
            else "auto_reply_not_permitted"
        )
        self.db.insert_draft(
            {
                "id": draft_id,
                "peer_id": peer_id,
                "thread_id": thread_id,
                "in_reply_to": in_reply_to,
                "subject": subject,
                "body": body,
                "payload_json": json.dumps(data or {}, ensure_ascii=False),
                "state": "awaiting_approval",
                "reason": reason,
            }
        )
        if in_reply_to and self.db.get_message(in_reply_to):
            self.db.update_message(in_reply_to, processing_state="awaiting_approval")
        draft = self.db.get_draft(draft_id)
        self.db.audit("local", "draft_created", {"id": draft_id, "peer_id": peer_id, "reason": reason})
        self.notifier.publish(
            {
                "event": "draft.awaiting_approval",
                "node_id": self.identity.node_id,
                "draft": {
                    "id": draft["id"],
                    "peer_id": draft["peer_id"],
                    "subject": draft.get("subject"),
                    "body": draft.get("body"),
                    "thread_id": draft.get("thread_id"),
                    "in_reply_to": draft.get("in_reply_to"),
                    "reason": draft.get("reason"),
                    "state": draft["state"],
                },
            },
            deliver_hooks=True,
        )
        logger.info("Held reply %s for approval (peer %s)", draft_id, peer_id)
        return {"mode": "draft", "draft": draft}

    def approve_draft(self, draft_id: str) -> dict:
        draft = self.db.get_draft(draft_id)
        if draft is None:
            raise NotFoundError(f"draft {draft_id} not found")
        if draft["state"] != "awaiting_approval":
            raise ConfigError(f"draft {draft_id} is {draft['state']}, not awaiting_approval")
        message = self.send_message(
            draft["peer_id"],
            body=draft.get("body") or "",
            subject=draft.get("subject"),
            thread_id=draft.get("thread_id"),
            in_reply_to=draft.get("in_reply_to"),
            data=draft.get("data") or {},
        )
        if message["status"] == "failed":
            self.db.audit(
                "local",
                "draft_send_failed",
                {"id": draft_id, "error": message.get("last_error")},
            )
            raise AimessError(message.get("last_error") or "send failed")
        state = "approved" if message["status"] == "queued" else "sent"
        self.db.update_draft(draft_id, state=state)
        if draft.get("in_reply_to") and self.db.get_message(draft["in_reply_to"]):
            self.db.update_message(draft["in_reply_to"], processing_state="replied")
        self.db.audit(
            "local",
            "draft_approved",
            {"id": draft_id, "message_id": message["id"], "status": message["status"]},
        )
        return {"draft": self.db.get_draft(draft_id), "message": message}

    def reject_draft(self, draft_id: str) -> dict:
        draft = self.db.get_draft(draft_id)
        if draft is None:
            raise NotFoundError(f"draft {draft_id} not found")
        if draft["state"] != "awaiting_approval":
            raise ConfigError(f"draft {draft_id} is {draft['state']}, not awaiting_approval")
        updated = self.db.update_draft(draft_id, state="rejected")
        self.db.audit("local", "draft_rejected", {"id": draft_id})
        return updated

    def list_drafts(self, state: str | None = None) -> list[dict]:
        return self.db.list_drafts(state)

    def inbox(self, *, unread: bool = False, limit: int = 100) -> list[dict]:
        return self.db.list_inbox(unread=unread, limit=limit)

    def thread(self, thread_id: str) -> list[dict]:
        return self.db.list_thread(thread_id)

    def search(self, text: str, limit: int = 50) -> list[dict]:
        query = fts_query(text)
        if not query:
            return []
        return self.db.search(query, limit=limit)

    def mark_read(self, message_id: str) -> dict:
        message = self.db.get_message(message_id)
        if message is None or message["direction"] != "in":
            raise NotFoundError(f"incoming message {message_id} not found")
        now = utcnow_iso()
        self.db.update_message(message_id, read_at=now, status="read")
        contact = self.db.get_contact(message["peer_id"])
        if contact and contact["trust_level"] != "revoked" and contact.get("endpoint"):
            receipt_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"read:{message_id}"))
            item = {
                "id": receipt_id,
                "peer_id": contact["node_id"],
                "kind": "receipt",
                "payload_json": json.dumps(
                    {"payload": {"of": message_id, "kind": "read", "at": now}}
                ),
            }
            self._attempt_item(contact, item, attempt=0, from_outbox=False)
        self.db.audit("local", "message_read", {"id": message_id})
        updated = self.db.get_message(message_id)
        self._publish_chat("message.status", public_message(updated))
        return updated

    def list_conversations(self) -> list[dict]:
        activity = self.db.peer_activity()
        empty = {"unread": 0, "pending_drafts": 0, "last_message": None, "last_draft": None}
        rows = [
            conversation_summary(contact, activity.get(contact["node_id"], empty))
            for contact in self.db.list_contacts()
        ]
        rows.sort(key=lambda item: item.get("activity_at") or "", reverse=True)
        return rows

    def conversation(self, peer_id: str) -> dict:
        contact = self._require_contact(peer_id)
        messages = self.db.list_peer_messages(peer_id)
        drafts = [
            draft
            for draft in self.db.list_drafts("awaiting_approval")
            if draft["peer_id"] == peer_id
        ]
        unread = sum(
            1 for message in messages if message["direction"] == "in" and not message.get("read_at")
        )
        return {
            "ok": True,
            "peer_id": peer_id,
            "contact": {
                "node_id": contact["node_id"],
                "alias": contact.get("alias"),
                "trust_level": contact["trust_level"],
                "allow_messages": bool(contact["allow_messages"]),
                "allow_attachments": bool(contact["allow_attachments"]),
                "allow_auto_reply": bool(contact["allow_auto_reply"]),
            },
            "unread": unread,
            "messages": merge_timeline(messages, drafts),
        }

    def send_chat(
        self,
        peer_id: str,
        *,
        body: str = "",
        subject: str | None = None,
        as_owner: bool = True,
        attachment_paths: list[str | Path] | None = None,
    ) -> dict:
        """Owner chat send, or the bot path which may hold a draft."""
        paths = [Path(path) for path in (attachment_paths or [])]
        if paths and not as_owner:
            raise ConfigError("attachments require an owner send")
        text = body or ""
        if not text.strip() and not paths:
            raise ConfigError("empty_message")
        anchor_thread, anchor_reply = self._chat_anchor(peer_id)
        if as_owner:
            message = self.send_message(
                peer_id,
                body=text,
                subject=subject,
                thread_id=anchor_thread,
                in_reply_to=anchor_reply,
                attachment_paths=paths,
            )
            return {
                "ok": True,
                "mode": "sent",
                "as_owner": True,
                "held": False,
                "message": public_message(message),
            }
        result = self.request_reply(
            peer_id,
            body=text,
            subject=subject,
            thread_id=anchor_thread,
            in_reply_to=anchor_reply,
        )
        if result["mode"] == "draft":
            return {
                "ok": True,
                "mode": "draft",
                "as_owner": False,
                "held": True,
                "draft": public_draft(result["draft"]),
            }
        return {
            "ok": True,
            "mode": "sent",
            "as_owner": False,
            "held": False,
            "message": public_message(result["message"]),
        }

    def mark_conversation_read(self, peer_id: str) -> dict:
        self._require_contact(peer_id)
        marked = 0
        for message in self.db.list_peer_messages(peer_id):
            if message["direction"] == "in" and not message.get("read_at"):
                self.mark_read(message["id"])
                marked += 1
        return {"ok": True, "peer_id": peer_id, "marked": marked}

    def _chat_anchor(self, peer_id: str) -> tuple[str | None, str | None]:
        messages = self.db.list_peer_messages(peer_id)
        if not messages:
            return None, None
        last = messages[-1]
        return last.get("thread_id"), last.get("id")

    def _publish_chat(self, event: str, message: dict) -> None:
        try:
            self.notifier.publish(
                {
                    "event": event,
                    "node_id": self.identity.node_id,
                    "message": message,
                },
                deliver_hooks=False,
            )
        except Exception:
            logger.exception("Failed to publish %s", event)

    def get_attachment(self, attachment_id: str) -> dict:
        attachment = self.db.get_attachment(attachment_id)
        if attachment is None:
            raise NotFoundError(f"attachment {attachment_id} not found")
        return attachment

    # --- outbox ----------------------------------------------------------

    def flush_outbox(self) -> int:
        """Try every due outbox item. Stops at the first item that is not delivered."""
        if not self._flush_lock.acquire(blocking=False):
            return 0
        delivered = 0
        blocked: set[str] = set()
        try:
            now = utcnow_iso()
            for item in self.db.list_queued():
                peer_id = item["peer_id"]
                if peer_id in blocked:
                    continue
                # An earlier item for this peer is waiting out its backoff.
                # Do not leapfrog it with a later chunk.
                if item["next_attempt_at"] > now:
                    blocked.add(peer_id)
                    continue
                contact = self.db.get_contact(peer_id)
                if contact is None or contact["trust_level"] == "revoked" or not contact.get("endpoint"):
                    self.db.update_outbox(item["id"], status="failed", last_error="peer_unavailable")
                    if item["kind"] == "message":
                        self.db.update_message(item["id"], status="failed", last_error="peer_unavailable")
                    continue
                outcome = self._attempt_item(
                    contact,
                    item,
                    attempt=int(item["attempt_count"]),
                    from_outbox=True,
                )
                if outcome == "delivered":
                    delivered += 1
                    continue
                blocked.add(peer_id)
            return delivered
        finally:
            self._flush_lock.release()

    # --- inbound protocol ------------------------------------------------

    def handle_envelope(self, envelope: dict) -> dict:
        if not isinstance(envelope, dict):
            raise ProtocolError("malformed_envelope", 400)
        try:
            sign_public = verify_envelope_signature(envelope)
        except ProtocolError:
            self.db.audit(
                "system",
                "spam_reject",
                {"reason": "bad_signature", "from": envelope.get("from")},
            )
            raise
        if envelope.get("v") != 1:
            raise ProtocolError("unsupported_version", 400)
        if envelope.get("to") != self.identity.node_id:
            raise ProtocolError("wrong_recipient", 400)
        message_type = envelope.get("type")
        sender = envelope.get("from")
        if not isinstance(sender, str) or not sender:
            raise ProtocolError("malformed_envelope", 400)

        if message_type == "invite_redeem":
            return self._handle_invite_redeem(envelope, sign_public)

        contact = self.db.get_contact(sender)
        if contact is None:
            self._reject(sender, "unknown_peer")
        if contact["trust_level"] == "revoked":
            self._reject(sender, "revoked")
        if b64d(contact["sign_public"]) != sign_public:
            self._reject(sender, "key_mismatch")
        if derive_node_id(sign_public, b64d(contact["enc_public"])) != sender:
            self._reject(sender, "identity_mismatch")
        if message_type != "receipt" and not contact["allow_messages"]:
            self._reject(sender, "messages_not_allowed")

        if self.db.is_seen(_seen_key(sender, envelope["id"])):
            return {"ok": True, "status": "delivered", "id": envelope["id"], "duplicate": True}

        payload = decrypt_payload(self.identity, envelope)
        if message_type == "message":
            return self._ingest_message(contact, envelope, payload)
        if message_type == "attachment_chunk":
            return self._ingest_chunk(contact, envelope, payload)
        if message_type == "receipt":
            return self._ingest_receipt(contact, envelope, payload)
        raise ProtocolError("unknown_type", 400)

    def _reject(self, sender: str | None, reason: str) -> None:
        self.db.audit("system", "spam_reject", {"from": sender, "reason": reason})
        logger.info("Rejected envelope from %s reason=%s", sender, reason)
        raise ProtocolError(reason, 403)

    def _handle_invite_redeem(self, envelope: dict, sign_public: bytes) -> dict:
        payload = decrypt_payload(self.identity, envelope)
        token = payload.get("invite")
        card = payload.get("card")
        if not isinstance(token, dict) or not isinstance(card, dict):
            raise ProtocolError("malformed_invite", 400)
        verify_invite_token(token)
        if token.get("issuer_id") != self.identity.node_id:
            raise ProtocolError("invite_not_for_us", 403)
        if b64d(token["issuer_sign_pub"]) != self.identity.sign_public:
            raise ProtocolError("invite_key_mismatch", 403)
        stored = self.db.get_invite(token["invite_id"])
        if stored is None or stored["revoked"]:
            self.db.audit("system", "invite_reject", {"reason": "invite_invalid"})
            raise ProtocolError("invite_invalid", 403)
        if canonical(_unsigned(token)) != canonical(_unsigned(stored["token"])):
            raise ProtocolError("invite_mismatch", 403)
        _check_expiry(stored.get("expires_at"), "invite_expired")
        try:
            card_sign = b64d(card["sign_public"])
            card_enc = b64d(card["enc_public"])
        except Exception as exc:
            raise ProtocolError("malformed_invite", 400) from exc
        if card_sign != sign_public:
            raise ProtocolError("key_mismatch", 403)
        if derive_node_id(card_sign, card_enc) != card.get("node_id"):
            raise ProtocolError("identity_mismatch", 403)
        if card.get("node_id") != envelope.get("from"):
            raise ProtocolError("identity_mismatch", 403)
        if card["node_id"] == self.identity.node_id:
            raise ProtocolError("cannot_redeem_own_invite", 400)
        if self.db.is_seen(_seen_key(card["node_id"], envelope["id"])):
            return {
                "ok": True,
                "status": "accepted",
                "duplicate": True,
                "card": self.identity.public_card(self.config["public_endpoint"]),
            }
        outcome = self.db.try_redeem(token["invite_id"], card["node_id"])
        if outcome == "exhausted":
            self.db.audit("system", "invite_reject", {"reason": "invite_exhausted"})
            raise ProtocolError("invite_exhausted", 403)
        if outcome in {"missing", "revoked"}:
            raise ProtocolError("invite_invalid", 403)
        perms = token.get("permissions") or _default_permissions()
        self.db.upsert_contact(
            {
                "node_id": card["node_id"],
                "sign_public": card["sign_public"],
                "enc_public": card["enc_public"],
                "endpoint": card.get("endpoint"),
                "allow_messages": bool(perms.get("allow_messages", True)),
                "allow_attachments": bool(perms.get("allow_attachments", True)),
                "allow_auto_reply": bool(perms.get("allow_auto_reply", False)),
                "auto_reply_policy": perms.get("auto_reply_policy", "none"),
                "notify_owner": perms.get("notify_owner", "always"),
                "trust_level": perms.get("trust_level", "limited"),
            }
        )
        self.db.mark_seen(_seen_key(card["node_id"], envelope["id"]), "invite_redeem")
        self.db.audit(
            "local",
            "invite_redeem",
            {"invite_id": token["invite_id"], "redeemer_id": card["node_id"], "outcome": outcome},
        )
        logger.info("Redeemed invite %s for %s (%s)", token["invite_id"], card["node_id"], outcome)
        return {
            "ok": True,
            "status": "accepted",
            "card": self.identity.public_card(self.config["public_endpoint"]),
        }

    def _ingest_message(self, contact: dict, envelope: dict, payload: dict) -> dict:
        attachments = payload.get("attachments") or []
        if not isinstance(attachments, list):
            raise ProtocolError("malformed_payload", 400)
        if attachments and not contact["allow_attachments"]:
            self._reject(contact["node_id"], "attachments_not_allowed")
        data = payload.get("data") or {}
        if not isinstance(data, dict):
            raise ProtocolError("malformed_payload", 400)
        for descriptor in attachments:
            if not isinstance(descriptor, dict) or "id" not in descriptor or "sha256" not in descriptor:
                raise ProtocolError("malformed_attachment", 400)
        filenames = [
            str(item.get("filename") or "")
            for item in attachments
            if isinstance(item, dict)
        ]
        classification = classify_message(
            subject=payload.get("subject"),
            body=payload.get("body"),
            data=data,
            filenames=filenames,
        )
        state = _initial_state(contact, classification)
        now = utcnow_iso()
        try:
            self.db.insert_message(
                {
                    "id": envelope["id"],
                    "thread_id": payload.get("thread_id") or envelope["id"],
                    "peer_id": contact["node_id"],
                    "direction": "in",
                    "subject": payload.get("subject"),
                    "body": payload.get("body") or "",
                    "body_format": payload.get("body_format") or "plain",
                    "in_reply_to": payload.get("in_reply_to"),
                    "payload_json": json.dumps(data, ensure_ascii=False),
                    "status": "delivered",
                    "processing_state": state,
                    "category": classification.category,
                    "priority": classification.priority,
                    "summary": classification.summary,
                    "suggested_action": classification.suggested_action,
                    "safety_flags_json": json.dumps(classification.safety_flags),
                    "created_at": now,
                    "delivered_at": now,
                }
            )
        except sqlite3.IntegrityError:
            return {"ok": True, "status": "delivered", "id": envelope["id"], "duplicate": True}
        for descriptor in attachments:
            self._ensure_attachment_placeholder(contact, envelope["id"], descriptor)
        self.db.mark_seen(_seen_key(contact["node_id"], envelope["id"]), "message")
        self.db.audit(
            "peer:" + contact["node_id"],
            "message_receive",
            {
                "id": envelope["id"],
                "category": classification.category,
                "priority": classification.priority,
                "state": state,
            },
        )
        notify = should_notify(contact, classification.as_dict())
        event = {
            "event": "message.received",
            "node_id": self.identity.node_id,
            "message": {
                "id": envelope["id"],
                "peer_id": contact["node_id"],
                "subject": payload.get("subject"),
                "body": payload.get("body") or "",
                "summary": classification.summary,
                "category": classification.category,
                "priority": classification.priority,
                "suggested_action": classification.suggested_action,
                "safety": classification.safety_flags,
                "thread_id": payload.get("thread_id") or envelope["id"],
                "has_attachments": bool(attachments),
                "data": data,
                "processing_state": state,
            },
        }
        try:
            self.notifier.publish(event, deliver_hooks=notify)
        except Exception:
            logger.exception("Owner notification failed for %s", envelope["id"])
        if notify and state == "classified":
            self.db.update_message(envelope["id"], processing_state="owner_notified")
        receipt = self._make_receipt(contact, envelope["id"], "delivered")
        response = {"ok": True, "status": "delivered", "id": envelope["id"]}
        if receipt is not None:
            response["receipt"] = receipt
        return response

    def _ingest_chunk(self, contact: dict, envelope: dict, payload: dict) -> dict:
        if not contact["allow_attachments"]:
            self._reject(contact["node_id"], "attachments_not_allowed")
        required = (
            "attachment_id",
            "message_id",
            "filename",
            "index",
            "total",
            "sha256",
            "chunk_sha256",
            "data_b64",
        )
        if any(field not in payload for field in required):
            raise ProtocolError("malformed_chunk", 400)
        try:
            data = b64d(payload["data_b64"])
            index = int(payload["index"])
            total = int(payload["total"])
        except Exception as exc:
            raise ProtocolError("malformed_chunk", 400) from exc
        if len(data) > int(self.config["max_chunk_bytes"]):
            raise ProtocolError("chunk_too_large", 400)
        if sha256_bytes(data) != payload["chunk_sha256"]:
            raise ProtocolError("chunk_hash_mismatch", 400)
        if total < 1 or index < 0 or index >= total:
            raise ProtocolError("bad_chunk_index", 400)
        attachment = self.db.get_attachment(payload["attachment_id"])
        if attachment is None:
            self.db.insert_attachment(
                {
                    "id": payload["attachment_id"],
                    "message_id": payload["message_id"],
                    "peer_id": contact["node_id"],
                    "direction": "in",
                    "filename": safe_filename(str(payload["filename"])),
                    "mime": payload.get("mime"),
                    "size": payload.get("total_size"),
                    "sha256": payload["sha256"],
                    "chunk_size": payload.get("chunk_size"),
                    "total_chunks": total,
                    "complete": False,
                }
            )
        elif attachment["sha256"] != payload["sha256"]:
            raise ProtocolError("attachment_hash_mismatch", 400)
        path = self.attachments.write_incoming_chunk(payload["attachment_id"], index, data)
        outcome = self.db.record_chunk(
            payload["attachment_id"], index, payload["chunk_sha256"], str(path)
        )
        if outcome == "conflict":
            raise ProtocolError("chunk_conflict", 409)
        self._maybe_assemble(payload["attachment_id"])
        self.db.mark_seen(_seen_key(contact["node_id"], envelope["id"]), "attachment_chunk")
        return {"ok": True, "status": "delivered", "id": envelope["id"]}

    def _ingest_receipt(self, contact: dict, envelope: dict, payload: dict) -> dict:
        message_id = payload.get("of")
        kind = payload.get("kind")
        if kind not in {"delivered", "read"} or not isinstance(message_id, str):
            raise ProtocolError("malformed_receipt", 400)
        message = self.db.get_message(message_id)
        if message and message["direction"] == "out" and message["peer_id"] == contact["node_id"]:
            fields = {}
            stamp = payload.get("at") or utcnow_iso()
            if kind == "delivered" and message["status"] in {"queued", "sent", "delivered"}:
                fields["status"] = "delivered"
                fields["delivered_at"] = stamp
            if kind == "read":
                fields["status"] = "read"
                fields["read_at"] = stamp
                if not message.get("delivered_at"):
                    fields["delivered_at"] = stamp
            if fields:
                updated = self.db.update_message(message_id, **fields)
                if updated:
                    self._publish_chat("message.status", public_message(updated))
        self.db.insert_receipt(
            {
                "id": envelope["id"],
                "message_id": message_id,
                "peer_id": contact["node_id"],
                "kind": kind,
            }
        )
        self.db.mark_seen(_seen_key(contact["node_id"], envelope["id"]), "receipt")
        self.db.audit(
            "peer:" + contact["node_id"],
            "receipt",
            {"id": envelope["id"], "of": message_id, "kind": kind},
        )
        return {"ok": True, "status": "delivered", "id": envelope["id"]}

    def _ensure_attachment_placeholder(self, contact: dict, message_id: str, descriptor: dict) -> None:
        if not isinstance(descriptor, dict) or "id" not in descriptor or "sha256" not in descriptor:
            raise ProtocolError("malformed_attachment", 400)
        existing = self.db.get_attachment(descriptor["id"])
        if existing is not None:
            self.db.update_attachment(descriptor["id"], message_id=message_id)
            return
        total = int(descriptor.get("total_chunks") or 0)
        self.db.insert_attachment(
            {
                "id": descriptor["id"],
                "message_id": message_id,
                "peer_id": contact["node_id"],
                "direction": "in",
                "filename": safe_filename(str(descriptor.get("filename") or "attachment.bin")),
                "mime": descriptor.get("mime"),
                "size": descriptor.get("size"),
                "sha256": descriptor["sha256"],
                "chunk_size": descriptor.get("chunk_size"),
                "total_chunks": total,
                "complete": False,
            }
        )

    def _maybe_assemble(self, attachment_id: str) -> None:
        attachment = self.db.get_attachment(attachment_id)
        if attachment is None or attachment["complete"]:
            return
        total = int(attachment["total_chunks"] or 0)
        if total < 1 or self.db.chunk_count(attachment_id) < total:
            return
        path, digest = self.attachments.assemble(
            attachment_id,
            attachment["filename"],
            total,
            attachment["sha256"],
        )
        if digest != attachment["sha256"]:
            self.db.update_attachment(
                attachment_id, complete=False, error="sha256_mismatch", path=str(path)
            )
            self.db.audit(
                "system",
                "attachment_hash_mismatch",
                {"id": attachment_id, "expected": attachment["sha256"], "actual": digest},
            )
            logger.warning("Attachment %s failed SHA-256 verification", attachment_id)
            return
        self.db.update_attachment(
            attachment_id,
            complete=True,
            path=str(path),
            error=None,
            received_chunks=total,
        )
        self.db.audit("system", "attachment_complete", {"id": attachment_id, "sha256": digest})
        logger.info("Attachment %s stored and verified", attachment_id)
        self._publish_chat(
            "attachment.ready",
            {
                "id": attachment.get("message_id"),
                "peer_id": attachment.get("peer_id"),
                "attachment_id": attachment_id,
                "filename": attachment.get("filename"),
                "complete": True,
            },
        )

    def _make_receipt(self, contact: dict, message_id: str, kind: str) -> dict | None:
        try:
            return seal(
                self.identity,
                contact["node_id"],
                b64d(contact["enc_public"]),
                "receipt",
                {"of": message_id, "kind": kind, "at": utcnow_iso()},
            )
        except Exception:
            logger.exception("Failed to seal a %s receipt for %s", kind, message_id)
            return None

    # --- delivery --------------------------------------------------------

    def _transmit_items(self, contact: dict, items: list[dict]) -> str:
        for index, item in enumerate(items):
            outcome = self._attempt_item(contact, item, attempt=0, from_outbox=False)
            if outcome == "delivered":
                continue
            if outcome == "queued":
                for pending in items[index + 1 :]:
                    self._schedule_retry(pending, attempt=0, error="waiting_for_previous")
                return "queued"
            return "failed"
        return "delivered"

    def _attempt_item(self, contact: dict, item: dict, *, attempt: int, from_outbox: bool) -> str:
        try:
            envelope = self._seal_outbox_item(contact, item)
            result = self._deliver(contact["endpoint"], envelope)
        except TemporaryError as exc:
            self._schedule_retry(item, attempt=attempt + 1, error=str(exc))
            return "queued"
        except PermanentError as exc:
            self._fail_item(item, str(exc))
            return "failed"
        if from_outbox or self.db.get_outbox(item["id"]):
            self.db.update_outbox(item["id"], status="delivered", last_error=None)
        if item["kind"] == "message":
            body = result.body if isinstance(getattr(result, "body", None), dict) else {}
            confirmed = body.get("status") == "delivered" or bool(body.get("receipt"))
            fields = {
                "status": "delivered" if confirmed else "sent",
                "last_error": None,
                "attempt_count": attempt,
            }
            if confirmed:
                fields["delivered_at"] = utcnow_iso()
            self.db.update_message(item["id"], **fields)
        return "delivered"

    def _schedule_retry(self, item: dict, *, attempt: int, error: str) -> None:
        max_attempts = int(self.config["max_attempts"])
        if attempt >= max_attempts:
            self._fail_item(item, error or "max_attempts")
            return
        delay = compute_backoff_seconds(
            max(attempt, 1),
            float(self.config["retry_base_seconds"]),
            float(self.config["retry_max_seconds"]),
        )
        # attempt 0 means "not yet tried" (queued behind a failed sibling).
        if attempt == 0:
            delay = 0
        next_at = (utcnow() + timedelta(seconds=delay)).isoformat()
        self.db.enqueue(
            {
                "id": item["id"],
                "peer_id": item["peer_id"],
                "kind": item["kind"],
                "payload_json": item["payload_json"],
                "attempt_count": attempt,
                "next_attempt_at": next_at,
                "last_error": error,
            }
        )
        if item["kind"] == "message":
            self.db.update_message(
                item["id"],
                status="queued",
                attempt_count=attempt,
                next_attempt_at=next_at,
                last_error=error,
            )
        self.db.audit(
            "local",
            "message_queue",
            {"id": item["id"], "kind": item["kind"], "attempt": attempt, "error": error},
        )

    def _fail_item(self, item: dict, error: str) -> None:
        if self.db.get_outbox(item["id"]):
            self.db.update_outbox(item["id"], status="failed", last_error=error)
        elif item["kind"] != "message":
            self.db.enqueue(
                {
                    "id": item["id"],
                    "peer_id": item["peer_id"],
                    "kind": item["kind"],
                    "payload_json": item["payload_json"],
                    "attempt_count": int(self.config["max_attempts"]),
                    "next_attempt_at": utcnow_iso(),
                    "last_error": error,
                }
            )
            self.db.update_outbox(item["id"], status="failed", last_error=error)
        if item["kind"] == "message":
            self.db.update_message(item["id"], status="failed", last_error=error)
        self.db.audit("local", "message_failed", {"id": item["id"], "error": error})

    def _seal_outbox_item(self, contact: dict, item: dict) -> dict:
        meta = json.loads(item["payload_json"])
        recipient_pub = b64d(contact["enc_public"])
        peer_id = contact["node_id"]
        if item["kind"] == "message":
            return seal(
                self.identity,
                peer_id,
                recipient_pub,
                "message",
                meta["payload"],
                msg_id=item["id"],
            )
        if item["kind"] == "attachment_chunk":
            data = Path(meta["chunk_path"]).read_bytes()
            if len(data) > int(self.config["max_chunk_bytes"]):
                raise PermanentError("chunk_too_large")
            payload = {
                "attachment_id": meta["attachment_id"],
                "message_id": meta["message_id"],
                "filename": meta["filename"],
                "mime": meta["mime"],
                "index": meta["index"],
                "total": meta["total"],
                "total_size": meta["total_size"],
                "sha256": meta["sha256"],
                "chunk_size": meta["chunk_size"],
                "chunk_sha256": meta["chunk_sha256"],
                "data_b64": b64e(data),
            }
            return seal(
                self.identity,
                peer_id,
                recipient_pub,
                "attachment_chunk",
                payload,
                msg_id=item["id"],
            )
        if item["kind"] == "receipt":
            return seal(
                self.identity,
                peer_id,
                recipient_pub,
                "receipt",
                meta["payload"],
                msg_id=item["id"],
            )
        raise PermanentError(f"unknown outbox kind {item['kind']}")

    def _deliver(self, endpoint: str, envelope: dict):
        try:
            result = self.transport.deliver(endpoint, envelope)
        except httpx.TimeoutException as exc:
            raise TemporaryError(f"timeout: {exc}") from exc
        except httpx.TransportError as exc:
            raise TemporaryError(f"unreachable: {exc}") from exc
        code = result.status_code
        if code == 429 or code >= 500:
            raise TemporaryError(result.body.get("error") or f"http_{code}")
        if code >= 400:
            raise PermanentError(result.body.get("error") or f"http_{code}")
        return result

    def _require_contact(self, peer_id: str) -> dict:
        contact = self.db.get_contact(peer_id)
        if contact is None:
            raise NotFoundError(f"contact {peer_id} not found")
        return contact

    def _require_live_contact(self, peer_id: str, *, attachments: bool) -> dict:
        contact = self._require_contact(peer_id)
        if contact["trust_level"] == "revoked" or not contact["allow_messages"]:
            raise ProtocolError("messages_not_allowed", 403)
        if attachments and not contact["allow_attachments"]:
            raise ProtocolError("attachments_not_allowed", 403)
        if not contact.get("endpoint"):
            raise ConfigError(f"contact {peer_id} has no endpoint")
        return contact


def _seen_key(sender: str, envelope_id: str) -> str:
    return f"{sender}|{envelope_id}"


def _unsigned(token: dict) -> dict:
    return {key: value for key, value in token.items() if key != "sig"}


def _default_permissions() -> dict:
    return {
        "allow_messages": True,
        "allow_attachments": True,
        "allow_auto_reply": False,
        "auto_reply_policy": "none",
        "notify_owner": "always",
        "trust_level": "limited",
    }


def _validate_permission_values(perms: dict) -> None:
    if perms.get("auto_reply_policy") not in AUTO_REPLY_POLICIES:
        raise ConfigError("auto_reply_policy must be none, ack_only, or ai_allowed")
    if perms.get("notify_owner") not in NOTIFY_MODES:
        raise ConfigError("notify_owner must be always, urgent_only, digest, or never")
    if perms.get("trust_level") not in TRUST_LEVELS:
        raise ConfigError("trust_level must be trusted, limited, quarantine, or revoked")


def _check_expiry(expires_at: str | None, reason: str) -> None:
    if expires_at and parse_iso(expires_at) <= utcnow():
        raise ProtocolError(reason, 403)


def parse_invite_uri(uri: str) -> dict:
    if not isinstance(uri, str) or not uri.startswith(INVITE_PREFIX):
        raise ProtocolError("bad_invite_uri", 400)
    try:
        token = json.loads(b64d(uri[len(INVITE_PREFIX) :]).decode("utf-8"))
    except Exception as exc:
        raise ProtocolError("bad_invite_uri", 400) from exc
    if not isinstance(token, dict):
        raise ProtocolError("bad_invite_uri", 400)
    verify_invite_token(token)
    return token


def verify_invite_token(token: dict) -> None:
    try:
        signature = b64d(token["sig"])
        sign_public = b64d(token["issuer_sign_pub"])
        enc_public = b64d(token["issuer_enc_pub"])
        verify_bytes(sign_public, signature, canonical(_unsigned(token)))
    except ProtocolError:
        raise
    except Exception as exc:
        raise ProtocolError("bad_invite_signature", 403) from exc
    if derive_node_id(sign_public, enc_public) != token.get("issuer_id"):
        raise ProtocolError("invite_identity_mismatch", 400)


def _initial_state(contact: dict, classification) -> str:
    if contact["trust_level"] == "quarantine" or classification.suggested_action == "quarantine":
        return "quarantined"
    if classification.suggested_action == "archive":
        return "archived"
    return "classified"


def _backup_node_data(home: Path) -> None:
    backup = home / ("backup-" + utcnow().strftime("%Y%m%dT%H%M%S"))
    backup.mkdir()
    for name in DATA_FILES:
        source = home / name
        if source.exists():
            source.rename(backup / name)
    for name in ("attachments", "branding", "uploads"):
        directory = home / name
        if directory.exists():
            directory.rename(backup / name)
