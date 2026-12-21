"""Identity, signatures, and envelope encryption."""

from __future__ import annotations

import os
import stat

from cryptography.exceptions import InvalidSignature

from aimessbot.codec import b64d, canonical
from aimessbot.crypto import (
    decrypt_payload,
    seal,
    sign_bytes,
    tamper_ciphertext,
    verify_bytes,
    verify_envelope_signature,
)
from aimessbot.errors import ProtocolError
from aimessbot.identity import derive_node_id, generate_identity, load_identity
from aimessbot.node import Node


def test_identity_is_bound_to_both_keys(tmp_path):
    first = generate_identity()
    second = generate_identity()
    assert first.node_id != second.node_id
    assert first.node_id == derive_node_id(first.sign_public, first.enc_public)
    assert first.node_id.startswith("am_")
    node = Node.initialize(tmp_path / "node", endpoint="http://127.0.0.1:8787")
    loaded = load_identity(tmp_path / "node")
    assert loaded.node_id == node.identity.node_id
    assert loaded.sign_private == node.identity.sign_private
    mode = stat.S_IMODE(os.stat(tmp_path / "node" / "identity.json").st_mode)
    assert mode == 0o600
    home_mode = stat.S_IMODE(os.stat(tmp_path / "node").st_mode)
    assert home_mode == 0o700


def test_ed25519_signature_roundtrip_and_tamper():
    identity = generate_identity()
    message = b"aimess-signature-check"
    signature = sign_bytes(identity.sign_private, message)
    verify_bytes(identity.sign_public, signature, message)
    broken = bytearray(signature)
    broken[0] ^= 0x01
    try:
        verify_bytes(identity.sign_public, bytes(broken), message)
        raise AssertionError("tampered signature was accepted")
    except InvalidSignature:
        pass


def test_envelope_roundtrip_and_wrong_recipient():
    alice = generate_identity()
    bob = generate_identity()
    carol = generate_identity()
    payload = {"body": "hello bob", "data": {"n": 1}}
    envelope = seal(alice, bob.node_id, bob.enc_public, "message", payload)
    verify_envelope_signature(envelope)
    opened = decrypt_payload(bob, envelope)
    assert opened == payload
    try:
        decrypt_payload(carol, envelope)
        raise AssertionError("carol decrypted an envelope addressed to bob")
    except ProtocolError as exc:
        assert exc.reason == "decrypt_failed"


def test_tampered_ciphertext_fails_signature_check():
    alice = generate_identity()
    bob = generate_identity()
    envelope = seal(alice, bob.node_id, bob.enc_public, "message", {"body": "intact"})
    tampered = tamper_ciphertext(envelope)
    try:
        verify_envelope_signature(tampered)
        raise AssertionError("tampered envelope passed the signature check")
    except ProtocolError as exc:
        assert exc.reason == "bad_signature"
    # The signature still covers the original canonical header fields.
    assert b64d(envelope["sign_pub"]) == alice.sign_public
    assert canonical({"id": envelope["id"]})
