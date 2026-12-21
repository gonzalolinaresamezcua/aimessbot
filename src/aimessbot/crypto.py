"""Envelope encryption and signatures.

Every peer message is sealed with an ephemeral X25519 key and ChaCha20-Poly1305,
then signed with the sender's long-term Ed25519 key. The signature covers the
ciphertext and the header, so a flipped bit is rejected before the plaintext
is trusted. The ephemeral key is discarded after sealing, which gives each
envelope forward secrecy with respect to later compromise of the sender's
encryption key (the signing key is long-term and remains the authenticity root).
"""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from aimessbot.codec import b64d, b64e, canonical
from aimessbot.errors import ProtocolError
from aimessbot.identity import Identity

HEADER_FIELDS = ("v", "id", "type", "from", "to", "ts", "sign_pub", "eph_pub", "nonce")
PROTOCOL_VERSION = 1
INFO_PREFIX = b"aimess-v1-envelope|"


def _ed_private(seed: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(seed)


def _ed_public(raw: bytes) -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(raw)


def sign_bytes(sign_private: bytes, data: bytes) -> bytes:
    return _ed_private(sign_private).sign(data)


def verify_bytes(sign_public: bytes, signature: bytes, data: bytes) -> None:
    _ed_public(sign_public).verify(signature, data)


def header_of(envelope: dict) -> dict:
    missing = [field for field in HEADER_FIELDS if field not in envelope]
    if missing:
        raise ProtocolError("malformed_envelope", 400)
    return {field: envelope[field] for field in HEADER_FIELDS}


def _derive_key(shared: bytes, eph_pub: bytes, sender_id: str, recipient_id: str) -> bytes:
    info = INFO_PREFIX + sender_id.encode("utf-8") + b"|" + recipient_id.encode("utf-8")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=eph_pub, info=info).derive(shared)


def seal(
    identity: Identity,
    recipient_id: str,
    recipient_enc_public: bytes,
    message_type: str,
    payload: dict,
    *,
    msg_id: str | None = None,
) -> dict:
    """Encrypt ``payload`` for one recipient and sign the envelope."""
    if not isinstance(payload, dict):
        raise ProtocolError("payload_must_be_object", 400)
    ephemeral = X25519PrivateKey.generate()
    eph_pub = ephemeral.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    nonce = os.urandom(12)
    envelope = {
        "v": PROTOCOL_VERSION,
        "id": msg_id or str(uuid.uuid4()),
        "type": message_type,
        "from": identity.node_id,
        "to": recipient_id,
        "ts": _unix_ts(),
        "sign_pub": b64e(identity.sign_public),
        "eph_pub": b64e(eph_pub),
        "nonce": b64e(nonce),
    }
    shared = ephemeral.exchange(X25519PublicKey.from_public_bytes(recipient_enc_public))
    key = _derive_key(shared, eph_pub, identity.node_id, recipient_id)
    ciphertext = ChaCha20Poly1305(key).encrypt(nonce, canonical(payload), canonical(header_of(envelope)))
    envelope["ct"] = b64e(ciphertext)
    envelope["sig"] = b64e(sign_bytes(identity.sign_private, canonical(envelope)))
    return envelope


def _unix_ts() -> int:
    import time

    return int(time.time())


def verify_envelope_signature(envelope: dict) -> bytes:
    """Verify the Ed25519 signature. Returns the raw signing public key."""
    try:
        sign_public = b64d(envelope["sign_pub"])
        signature = b64d(envelope["sig"])
        signed = {key: value for key, value in envelope.items() if key != "sig"}
        verify_bytes(sign_public, signature, canonical(signed))
    except (KeyError, ValueError, InvalidSignature) as exc:
        raise ProtocolError("bad_signature", 403) from exc
    return sign_public


def decrypt_payload(identity: Identity, envelope: dict) -> dict:
    """Open an envelope addressed to ``identity``. Call after the signature check."""
    try:
        header = header_of(envelope)
        eph_pub = b64d(header["eph_pub"])
        nonce = b64d(header["nonce"])
        ciphertext = b64d(envelope["ct"])
        private = X25519PrivateKey.from_private_bytes(identity.enc_private)
        shared = private.exchange(X25519PublicKey.from_public_bytes(eph_pub))
        key = _derive_key(shared, eph_pub, str(header["from"]), str(header["to"]))
        plaintext = ChaCha20Poly1305(key).decrypt(nonce, ciphertext, canonical(header))
        payload: Any = json.loads(plaintext.decode("utf-8"))
    except ProtocolError:
        raise
    except Exception as exc:
        raise ProtocolError("decrypt_failed", 400) from exc
    if not isinstance(payload, dict):
        raise ProtocolError("malformed_payload", 400)
    return payload


def tamper_ciphertext(envelope: dict) -> dict:
    """Return a copy with one ciphertext bit flipped. Used by tests and nowhere else."""
    raw = bytearray(b64d(envelope["ct"]))
    if not raw:
        raise ProtocolError("malformed_envelope", 400)
    raw[-1] ^= 0x01
    clone = dict(envelope)
    clone["ct"] = b64e(bytes(raw))
    return clone
