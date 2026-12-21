"""Ed25519 signing identity and X25519 encryption identity for one node."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from aimessbot.codec import b64d, b64e
from aimessbot.errors import ConfigError
from aimessbot.util import utcnow_iso

NODE_ID_PREFIX = "am_"
_IDENTITY_NAME = "identity.json"


def _raw_public(private_key: Ed25519PrivateKey | X25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def _raw_private(private_key: Ed25519PrivateKey | X25519PrivateKey) -> bytes:
    return private_key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )


def derive_node_id(sign_public: bytes, enc_public: bytes) -> str:
    """Public node id. Bound to both keys so neither key can be swapped alone."""
    digest = hashlib.sha256(b"aimess-node-v1" + sign_public + enc_public).hexdigest()
    return NODE_ID_PREFIX + digest[:32]


@dataclass
class Identity:
    node_id: str
    sign_private: bytes
    sign_public: bytes
    enc_private: bytes
    enc_public: bytes
    created_at: str

    def public_card(self, endpoint: str | None = None) -> dict:
        card = {
            "node_id": self.node_id,
            "sign_public": b64e(self.sign_public),
            "enc_public": b64e(self.enc_public),
        }
        if endpoint:
            card["endpoint"] = endpoint
        return card

    def to_json(self) -> dict:
        return {
            "node_id": self.node_id,
            "sign_private": b64e(self.sign_private),
            "sign_public": b64e(self.sign_public),
            "enc_private": b64e(self.enc_private),
            "enc_public": b64e(self.enc_public),
            "created_at": self.created_at,
        }

    @classmethod
    def from_json(cls, payload: dict) -> "Identity":
        sign_public = b64d(payload["sign_public"])
        enc_public = b64d(payload["enc_public"])
        node_id = derive_node_id(sign_public, enc_public)
        if payload.get("node_id") != node_id:
            raise ConfigError("identity file node_id does not match its public keys")
        return cls(
            node_id=node_id,
            sign_private=b64d(payload["sign_private"]),
            sign_public=sign_public,
            enc_private=b64d(payload["enc_private"]),
            enc_public=enc_public,
            created_at=payload["created_at"],
        )


def generate_identity() -> Identity:
    signing = Ed25519PrivateKey.generate()
    encryption = X25519PrivateKey.generate()
    sign_public = _raw_public(signing)
    enc_public = _raw_public(encryption)
    return Identity(
        node_id=derive_node_id(sign_public, enc_public),
        sign_private=_raw_private(signing),
        sign_public=sign_public,
        enc_private=_raw_private(encryption),
        enc_public=enc_public,
        created_at=utcnow_iso(),
    )


def identity_path(home: Path) -> Path:
    return home / _IDENTITY_NAME


def save_identity(home: Path, identity: Identity) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    os.chmod(home, 0o700)
    path = identity_path(home)
    path.write_text(json.dumps(identity.to_json(), indent=2) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def load_identity(home: Path) -> Identity:
    path = identity_path(home)
    if not path.is_file():
        raise ConfigError(f"no identity at {path}; run `aimess init` first")
    return Identity.from_json(json.loads(path.read_text(encoding="utf-8")))
