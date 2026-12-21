"""Shapes mailbox rows into the loopback chat view. No network and no HTML."""

from __future__ import annotations


def clip_text(value: str | None, limit: int = 80) -> str:
    flat = " ".join((value or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 3].rstrip() + "..."


def public_attachment(attachment: dict) -> dict:
    """Attachment metadata safe to hand to the browser. Omits filesystem paths."""
    return {
        "id": attachment.get("id"),
        "filename": attachment.get("filename") or "attachment",
        "mime": attachment.get("mime") or "application/octet-stream",
        "size": attachment.get("size"),
        "sha256": attachment.get("sha256"),
        "complete": bool(attachment.get("complete")),
        "direction": attachment.get("direction"),
    }


def public_message(message: dict) -> dict:
    attachments = [public_attachment(item) for item in message.get("attachments") or []]
    return {
        "kind": "message",
        "id": message.get("id"),
        "peer_id": message.get("peer_id"),
        "direction": message.get("direction"),
        "subject": message.get("subject"),
        "body": message.get("body") or "",
        "created_at": message.get("created_at"),
        "status": message.get("status"),
        "category": message.get("category"),
        "priority": message.get("priority"),
        "thread_id": message.get("thread_id"),
        "safety_flags": message.get("safety_flags") or {},
        "attachments": attachments,
    }


def public_draft(draft: dict) -> dict:
    return {
        "kind": "draft",
        "id": draft.get("id"),
        "peer_id": draft.get("peer_id"),
        "direction": "out",
        "subject": draft.get("subject"),
        "body": draft.get("body") or "",
        "created_at": draft.get("created_at"),
        "status": "draft",
        "state": draft.get("state"),
        "reason": draft.get("reason"),
        "category": None,
        "priority": None,
        "thread_id": draft.get("thread_id"),
        "safety_flags": {},
        "attachments": [],
    }


def message_preview(message: dict | None) -> str:
    if not message:
        return ""
    body = clip_text(message.get("body"))
    if body:
        return body
    subject = clip_text(message.get("subject"))
    if subject:
        return subject
    return "Attachment"


def conversation_summary(contact: dict, activity: dict) -> dict:
    last_message = activity.get("last_message")
    last_draft = activity.get("last_draft")
    message_at = (last_message or {}).get("created_at") or ""
    draft_at = (last_draft or {}).get("created_at") or ""
    draft_is_latest = bool(last_draft) and draft_at >= message_at
    if draft_is_latest:
        preview = clip_text(last_draft.get("body") or last_draft.get("subject"))
        preview = f"Draft: {preview}" if preview else "Draft"
        activity_at = draft_at
        last_status = "draft"
        last_direction = "out"
    elif last_message:
        preview = message_preview(last_message)
        activity_at = message_at
        last_status = last_message.get("status")
        last_direction = last_message.get("direction")
    else:
        preview = ""
        activity_at = ""
        last_status = None
        last_direction = None
    alias = (contact.get("alias") or "").strip()
    return {
        "peer_id": contact["node_id"],
        "label": alias or contact["node_id"],
        "alias": alias or None,
        "trust_level": contact.get("trust_level"),
        "allow_messages": bool(contact.get("allow_messages")),
        "allow_attachments": bool(contact.get("allow_attachments")),
        "allow_auto_reply": bool(contact.get("allow_auto_reply")),
        "unread": int(activity.get("unread") or 0),
        "pending_drafts": int(activity.get("pending_drafts") or 0),
        "preview": preview,
        "activity_at": activity_at or None,
        "last_status": last_status,
        "last_direction": last_direction,
    }


def merge_timeline(messages: list[dict], drafts: list[dict]) -> list[dict]:
    items = [(message.get("created_at") or "", 1, public_message(message)) for message in messages]
    items.extend((draft.get("created_at") or "", 0, public_draft(draft)) for draft in drafts)
    items.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in items]
