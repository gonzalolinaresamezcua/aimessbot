"""Owner notification hooks: JSONL event log, webhook, shell command, and SSE."""

from __future__ import annotations

import json
import logging
import subprocess
import threading
from collections import deque

import httpx

from aimessbot.util import utcnow_iso

logger = logging.getLogger("aimessbot.hooks")


class Notifier:
    """Fan-out for owner-facing events.

    The JSONL log always records the event. Webhook and shell delivery follow
    the caller's ``deliver_hooks`` flag, which the node sets from the contact's
    ``notify_owner`` policy. Drafts that need approval always ask for delivery.
    """

    def __init__(self, home, config_getter):
        self.home = home
        self._config_getter = config_getter
        self._subscribers: list[deque] = []
        self._lock = threading.Lock()

    def subscribe(self) -> deque:
        queue: deque = deque(maxlen=200)
        with self._lock:
            self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: deque) -> None:
        with self._lock:
            if queue in self._subscribers:
                self._subscribers.remove(queue)

    def publish(self, event: dict, *, deliver_hooks: bool) -> dict:
        payload = dict(event)
        payload.setdefault("ts", utcnow_iso())
        if str(payload.get("event", "")).startswith("message."):
            payload["untrusted_content"] = True
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        path = self.home / "events.jsonl"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        with self._lock:
            queues = list(self._subscribers)
        for queue in queues:
            queue.append(payload)
        if deliver_hooks:
            self._webhook(payload)
            self._command(payload)
        return payload

    def _webhook(self, event: dict) -> None:
        url = (self._config_getter() or {}).get("webhook_url")
        if not url:
            return
        try:
            response = httpx.post(url, json=event, timeout=10)
            if response.status_code >= 400:
                logger.warning("webhook %s returned %s", url, response.status_code)
        except Exception as exc:
            logger.warning("webhook delivery failed: %s", exc)

    def _command(self, event: dict) -> None:
        command = (self._config_getter() or {}).get("on_message_cmd")
        if not command:
            return
        try:
            subprocess.run(
                command,
                input=json.dumps(event, ensure_ascii=False),
                text=True,
                shell=True,
                timeout=15,
                check=False,
            )
        except Exception as exc:
            logger.warning("on_message_cmd failed: %s", exc)


def should_notify(contact: dict, classification: dict) -> bool:
    mode = contact.get("notify_owner") or "always"
    if mode == "always":
        return True
    if mode == "never":
        return False
    if mode == "digest":
        return False
    if mode == "urgent_only":
        return classification.get("priority") in {"critical", "high"} or classification.get(
            "category"
        ) in {"urgent", "suspicious"}
    return True
