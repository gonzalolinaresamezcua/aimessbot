"""Unknown, revoked, and tampered peers are rejected at the HTTP boundary."""

from __future__ import annotations

import httpx

from aimessbot.crypto import seal, tamper_ciphertext
from aimessbot.node import Node
from aimessbot.server import ServerThread, free_port


def _payload(body: str = "hello") -> dict:
    return {
        "subject": "Hi",
        "body": body,
        "body_format": "plain",
        "thread_id": "t-spam",
        "in_reply_to": None,
        "data": {},
        "attachments": [],
    }


def test_unknown_peer_is_forbidden(running_pair, tmp_path):
    _alice, bob = running_pair
    stranger = Node.initialize(tmp_path / "stranger", endpoint="http://127.0.0.1:9")
    envelope = seal(
        stranger.identity,
        bob.identity.node_id,
        bob.identity.enc_public,
        "message",
        _payload("unsolicited offer"),
    )
    response = httpx.post(bob.config["public_endpoint"] + "/v1/inbox", json=envelope, timeout=5)
    assert response.status_code == 403
    assert response.json()["error"] == "unknown_peer"
    assert bob.inbox() == []
    reasons = [row["detail"].get("reason") for row in bob.db.list_audit(20)]
    assert "unknown_peer" in reasons


def test_revoked_contact_is_rejected_and_not_retried(running_pair):
    alice, bob = running_pair
    bob.revoke_contact(alice.identity.node_id)
    envelope = seal(
        alice.identity,
        bob.identity.node_id,
        bob.identity.enc_public,
        "message",
        _payload("after revoke"),
    )
    response = httpx.post(bob.config["public_endpoint"] + "/v1/inbox", json=envelope, timeout=5)
    assert response.status_code == 403
    assert response.json()["error"] == "revoked"
    message = alice.send_message(bob.identity.node_id, body="please deliver")
    assert message["status"] == "failed"
    assert message["last_error"] == "revoked"
    assert alice.db.count_outbox("queued") == 0
    assert bob.inbox() == []


def test_tampered_envelope_from_a_contact_is_rejected(running_pair):
    alice, bob = running_pair
    envelope = seal(
        alice.identity,
        bob.identity.node_id,
        bob.identity.enc_public,
        "message",
        _payload("genuine"),
    )
    response = httpx.post(
        bob.config["public_endpoint"] + "/v1/inbox",
        json=tamper_ciphertext(envelope),
        timeout=5,
    )
    assert response.status_code == 403
    assert response.json()["error"] == "bad_signature"
    assert bob.inbox() == []


def test_attachments_require_permission(running_pair, tmp_path):
    alice, bob = running_pair
    bob.update_contact(alice.identity.node_id, allow_attachments=False)
    path = tmp_path / "secret.bin"
    path.write_bytes(b"abcdefghij" * 20)
    message = alice.send_message(
        bob.identity.node_id,
        body="file for you",
        attachment_paths=[path],
    )
    assert message["status"] == "failed"
    assert message["last_error"] == "attachments_not_allowed"
    assert bob.inbox() == []


def test_messages_can_be_disabled_without_revoking(running_pair):
    alice, bob = running_pair
    bob.update_contact(alice.identity.node_id, allow_messages=False)
    response = httpx.post(
        bob.config["public_endpoint"] + "/v1/inbox",
        json=seal(
            alice.identity,
            bob.identity.node_id,
            bob.identity.enc_public,
            "message",
            _payload("blocked"),
        ),
        timeout=5,
    )
    assert response.status_code == 403
    assert response.json()["error"] == "messages_not_allowed"


def test_health_does_not_require_an_allowlist_entry(running_pair):
    _alice, bob = running_pair
    response = httpx.get(bob.config["public_endpoint"] + "/v1/health", timeout=5)
    assert response.status_code == 200
    assert response.json()["node_id"] == bob.identity.node_id
    # A random high port with no server is not part of this test; the point is
    # that health is reachable without being a contact.
    assert free_port() > 0
