"""Branding persistence, logo upload, and safe logo responses."""

from __future__ import annotations

import json
import struct
import zlib

from fastapi.testclient import TestClient

from aimessbot.node import Node
from aimessbot.server import create_app

CLEAN_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    b'<rect width="10" height="10" fill="#123456"/></svg>'
)
SCRIPT_SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script><rect width="1" height="1"/></svg>'
ONLOAD_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>'


def _png() -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
    )


def _client(tmp_path):
    node = Node.initialize(tmp_path / "node", endpoint="http://127.0.0.1:9")
    return node, TestClient(create_app(node), client=("127.0.0.1", 50000))


def test_branding_defaults_put_and_reset(tmp_path):
    node, client = _client(tmp_path)
    with client:
        current = client.get("/api/settings/branding")
        assert current.status_code == 200
        branding = current.json()["branding"]
        assert branding["brand_name"] == "AIMessBot"
        assert branding["preset"] == "midnight-emerald"
        assert branding["accent_color"] == "#1fbf8f"
        assert branding["logo_custom"] is False
        labels = [item["label"] for item in branding["presets"]]
        assert labels == ["Midnight Emerald", "Ocean Slate", "Graphite Violet", "Clean Light"]

        saved = client.put(
            "/api/settings/branding",
            json={
                "brand_name": "Ops Desk",
                "preset": "ocean-slate",
                "accent_color": "#112233",
            },
        )
        assert saved.status_code == 200
        body = saved.json()["branding"]
        assert body["brand_name"] == "Ops Desk"
        assert body["accent_color"] == "#112233"
        assert body["bg_color"] == "#0e1622"
        assert body["preset"] == "custom"

        logo = client.get("/api/settings/logo")
        assert logo.status_code == 200
        assert logo.headers["content-type"].startswith("image/svg+xml")
        assert logo.headers["x-content-type-options"] == "nosniff"
        assert b"<svg" in logo.content
        assert b"<script" not in logo.content.lower()
        default = client.get("/assets/logo.svg")
        assert default.status_code == 200
        assert default.headers["x-content-type-options"] == "nosniff"

    stored = json.loads((node.home / "config.json").read_text(encoding="utf-8"))
    assert stored["branding"]["brand_name"] == "Ops Desk"
    assert "logo.png" not in json.dumps(stored)
    reopened = Node.open(node.home)
    assert reopened.config["branding"]["bg_color"] == "#0e1622"

    with TestClient(create_app(reopened), client=("127.0.0.1", 50000)) as again:
        assert again.get("/api/settings/branding").json()["branding"]["brand_name"] == "Ops Desk"
        reset = again.put("/api/settings/branding", json={"reset": True})
        assert reset.status_code == 200
        restored = reset.json()["branding"]
        assert restored["brand_name"] == "AIMessBot"
        assert restored["preset"] == "midnight-emerald"
        assert restored["accent_color"] == "#1fbf8f"
        bad = again.put("/api/settings/branding", json={"accent_color": "red"})
        assert bad.status_code == 400
        empty = again.put("/api/settings/branding", json={"brand_name": "   "})
        assert empty.status_code == 400
        unknown = again.put("/api/settings/branding", json={"preset": "neon"})
        assert unknown.status_code == 400


def test_custom_logo_upload_serve_and_delete(tmp_path):
    node, client = _client(tmp_path)
    png = _png()
    with client:
        uploaded = client.post(
            "/api/settings/logo",
            files={"file": ("avatar.png", png, "image/png")},
        )
        assert uploaded.status_code == 200
        assert uploaded.json()["branding"]["logo_custom"] is True
        served = client.get("/api/settings/logo")
        assert served.status_code == 200
        assert served.content == png
        assert served.headers["content-type"].startswith("image/png")
        assert served.headers["x-content-type-options"] == "nosniff"
        assert "sandbox" in served.headers["content-security-policy"]
        disposition = served.headers["content-disposition"].lower()
        assert "inline" in disposition
        logo_path = node.home / "branding" / "logo.png"
        assert logo_path.is_file()
        assert png not in (node.home / "config.json").read_bytes()

        svg = client.post(
            "/api/settings/logo",
            files={"file": ("mark.svg", CLEAN_SVG, "image/svg+xml")},
        )
        assert svg.status_code == 200
        served_svg = client.get("/api/settings/logo")
        assert served_svg.headers["content-type"].startswith("image/svg+xml")
        assert b"<script" not in served_svg.content.lower()
        assert b"<rect" in served_svg.content
        assert not logo_path.exists()
        assert (node.home / "branding" / "logo.svg").is_file()

        removed = client.delete("/api/settings/logo")
        assert removed.status_code == 200
        assert removed.json()["branding"]["logo_custom"] is False
        assert not (node.home / "branding" / "logo.svg").exists()
        fallback = client.get("/api/settings/logo")
        assert b"<svg" in fallback.content
        assert client.delete("/api/settings/logo").status_code == 200


def test_logo_rejects_invalid_files(tmp_path):
    _node, client = _client(tmp_path)
    with client:
        html = client.post(
            "/api/settings/logo",
            files={"file": ("page.html", b"<html><script>alert(1)</script></html>", "text/html")},
        )
        assert html.status_code == 400
        assert html.json()["error"] == "invalid_logo"
        script = client.post(
            "/api/settings/logo",
            files={"file": ("evil.svg", SCRIPT_SVG, "image/svg+xml")},
        )
        assert script.status_code == 400
        assert script.json()["error"] == "invalid_logo"
        onload = client.post(
            "/api/settings/logo",
            files={"file": ("evil.svg", ONLOAD_SVG, "image/svg+xml")},
        )
        assert onload.status_code == 400
        huge = client.post(
            "/api/settings/logo",
            files={"file": ("big.png", b"\x89PNG\r\n\x1a\n" + b"A" * (2 * 1024 * 1024), "image/png")},
        )
        assert huge.status_code == 400
        assert huge.json()["error"] in {"invalid_logo", "logo_too_large"}
        missing = client.post("/api/settings/logo")
        assert missing.status_code == 400
        assert client.get("/api/settings/branding").json()["branding"]["logo_custom"] is False


def test_branding_requires_loopback(tmp_path):
    node = Node.initialize(tmp_path / "node", endpoint="http://127.0.0.1:9")
    app = create_app(node)
    with TestClient(app, client=("10.2.2.8", 50000)) as client:
        for path in ("/api/settings/branding", "/api/settings/logo", "/assets/logo.svg"):
            denied = client.get(path)
            assert denied.status_code == 403
            assert denied.json()["error"] == "local_only"
        assert client.put("/api/settings/branding", json={"brand_name": "Nope"}).status_code == 403
        assert client.delete("/api/settings/logo").status_code == 403
        posted = client.post(
            "/api/settings/logo",
            files={"file": ("a.png", _png(), "image/png")},
        )
        assert posted.status_code == 403
