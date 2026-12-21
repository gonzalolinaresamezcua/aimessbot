"""Canonical JSON and URL-safe base64 used by every signed object."""

from __future__ import annotations

import base64
import json
from typing import Any


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64d(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def canonical(obj: Any) -> bytes:
    """Stable UTF-8 JSON. Key order and whitespace cannot affect signatures."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def canonical_text(obj: Any) -> str:
    return canonical(obj).decode("utf-8")
