"""Offline outbox, exponential backoff, and automatic retry."""

from __future__ import annotations

import time

from aimessbot.node import Node
from aimessbot.queue import compute_backoff_seconds
from aimessbot.server import ServerThread, free_port


def wait_until(predicate, timeout: float = 8.0, interval: float = 0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(interval)
    raise AssertionError("condition was not met before the timeout")


def test_backoff_doubles_until_the_cap():
    assert compute_backoff_seconds(1, 2, 300) == 2
    assert compute_backoff_seconds(2, 2, 300) == 4
    assert compute_backoff_seconds(3, 2, 300) == 8
    assert compute_backoff_seconds(20, 2, 30) == 30
    assert compute_backoff_seconds(1, 0, 300) == 0


def test_message_waits_offline_then_delivers_automatically(tmp_path):
    port_a = free_port()
    port_b = free_port()
    alice = Node.initialize(tmp_path / "alice", endpoint=f"http://127.0.0.1:{port_a}")
    bob = Node.initialize(tmp_path / "bob", endpoint=f"http://127.0.0.1:{port_b}")
    for node in (alice, bob):
        node.config["retry_base_seconds"] = 0
        node.config["retry_max_seconds"] = 1
        node.config["http_timeout"] = 2
        node.save_config()
    alice_server = ServerThread(alice)
    alice_server.start()
    try:
        invite = alice.create_invite(max_uses=1, ttl_seconds=3600)
        bob.accept_invite(invite["uri"])
        queued = alice.send_message(
            bob.identity.node_id,
            subject="While you were away",
            body="This was queued until the peer came back.",
        )
        assert queued["status"] == "queued"
        assert alice.db.count_outbox("queued") >= 1
        assert bob.inbox() == []

        bob_server = ServerThread(bob)
        bob_server.start()
        try:
            wait_until(
                lambda: any(item["body"].startswith("This was queued") for item in bob.inbox()),
                timeout=8,
            )
            delivered = alice.db.get_message(queued["id"])
            assert delivered["status"] == "delivered"
            assert alice.db.count_outbox("queued") == 0
        finally:
            bob_server.stop()
    finally:
        alice_server.stop()


def test_manual_flush_delivers_after_the_peer_returns(tmp_path):
    port_a = free_port()
    port_b = free_port()
    alice = Node.initialize(tmp_path / "alice", endpoint=f"http://127.0.0.1:{port_a}")
    bob = Node.initialize(tmp_path / "bob", endpoint=f"http://127.0.0.1:{port_b}")
    alice.config["retry_base_seconds"] = 30
    alice.config["http_timeout"] = 2
    alice.save_config()
    alice_server = ServerThread(alice)
    alice_server.start()
    try:
        invite = alice.create_invite(max_uses=1, ttl_seconds=3600)
        bob.accept_invite(invite["uri"])
        queued = alice.send_message(bob.identity.node_id, body="flush me")
        assert queued["status"] == "queued"
        assert bob.inbox() == []
        # The running server would otherwise wait out the 30s backoff.
        alice.db.update_outbox(queued["id"], next_attempt_at="2000-01-01T00:00:00+00:00")
        bob_server = ServerThread(bob)
        bob_server.start()
        try:
            wait_until(
                lambda: alice.flush_outbox() >= 0
                and any(item["body"] == "flush me" for item in bob.inbox()),
                timeout=5,
            )
            assert alice.db.get_message(queued["id"])["status"] == "delivered"
        finally:
            bob_server.stop()
    finally:
        alice_server.stop()
