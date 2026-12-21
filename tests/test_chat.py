"""Loopback live chat: conversations, send, attachments, read receipts."""

from __future__ import annotations

import struct
import zlib

import httpx
from fastapi.testclient import TestClient

from aimessbot.node import Node
from aimessbot.server import create_app


def _png() -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
    )


def test_chat_requires_loopback(tmp_path):
    node = Node.initialize(tmp_path / "node", endpoint="http://127.0.0.1:9")
    app = create_app(node)
    with TestClient(app, client=("10.1.1.8", 50000)) as client:
        listing = client.get("/api/chat/conversations")
        assert listing.status_code == 403
        assert listing.json()["error"] == "local_only"
        peer = "am_" + "ab" * 16
        assert client.get(f"/api/chat/conversations/{peer}").status_code == 403
        denied = client.post(
            f"/api/chat/conversations/{peer}/messages",
            json={"body": "hello", "as_owner": True},
        )
        assert denied.status_code == 403
        assert client.post(f"/api/chat/conversations/{peer}/read").status_code == 403
        assert client.get("/v1/events").status_code == 403


def test_chat_send_attachment_and_read(running_pair):
    alice, bob = running_pair
    alice_url = alice.config["public_endpoint"]
    bob_url = bob.config["public_endpoint"]
    bob_id = bob.identity.node_id
    alice_id = alice.identity.node_id

    listing = httpx.get(f"{alice_url}/api/chat/conversations", timeout=5)
    assert listing.status_code == 200
    conversations = listing.json()["conversations"]
    assert conversations[0]["peer_id"] == bob_id
    assert conversations[0]["trust_level"] == "limited"
    assert conversations[0]["unread"] == 0
    assert "sign_public" not in conversations[0]

    sent = httpx.post(
        f"{alice_url}/api/chat/conversations/{bob_id}/messages",
        json={"body": "Hello from the dashboard", "as_owner": True},
        timeout=5,
    )
    assert sent.status_code == 200
    payload = sent.json()
    assert payload["mode"] == "sent"
    assert payload["as_owner"] is True
    assert payload["held"] is False
    assert payload["message"]["status"] == "delivered"
    assert payload["message"]["body"] == "Hello from the dashboard"
    assert "path" not in payload["message"]

    history = httpx.get(f"{bob_url}/api/chat/conversations/{alice_id}", timeout=5)
    assert history.status_code == 200
    incoming = history.json()
    assert incoming["unread"] == 1
    assert incoming["messages"][0]["direction"] == "in"
    assert incoming["messages"][0]["body"] == "Hello from the dashboard"
    assert incoming["messages"][0]["category"]

    attached = httpx.post(
        f"{alice_url}/api/chat/conversations/{bob_id}/messages",
        data={"body": "File for you", "as_owner": "true"},
        files={"file": ("notes.txt", b"quarterly attachment bytes", "text/plain")},
        timeout=10,
    )
    assert attached.status_code == 200
    message = attached.json()["message"]
    assert message["status"] == "delivered"
    assert message["attachments"]
    assert "path" not in message["attachments"][0]
    assert message["attachments"][0]["filename"] == "notes.txt"

    bob_history = httpx.get(f"{bob_url}/api/chat/conversations/{alice_id}", timeout=5).json()
    found = [item for item in bob_history["messages"] if item["body"] == "File for you"]
    assert len(found) == 1
    attachment = found[0]["attachments"][0]
    assert attachment["complete"] is True
    assert "path" not in attachment
    download = httpx.get(
        f"{bob_url}/api/attachments/{attachment['id']}/download",
        timeout=5,
    )
    assert download.status_code == 200
    assert download.content == b"quarterly attachment bytes"
    assert "attachment" in download.headers["content-disposition"].lower()
    assert download.headers["x-content-type-options"] == "nosniff"

    picture = httpx.post(
        f"{alice_url}/api/chat/conversations/{bob_id}/messages",
        data={"body": "A picture", "as_owner": "true"},
        files={"file": ("dot.png", _png(), "image/png")},
        timeout=10,
    )
    assert picture.status_code == 200
    bob_history = httpx.get(f"{bob_url}/api/chat/conversations/{alice_id}", timeout=5).json()
    image = [item for item in bob_history["messages"] if item["body"] == "A picture"][0]
    image_id = image["attachments"][0]["id"]
    preview = httpx.get(f"{bob_url}/api/attachments/{image_id}/preview", timeout=5)
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("image/png")
    assert preview.headers["x-content-type-options"] == "nosniff"
    assert preview.content.startswith(b"\x89PNG")

    text_preview = httpx.get(
        f"{bob_url}/api/attachments/{attachment['id']}/preview",
        timeout=5,
    )
    assert text_preview.status_code == 415

    bob_list = httpx.get(f"{bob_url}/api/chat/conversations", timeout=5).json()["conversations"]
    assert bob_list[0]["peer_id"] == alice_id
    assert bob_list[0]["unread"] == 3
    assert "A picture" in bob_list[0]["preview"]

    marked = httpx.post(f"{bob_url}/api/chat/conversations/{alice_id}/read", timeout=5)
    assert marked.status_code == 200
    assert marked.json()["marked"] == 3
    reread = httpx.get(f"{bob_url}/api/chat/conversations", timeout=5).json()["conversations"]
    assert reread[0]["unread"] == 0
    alice_history = httpx.get(f"{alice_url}/api/chat/conversations/{bob_id}", timeout=5).json()
    statuses = {item["body"]: item["status"] for item in alice_history["messages"]}
    assert statuses["Hello from the dashboard"] == "read"
    assert statuses["File for you"] == "read"
    assert statuses["A picture"] == "read"


def test_chat_holds_bot_reply_as_draft(running_pair):
    alice, bob = running_pair
    alice_url = alice.config["public_endpoint"]
    bob_id = bob.identity.node_id
    denied = httpx.post(
        f"{alice_url}/api/chat/conversations/{bob_id}/messages",
        data={"body": "bot draft", "as_owner": "false"},
        files={"file": ("x.txt", b"nope", "text/plain")},
        timeout=5,
    )
    assert denied.status_code == 400
    held = httpx.post(
        f"{alice_url}/api/chat/conversations/{bob_id}/messages",
        json={"body": "Please approve this reply", "as_owner": False},
        timeout=5,
    )
    assert held.status_code == 200
    body = held.json()
    assert body["mode"] == "draft"
    assert body["held"] is True
    assert body["as_owner"] is False
    history = httpx.get(f"{alice_url}/api/chat/conversations/{bob_id}", timeout=5).json()
    drafts = [item for item in history["messages"] if item["kind"] == "draft"]
    assert drafts
    assert drafts[-1]["body"] == "Please approve this reply"
    assert drafts[-1]["state"] == "awaiting_approval"
    bob_inbox = httpx.get(f"{bob.config['public_endpoint']}/api/inbox", timeout=5).json()
    assert bob_inbox["messages"] == []


def test_chat_rejects_empty_and_unknown_peer(tmp_path):
    node = Node.initialize(tmp_path / "node", endpoint="http://127.0.0.1:9")
    peer = "am_" + "cd" * 16
    app = create_app(node)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        empty = client.post(
            f"/api/chat/conversations/{node.identity.node_id}/messages",
            json={"body": "   ", "as_owner": True},
        )
        assert empty.status_code == 400
        assert empty.json()["error"] == "empty_message"
        missing = client.post(
            f"/api/chat/conversations/{peer}/messages",
            json={"body": "hi", "as_owner": True},
        )
        assert missing.status_code == 404
        assert client.get("/api/chat/conversations").json()["conversations"] == []
