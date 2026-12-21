"""Outbox backoff.

Attempt 1 waits ``base`` seconds, then the wait doubles until ``cap``.
A base of 0 disables the wait so tests can flush immediately.
"""

from __future__ import annotations


def compute_backoff_seconds(attempt: int, base: float, cap: float) -> float:
    if attempt < 1:
        attempt = 1
    delay = float(base) * (2 ** (attempt - 1))
    if delay > cap:
        return float(cap)
    return delay
