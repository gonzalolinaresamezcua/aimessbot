"""Dashboard brand name, palette, and custom logo stored in the node home.

Colors live in ``config.json`` under ``branding``. A custom logo is a single
file in ``$AIMESS_HOME/branding/`` (PNG, JPEG, WebP, or a sanitized SVG).
The dashboard only places that file in an ``<img>`` element.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from aimessbot.errors import ConfigError

LOGO_MAX_BYTES = 2 * 1024 * 1024
BRAND_NAME_MAX = 64

COLOR_KEYS = (
    "accent_color",
    "bg_color",
    "surface_color",
    "text_color",
    "bubble_out_color",
    "bubble_in_color",
)

PRESETS: dict[str, dict[str, str]] = {
    "midnight-emerald": {
        "label": "Midnight Emerald",
        "accent_color": "#1fbf8f",
        "bg_color": "#0c1210",
        "surface_color": "#16211c",
        "text_color": "#e7f3ee",
        "bubble_out_color": "#0f6e56",
        "bubble_in_color": "#24352e",
    },
    "ocean-slate": {
        "label": "Ocean Slate",
        "accent_color": "#5eb0ff",
        "bg_color": "#0e1622",
        "surface_color": "#172433",
        "text_color": "#e7f1fb",
        "bubble_out_color": "#1d5fa8",
        "bubble_in_color": "#223246",
    },
    "graphite-violet": {
        "label": "Graphite Violet",
        "accent_color": "#b79bff",
        "bg_color": "#121018",
        "surface_color": "#1d1828",
        "text_color": "#f4efff",
        "bubble_out_color": "#6d4ad4",
        "bubble_in_color": "#2c2540",
    },
    "clean-light": {
        "label": "Clean Light",
        "accent_color": "#0f6e56",
        "bg_color": "#f4f1ea",
        "surface_color": "#fffdf8",
        "text_color": "#1c1915",
        "bubble_out_color": "#0f6e56",
        "bubble_in_color": "#efe8da",
    },
}

DEFAULT_PRESET = "midnight-emerald"
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_LOGO_NAMES = {
    ".png": "logo.png",
    ".jpg": "logo.jpg",
    ".jpeg": "logo.jpg",
    ".webp": "logo.webp",
    ".svg": "logo.svg",
}
_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
_SVG_NS = "http://www.w3.org/2000/svg"
_ALLOWED_SVG_TAGS = {
    "svg",
    "g",
    "path",
    "rect",
    "circle",
    "ellipse",
    "line",
    "polyline",
    "polygon",
    "defs",
    "lineargradient",
    "radialgradient",
    "stop",
    "title",
    "desc",
    "clippath",
    "mask",
    "symbol",
    "use",
    "text",
    "tspan",
}
_FORBIDDEN_SVG = re.compile(
    r"(<\s*script|<\s*foreignobject|<\s*iframe|<\s*embed|<\s*object|"
    r"<\s*!doctype|<\s*!entity|javascript:|data:\s*text/html|"
    r"\son[a-z]+\s*=|<\s*handler\b)",
    re.IGNORECASE,
)
_EXTERNAL_URL = re.compile(r"(?:href|xlink:href)\s*=\s*['\"]?\s*(?:https?:)?//", re.IGNORECASE)


def packaged_logo() -> Path:
    """Built-in mark shipped with the package."""
    return Path(__file__).resolve().parent / "assets" / "logo.svg"


def default_colors() -> dict[str, str]:
    preset = PRESETS[DEFAULT_PRESET]
    return {key: preset[key] for key in COLOR_KEYS}


def default_branding() -> dict:
    colors = default_colors()
    return {
        "brand_name": "AIMessBot",
        "preset": DEFAULT_PRESET,
        **colors,
        "logo_custom": False,
        "logo_url": "/api/settings/logo",
        "presets": _preset_catalog(),
    }


def get_branding(node) -> dict:
    stored = node.config.get("branding")
    if not isinstance(stored, dict):
        stored = {}
    colors = default_colors()
    for key in COLOR_KEYS:
        value = stored.get(key)
        if isinstance(value, str) and _HEX.match(value):
            colors[key] = value.lower()
    name = stored.get("brand_name")
    if not isinstance(name, str) or not name.strip():
        name = "AIMessBot"
    else:
        name = " ".join(name.split())[:BRAND_NAME_MAX]
    logo_file = _safe_logo_name(stored.get("logo_file"))
    logo_path = _logo_path(node, logo_file) if logo_file else None
    custom = logo_path is not None and logo_path.is_file()
    preset = _matching_preset(colors)
    if not custom and not stored:
        preset = DEFAULT_PRESET
    return {
        "brand_name": name,
        "preset": preset or (stored.get("preset") if isinstance(stored.get("preset"), str) else "custom") or "custom",
        **colors,
        "logo_custom": custom,
        "logo_url": "/api/settings/logo",
        "presets": _preset_catalog(),
    }


def update_branding(node, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ConfigError("branding payload must be an object")
    if payload.get("reset") is True:
        return reset_branding(node)
    current = get_branding(node)
    stored = _stored_from_public(node, current)
    if payload.get("preset"):
        preset_id = str(payload["preset"])
        preset = PRESETS.get(preset_id)
        if preset is None:
            raise ConfigError("unknown preset")
        for key in COLOR_KEYS:
            stored[key] = preset[key]
    for key in COLOR_KEYS:
        if key in payload and payload[key] is not None:
            stored[key] = _normalize_hex(payload[key], key)
    if "brand_name" in payload and payload["brand_name"] is not None:
        stored["brand_name"] = _normalize_name(payload["brand_name"])
    stored["preset"] = _matching_preset(stored) or "custom"
    _write_stored(node, stored)
    node.db.audit(
        "local",
        "branding_update",
        {"brand_name": stored["brand_name"], "preset": stored["preset"]},
    )
    return get_branding(node)


def reset_branding(node) -> dict:
    node.config.pop("branding", None)
    node.save_config()
    _delete_logo_files(node)
    node.db.audit("local", "branding_reset", {})
    return get_branding(node)


def save_logo(node, data: bytes) -> dict:
    if not isinstance(data, (bytes, bytearray)):
        raise ConfigError("invalid_logo")
    blob = bytes(data)
    if not blob:
        raise ConfigError("invalid_logo")
    if len(blob) > LOGO_MAX_BYTES:
        raise ConfigError("logo_too_large")
    kind = _detect_image(blob)
    if kind is None:
        raise ConfigError("invalid_logo")
    ext, mime, payload = kind
    if ext == ".svg":
        payload = _sanitize_svg(payload)
    directory = _branding_dir(node)
    filename = _LOGO_NAMES[ext]
    target = directory / filename
    temporary = directory / (filename + ".tmp")
    temporary.write_bytes(payload)
    os.chmod(temporary, 0o600)
    temporary.replace(target)
    os.chmod(target, 0o600)
    for child in directory.iterdir():
        if child.name != filename and child.is_file():
            child.unlink()
    current = get_branding(node)
    stored = _stored_from_public(node, current)
    stored["logo_file"] = filename
    stored["logo_mime"] = mime
    _write_stored(node, stored)
    node.db.audit("local", "logo_update", {"file": filename, "mime": mime})
    return get_branding(node)


def delete_logo(node) -> dict:
    current = get_branding(node)
    stored = _stored_from_public(node, current)
    stored.pop("logo_file", None)
    stored.pop("logo_mime", None)
    _write_stored(node, stored)
    _delete_logo_files(node)
    node.db.audit("local", "logo_delete", {})
    return get_branding(node)


def active_logo(node) -> tuple[Path, str, str]:
    """Return ``(path, media_type, download_name)`` for the logo to serve."""
    stored = node.config.get("branding")
    if isinstance(stored, dict):
        filename = _safe_logo_name(stored.get("logo_file"))
        path = _logo_path(node, filename) if filename else None
        if path is not None and path.is_file():
            ext = path.suffix.lower()
            mime = _MIME.get(ext, "application/octet-stream")
            return path, mime, path.name
    logo = packaged_logo()
    return logo, "image/svg+xml", "logo.svg"


def _preset_catalog() -> list[dict]:
    catalog = []
    for preset_id, preset in PRESETS.items():
        catalog.append({"id": preset_id, "label": preset["label"], **{key: preset[key] for key in COLOR_KEYS}})
    return catalog


def _matching_preset(colors: dict) -> str | None:
    for preset_id, preset in PRESETS.items():
        if all(str(colors.get(key, "")).lower() == preset[key] for key in COLOR_KEYS):
            return preset_id
    return None


def _normalize_hex(value, key: str) -> str:
    if not isinstance(value, str) or not _HEX.match(value.strip()):
        raise ConfigError(f"{key} must be a #rrggbb color")
    return value.strip().lower()


def _normalize_name(value) -> str:
    if not isinstance(value, str):
        raise ConfigError("brand_name must be a string")
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ConfigError("brand_name cannot be empty")
    if len(cleaned) > BRAND_NAME_MAX:
        raise ConfigError("brand_name is too long")
    return cleaned


def _stored_from_public(node, public: dict) -> dict:
    stored = {
        "brand_name": public["brand_name"],
        "preset": public["preset"],
        **{key: public[key] for key in COLOR_KEYS},
    }
    raw = node.config.get("branding")
    if isinstance(raw, dict):
        filename = _safe_logo_name(raw.get("logo_file"))
        if filename and _logo_path(node, filename) is not None and _logo_path(node, filename).is_file():
            stored["logo_file"] = filename
            if isinstance(raw.get("logo_mime"), str):
                stored["logo_mime"] = raw["logo_mime"]
    return stored


def _write_stored(node, stored: dict) -> None:
    node.config["branding"] = stored
    node.save_config()


def _branding_dir(node) -> Path:
    directory = node.home / "branding"
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    return directory


def _safe_logo_name(value) -> str | None:
    if not isinstance(value, str):
        return None
    name = Path(value).name
    if name not in {"logo.png", "logo.jpg", "logo.webp", "logo.svg"}:
        return None
    return name


def _logo_path(node, filename: str | None) -> Path | None:
    if not filename:
        return None
    root = (node.home / "branding").resolve()
    path = (root / filename).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path


def _delete_logo_files(node) -> None:
    directory = node.home / "branding"
    if not directory.is_dir():
        return
    for child in directory.iterdir():
        if child.is_file():
            child.unlink()


def _detect_image(data: bytes) -> tuple[str, str, bytes] | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n") and b"IHDR" in data[:64] and b"IEND" in data[-32:]:
        return ".png", "image/png", data
    if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9") and len(data) > 20:
        return ".jpg", "image/jpeg", data
    if len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp", data
    stripped = data.lstrip()
    if stripped.startswith(b"<") or stripped.startswith(b"<?xml"):
        if _FORBIDDEN_SVG.search(data.decode("utf-8", errors="replace")):
            raise ConfigError("invalid_logo")
        if b"<svg" not in stripped[:512].lower() and b"<svg" not in stripped[:2048].lower():
            return None
        return ".svg", "image/svg+xml", data
    return None


def _local_tag(tag: str) -> str:
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1].lower()
    return tag.lower()


def _sanitize_svg(data: bytes) -> bytes:
    text = data.decode("utf-8", errors="replace")
    if _FORBIDDEN_SVG.search(text) or _EXTERNAL_URL.search(text):
        raise ConfigError("invalid_logo")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConfigError("invalid_logo") from exc
    if _local_tag(root.tag) != "svg":
        raise ConfigError("invalid_logo")
    _prune_svg(root)
    ET.register_namespace("", _SVG_NS)
    rendered = ET.tostring(root, encoding="utf-8", xml_declaration=False)
    if b"<svg" not in rendered.lower():
        raise ConfigError("invalid_logo")
    return rendered


def _prune_svg(element: ET.Element) -> None:
    if _local_tag(element.tag) not in _ALLOWED_SVG_TAGS:
        raise ConfigError("invalid_logo")
    kept = []
    for key, value in list(element.attrib.items()):
        local = _local_tag(key)
        if local.startswith("on") or local in {"href", "xlink:href"} and not str(value).startswith("#"):
            raise ConfigError("invalid_logo")
        if "javascript:" in str(value).lower() or "http://" in str(value).lower() or "https://" in str(value).lower():
            raise ConfigError("invalid_logo")
        kept.append((key, value))
    element.attrib.clear()
    element.attrib.update(kept)
    for child in list(element):
        if _local_tag(child.tag) not in _ALLOWED_SVG_TAGS:
            raise ConfigError("invalid_logo")
        _prune_svg(child)
