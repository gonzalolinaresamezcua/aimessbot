"""Invite creation, redemption, expiry, max-use, and revocation."""

from __future__ import annotations

import httpx

from aimessbot.crypto import seal
from aimessbot.errors import ProtocolError
from aimessbot.node import Node, parse_invite_uri
from aimessbot.server import ServerThread, free_port


def test_invite_signature_roundtrip(tmp_path):
    alice = Node.initialize(tmp_path / "alice", endpoint="http://127.0.0.1:1")
    invite = alice.create_invite(max_uses=2, ttl_seconds=60, note="lab")
    token = parse_invite_uri(invite["uri"])
    assert token["issuer_id"] == alice.identity.node_id
    assert token["max_uses"] == 2
    assert token["note"] == "lab"


def test_redeem_once_then_exhaust_and_replay(tmp_path):
    port = free_port()
    alice = Node.initialize(tmp_path / "alice", endpoint=f"http://127.0.0.1:{port}")
    bob = Node.initialize(tmp_path / "bob", endpoint="http://127.0.0.1:1")
    carol = Node.initialize(tmp_path / "carol", endpoint="http://127.0.0.1:2")
    server = ServerThread(alice)
    server.start()
    try:
        invite = alice.create_invite(max_uses=1, ttl_seconds=3600)
        bob.accept_invite(invite["uri"])
        bob.accept_invite(invite["uri"])
        contact = alice.db.get_contact(bob.identity.node_id)
        assert contact is not None
        assert contact["allow_auto_reply"] is False
        assert contact["trust_level"] == "limited"
        stored = alice.db.get_invite(invite["invite_id"])
        assert stored["use_count"] == 1
        try:
            carol.accept_invite(invite["uri"])
            raise AssertionError("second peer redeemed a single-use invite")
        except ProtocolError as exc:
            assert exc.reason == "invite_exhausted"
        assert alice.db.get_contact(carol.identity.node_id) is None
    finally:
        server.stop()


def test_expired_invite_is_rejected_locally_and_by_the_issuer(tmp_path):
    port = free_port()
    alice = Node.initialize(tmp_path / "alice", endpoint=f"http://127.0.0.1:{port}")
    bob = Node.initialize(tmp_path / "bob", endpoint="http://127.0.0.1:9")
    server = ServerThread(alice)
    server.start()
    try:
        invite = alice.create_invite(max_uses=1, ttl_seconds=-30)
        try:
            bob.accept_invite(invite["uri"])
            raise AssertionError("expired invite was accepted by the client")
        except ProtocolError as exc:
            assert exc.reason == "invite_expired"
        token = parse_invite_uri(invite["uri"])
        envelope = seal(
            bob.identity,
            alice.identity.node_id,
            alice.identity.enc_public,
            "invite_redeem",
            {"invite": token, "card": bob.identity.public_card("http://127.0.0.1:9")},
        )
        response = httpx.post(alice.config["public_endpoint"] + "/v1/inbox", json=envelope, timeout=5)
        assert response.status_code == 403
        assert response.json()["error"] == "invite_expired"
    finally:
        server.stop()


def test_revoked_invite_cannot_be_redeemed(tmp_path):
    port = free_port()
    alice = Node.initialize(tmp_path / "alice", endpoint=f"http://127.0.0.1:{port}")
    bob = Node.initialize(tmp_path / "bob", endpoint="http://127.0.0.1:9")
    server = ServerThread(alice)
    server.start()
    try:
        invite = alice.create_invite(max_uses=1, ttl_seconds=3600)
        alice.revoke_invite(invite["invite_id"])
        try:
            bob.accept_invite(invite["uri"])
            raise AssertionError("revoked invite was accepted")
        except ProtocolError as exc:
            assert exc.reason == "invite_invalid"
    finally:
        server.stop()
