"""CLI help, init, inbox JSON, and the self-checking demo."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(*args: str, home: Path | None = None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    if home is not None:
        env["AIMESS_HOME"] = str(home)
    return subprocess.run(
        [sys.executable, "-m", "aimessbot", *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_help_lists_the_operational_commands():
    result = _run("--help")
    assert result.returncode == 0
    for name in (
        "init",
        "start",
        "status",
        "invite",
        "contacts",
        "send",
        "inbox",
        "thread",
        "search",
        "drafts",
        "approve",
        "reject",
        "audit",
        "demo",
    ):
        assert name in result.stdout


def test_init_status_and_invite_json(tmp_path):
    home = tmp_path / "home"
    init = _run("init", "--endpoint", "http://127.0.0.1:8765", "--home", str(home))
    assert init.returncode == 0, init.stderr
    assert "initialized am_" in init.stdout
    status = _run("status", "--json", "--home", str(home))
    assert status.returncode == 0, status.stderr
    payload = json.loads(status.stdout)
    assert payload["node_id"].startswith("am_")
    assert payload["public_endpoint"] == "http://127.0.0.1:8765"
    invite = _run("invite", "create", "--json", "--uses", "1", "--expires-in", "1h", "--home", str(home))
    assert invite.returncode == 0, invite.stderr
    token = json.loads(invite.stdout)
    assert token["uri"].startswith("aimess://invite/")
    inbox = _run("inbox", "--unread", "--json", "--home", str(home))
    assert inbox.returncode == 0, inbox.stderr
    assert json.loads(inbox.stdout)["messages"] == []


def test_demo_command():
    result = _run("demo")
    assert result.returncode == 0, result.stderr + result.stdout
    assert "AIMessBot demo: PASS" in result.stdout
    assert "PASS unknown peer rejected" in result.stdout
