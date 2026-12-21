"""Shared fixtures. Tests never touch the real ~/.aimessbot directory."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from aimessbot.node import Node  # noqa: E402
from aimessbot.server import ServerThread, free_port  # noqa: E402


def wait_until(predicate, timeout: float = 8.0, interval: float = 0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(interval)
    raise AssertionError("condition was not met before the timeout")


@pytest.fixture
def running_pair(tmp_path):
    port_a = free_port()
    port_b = free_port()
    alice = Node.initialize(tmp_path / "alice", endpoint=f"http://127.0.0.1:{port_a}")
    bob = Node.initialize(tmp_path / "bob", endpoint=f"http://127.0.0.1:{port_b}")
    for node in (alice, bob):
        node.config["retry_base_seconds"] = 0
        node.config["http_timeout"] = 2
        node.config["chunk_size"] = 1024
        node.save_config()
    alice_server = ServerThread(alice)
    bob_server = ServerThread(bob)
    alice_server.start()
    bob_server.start()
    invite = alice.create_invite(max_uses=1, ttl_seconds=3600, note="fixture")
    bob.accept_invite(invite["uri"])
    yield alice, bob
    alice_server.stop()
    bob_server.stop()
