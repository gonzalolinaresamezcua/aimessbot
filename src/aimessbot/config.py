"""Node configuration stored in ``config.json`` with environment overrides."""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse

from aimessbot.errors import ConfigError

DEFAULT_CONFIG: dict = {
    "listen_host": "127.0.0.1",
    "listen_port": 8787,
    "public_endpoint": "http://127.0.0.1:8787",
    "webhook_url": None,
    "on_message_cmd": None,
    "chunk_size": 262144,
    "max_chunk_bytes": 16 * 1024 * 1024,
    "retry_base_seconds": 2,
    "retry_max_seconds": 300,
    "max_attempts": 20,
    "http_timeout": 10,
    "transport": "http",
    "relay_url": None,
}

ENV_OVERRIDES = {
    "AIMESS_WEBHOOK_URL": "webhook_url",
    "AIMESS_ON_MESSAGE_CMD": "on_message_cmd",
    "AIMESS_LISTEN_HOST": "listen_host",
    "AIMESS_TRANSPORT": "transport",
    "AIMESS_RELAY_URL": "relay_url",
}


def default_home() -> Path:
    raw = os.environ.get("AIMESS_HOME", "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".aimessbot"


def config_path(home: Path) -> Path:
    return home / "config.json"


def apply_endpoint(config: dict, endpoint: str, listen: str | None = None) -> dict:
    parsed = urlparse(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigError(f"endpoint must be an http(s) URL, got {endpoint!r}")
    config["public_endpoint"] = endpoint.rstrip("/")
    if listen:
        host, port = _split_host_port(listen)
        config["listen_host"] = host
        config["listen_port"] = port
    else:
        config["listen_host"] = parsed.hostname
        config["listen_port"] = parsed.port or (443 if parsed.scheme == "https" else 80)
    return config


def _split_host_port(value: str) -> tuple[str, int]:
    if ":" not in value:
        raise ConfigError("listen address must look like 127.0.0.1:8787")
    host, _, port_text = value.rpartition(":")
    try:
        port = int(port_text)
    except ValueError as exc:
        raise ConfigError(f"invalid listen port in {value!r}") from exc
    if not host or port < 1 or port > 65535:
        raise ConfigError(f"invalid listen address {value!r}")
    return host, port


def load_config(home: Path) -> dict:
    path = config_path(home)
    config = dict(DEFAULT_CONFIG)
    if path.is_file():
        stored = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(stored, dict):
            raise ConfigError("config.json must contain an object")
        config.update(stored)
    for env_name, key in ENV_OVERRIDES.items():
        if os.environ.get(env_name):
            config[key] = os.environ[env_name]
    if os.environ.get("AIMESS_LISTEN_PORT"):
        config["listen_port"] = int(os.environ["AIMESS_LISTEN_PORT"])
    config["listen_port"] = int(config["listen_port"])
    config["chunk_size"] = int(config["chunk_size"])
    config["max_chunk_bytes"] = int(config["max_chunk_bytes"])
    config["retry_base_seconds"] = float(config["retry_base_seconds"])
    config["retry_max_seconds"] = float(config["retry_max_seconds"])
    config["max_attempts"] = int(config["max_attempts"])
    config["http_timeout"] = float(config["http_timeout"])
    if config["chunk_size"] < 1:
        raise ConfigError("chunk_size must be positive")
    return config


def save_config(home: Path, config: dict) -> Path:
    path = config_path(home)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path
