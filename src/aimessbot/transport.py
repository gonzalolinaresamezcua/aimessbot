"""Direct HTTP delivery and the optional relay hook.

The default transport posts envelopes straight to the peer's ``/v1/inbox``.
That works on a LAN address, a public IP, a Tailscale IP, or a Cloudflare
Tunnel URL — anything that is an HTTP endpoint the peer can reach.

QUIC is not bundled (it would add a heavy native dependency). Implement
``deliver(endpoint, envelope) -> DeliveryResult`` in your own module and set
``transport`` in ``config.json`` to ``"package.module:ClassName"``. The class
is constructed with the config dict.

A small built-in relay hook is available as ``transport: "relay"`` with
``relay_url`` set. The relay receives ``POST {relay_url}/v1/relay`` and the
header ``X-Aimess-Destination`` set to the peer endpoint. The relay is
optional infrastructure; it is not a directory and it is not required.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass

import httpx

from aimessbot.errors import ConfigError


@dataclass
class DeliveryResult:
    status_code: int
    body: dict

    def json(self) -> dict:
        return self.body


class HttpTransport:
    """Direct peer-to-peer HTTP. This is the default."""

    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout

    def deliver(self, endpoint: str, envelope: dict) -> DeliveryResult:
        url = endpoint.rstrip("/") + "/v1/inbox"
        response = httpx.post(url, json=envelope, timeout=self.timeout)
        body = _safe_json(response)
        return DeliveryResult(status_code=response.status_code, body=body)


class RelayTransport:
    """Forward an already-sealed envelope through an optional HTTP relay."""

    def __init__(self, relay_url: str, timeout: float = 10.0):
        if not relay_url:
            raise ConfigError("relay transport requires relay_url")
        self.relay_url = relay_url.rstrip("/")
        self.timeout = timeout

    def deliver(self, endpoint: str, envelope: dict) -> DeliveryResult:
        url = self.relay_url + "/v1/relay"
        response = httpx.post(
            url,
            json=envelope,
            headers={"X-Aimess-Destination": endpoint},
            timeout=self.timeout,
        )
        return DeliveryResult(status_code=response.status_code, body=_safe_json(response))


def build_transport(config: dict):
    name = str(config.get("transport") or "http")
    timeout = float(config.get("http_timeout", 10))
    if name == "http":
        return HttpTransport(timeout=timeout)
    if name == "relay":
        return RelayTransport(str(config.get("relay_url") or ""), timeout=timeout)
    if ":" in name:
        module_name, class_name = name.split(":", 1)
        module = importlib.import_module(module_name)
        cls = getattr(module, class_name)
        return cls(config)
    raise ConfigError(
        f"unknown transport {name!r}; use 'http', 'relay', or 'module:Class'"
    )


def _safe_json(response: httpx.Response) -> dict:
    try:
        payload = response.json()
    except Exception:
        return {"ok": False, "error": "non_json_response", "text": response.text[:500]}
    if isinstance(payload, dict):
        return payload
    return {"ok": False, "error": "non_object_response"}
