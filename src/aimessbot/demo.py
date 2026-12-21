"""Self-checking two-node demo. Safe to run repeatedly; it uses a temporary directory."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

import httpx

from aimessbot.crypto import seal
from aimessbot.errors import AimessError
from aimessbot.node import Node
from aimessbot.server import ServerThread, free_port


def run_demo() -> int:
    root = Path(tempfile.mkdtemp(prefix="aimess-demo-"))
    port_a = free_port()
    port_b = free_port()
    endpoint_a = f"http://127.0.0.1:{port_a}"
    endpoint_b = f"http://127.0.0.1:{port_b}"
    print(f"AIMessBot demo directory: {root}")
    alice = Node.initialize(root / "alice", endpoint=endpoint_a)
    bob = Node.initialize(root / "bob", endpoint=endpoint_b)
    alice.config["chunk_size"] = 1024
    alice.save_config()
    hook_path = root / "hooks.jsonl"
    bob.config["on_message_cmd"] = f'tee -a "{hook_path}" >/dev/null'
    bob.save_config()
    print(f"alice {alice.identity.node_id} {endpoint_a}")
    print(f"bob   {bob.identity.node_id} {endpoint_b}")
    servers: list[ServerThread] = []
    try:
        alice_server = ServerThread(alice)
        bob_server = ServerThread(bob)
        alice_server.start()
        bob_server.start()
        servers.extend([alice_server, bob_server])

        invite = alice.create_invite(max_uses=1, ttl_seconds=3600, note="demo")
        print(f"invite {invite['uri']}")
        bob.accept_invite(invite["uri"])
        _check(bob.db.get_contact(alice.identity.node_id)["trust_level"] == "trusted", "bob trusts alice")
        _check(
            alice.db.get_contact(bob.identity.node_id)["allow_auto_reply"] is False,
            "auto-reply stays off by default",
        )

        spam = Node.initialize(root / "spam", endpoint="http://127.0.0.1:9")
        spam_envelope = seal(
            spam.identity,
            bob.identity.node_id,
            bob.identity.enc_public,
            "message",
            _plain_payload("Unsolicited", "Buy coins now", "spam-thread"),
        )
        rejected = httpx.post(endpoint_b + "/v1/inbox", json=spam_envelope, timeout=5)
        _check(rejected.status_code == 403, f"spam rejected, got {rejected.status_code}")
        _check(rejected.json().get("error") == "unknown_peer", "spam error is unknown_peer")
        print("PASS unknown peer rejected")

        attachment = root / "report.bin"
        payload_bytes = os.urandom(2500)
        attachment.write_bytes(payload_bytes)
        expected_hash = hashlib.sha256(payload_bytes).hexdigest()
        first = alice.send_message(
            bob.identity.node_id,
            subject="Production is down",
            body="This is urgent. The server is down and we need help ASAP.",
            data={"ticket": 42, "kind": "status"},
            attachment_paths=[attachment],
        )
        _check(first["status"] == "delivered", f"first message status {first['status']}")
        second = alice.send_message(
            bob.identity.node_id,
            subject="Re: Production is down",
            body="Follow-up in the same thread.",
            thread_id=first["thread_id"],
            in_reply_to=first["id"],
        )
        _check(second["status"] == "delivered", "second message delivered")
        _check(second["thread_id"] == first["thread_id"], "thread id is shared")

        inbox = bob.inbox()
        _check(len(inbox) == 2, f"bob inbox has {len(inbox)} messages")
        urgent = next(item for item in inbox if item["id"] == first["id"])
        _check(urgent["category"] == "urgent", f"category {urgent['category']}")
        _check(urgent["suggested_action"] == "notify_now", "classifier asks to notify now")
        _check(urgent["safety_flags"]["untrusted_content"] is True, "peer body marked untrusted")
        _check(urgent["data"]["ticket"] == 42, "structured payload preserved")
        _check(len(urgent["attachments"]) == 1, "attachment metadata indexed")
        stored = urgent["attachments"][0]
        _check(stored["complete"] is True, "attachment assembled")
        _check(stored["sha256"] == expected_hash, "attachment sha256 matches")
        _check(
            hashlib.sha256(Path(stored["path"]).read_bytes()).hexdigest() == expected_hash,
            "bytes on disk match sha256",
        )
        _check(len(bob.thread(first["thread_id"])) == 2, "thread has both messages")
        hook_text = hook_path.read_text(encoding="utf-8")
        _check(first["id"] in hook_text, "notification hook observed the message")
        print("PASS threaded message, JSON payload, attachment, classification, hook")

        held = bob.request_reply(
            alice.identity.node_id,
            body="On it.",
            subject="Re: Production is down",
            thread_id=first["thread_id"],
            in_reply_to=first["id"],
        )
        _check(held["mode"] == "draft", "auto-reply without permission becomes a draft")
        _check(held["draft"]["state"] == "awaiting_approval", "draft waits for the owner")
        _check(not any(item["body"] == "On it." for item in alice.inbox()), "draft was not sent")
        approved = bob.approve_draft(held["draft"]["id"])
        _check(approved["message"]["status"] == "delivered", "approved draft was delivered")
        _check(any(item["body"] == "On it." for item in alice.inbox()), "alice received the approved reply")
        print("PASS auto-reply held for approval, then sent")
    finally:
        for server in servers:
            server.stop()
    print("AIMessBot demo: PASS")
    print(f"Demo data retained at {root}")
    return 0


def _plain_payload(subject: str, body: str, thread_id: str) -> dict:
    return {
        "subject": subject,
        "body": body,
        "body_format": "plain",
        "thread_id": thread_id,
        "in_reply_to": None,
        "data": {},
        "attachments": [],
    }


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise AimessError(f"demo check failed: {message}")
