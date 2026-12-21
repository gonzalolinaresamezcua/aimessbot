"""Two-node delivery: threads, JSON payloads, chunked attachments, hooks, search."""

from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def test_full_peer_exchange(running_pair, tmp_path):
    alice, bob = running_pair
    events = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            events.append(json.loads(self.rfile.read(length).decode("utf-8")))
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bob.config["webhook_url"] = f"http://{host}:{port}/hook"
    bob.save_config()
    try:
        blob = tmp_path / "report.bin"
        raw = b"A" * 1000 + b"B" * 1000 + b"C" * 500
        blob.write_bytes(raw)
        expected = hashlib.sha256(raw).hexdigest()
        first = alice.send_message(
            bob.identity.node_id,
            subject="Production is down",
            body="This is urgent. Please review the attached quarterly notes ASAP.",
            data={"ticket": 42, "kind": "status", "nested": {"ok": True}},
            attachment_paths=[blob],
        )
        assert first["status"] == "delivered"
        second = alice.send_message(
            bob.identity.node_id,
            subject="Re: Production is down",
            body="Second note in the thread.",
            thread_id=first["thread_id"],
            in_reply_to=first["id"],
        )
        assert second["thread_id"] == first["thread_id"]
        assert second["status"] == "delivered"

        inbox = {item["id"]: item for item in bob.inbox()}
        assert set(inbox) == {first["id"], second["id"]}
        urgent = inbox[first["id"]]
        assert urgent["category"] == "urgent"
        assert urgent["priority"] == "critical"
        assert urgent["suggested_action"] == "notify_now"
        assert urgent["processing_state"] == "owner_notified"
        assert urgent["safety_flags"]["untrusted_content"] is True
        assert urgent["data"]["ticket"] == 42
        assert urgent["data"]["nested"]["ok"] is True
        assert len(urgent["attachments"]) == 1
        attachment = urgent["attachments"][0]
        assert attachment["complete"] is True
        assert attachment["sha256"] == expected
        assert attachment["total_chunks"] == 3
        assert hashlib.sha256(Path(attachment["path"]).read_bytes()).hexdigest() == expected
        assert not str(attachment["path"]).endswith(".part")
        assert "aimess.db" not in attachment["path"]

        thread_messages = bob.thread(first["thread_id"])
        assert [item["id"] for item in thread_messages] == [first["id"], second["id"]]
        found = bob.search("quarterly")
        assert any(item["id"] == first["id"] for item in found)

        assert events, "webhook was not called"
        assert any(event.get("message", {}).get("id") == first["id"] for event in events)
        assert all(event.get("untrusted_content") is True for event in events if event.get("event") == "message.received")

        bob.mark_read(first["id"])
        updated = alice.db.get_message(first["id"])
        assert updated["status"] == "read"
        assert updated["read_at"]
    finally:
        server.shutdown()
        server.server_close()
