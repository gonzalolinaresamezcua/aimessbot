"""Small shared helpers. No I/O beyond hashing files."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

_FILENAME_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_iso() -> str:
    return utcnow().isoformat()


def parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_filename(name: str) -> str:
    """Return a single path segment that cannot escape the attachment directory."""
    base = Path(name).name
    cleaned = _FILENAME_SAFE.sub("_", base).strip("._")
    if not cleaned:
        cleaned = "attachment.bin"
    return cleaned[:128]


def parse_duration(text: str) -> int | None:
    """Parse durations such as ``30s``, ``15m``, ``12h``, ``7d``, or ``never``."""
    raw = text.strip().lower()
    if raw in {"never", "none", "0"}:
        return None if raw != "0" else 0
    match = re.fullmatch(r"(\d+)([smhd])", raw)
    if not match:
        raise ValueError("duration must look like 30s, 15m, 12h, 7d, or never")
    amount = int(match.group(1))
    unit = match.group(2)
    scale = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    return amount * scale


def parse_bool(value: str | bool | int) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(f"expected a boolean, got {value!r}")
