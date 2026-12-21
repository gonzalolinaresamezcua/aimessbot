"""Loopback control plane and dashboard JSON API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from aimessbot.node import Node
from aimessbot.server import create_app


def test_dashboard_and_local_api(tmp_path):
    node = Node.initialize(tmp_path / "node", endpoint="http://127.0.0.1:9")
    app = create_app(node)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "AIMessBot" in page.text
        assert "Chat" in page.text
        assert "Inbox" in page.text
        assert "Settings" in page.text
        assert "Send as owner" in page.text
        assert "queued, sent, delivered, or read" in page.text
        assert "/api/settings/logo" in page.text
        status = client.get("/api/status")
        assert status.status_code == 200
        assert status.json()["node_id"] == node.identity.node_id
        assert client.get("/api/inbox").json()["messages"] == []
        assert client.get("/api/contacts").json()["contacts"] == []
        assert client.get("/api/drafts").json()["drafts"] == []
        assert client.get("/api/invites").json()["ok"] is True


def test_control_plane_rejects_non_loopback_clients(tmp_path):
    node = Node.initialize(tmp_path / "node", endpoint="http://127.0.0.1:9")
    app = create_app(node)
    with TestClient(app, client=("10.1.1.8", 50000)) as client:
        denied = client.get("/api/inbox")
        assert denied.status_code == 403
        assert denied.json()["error"] == "local_only"
        page = client.get("/")
        assert page.status_code == 403
        health = client.get("/v1/health")
        assert health.status_code == 200
        assert health.json()["node_id"] == node.identity.node_id
