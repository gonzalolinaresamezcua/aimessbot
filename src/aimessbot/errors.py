"""Error types raised by the node and the CLI."""

from __future__ import annotations


class AimessError(Exception):
    """Base class for expected AIMessBot failures."""


class ProtocolError(AimessError):
    """A peer envelope or invite failed validation."""

    def __init__(self, reason: str, status_code: int = 400):
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


class ConfigError(AimessError):
    """Local configuration or CLI input is invalid."""


class NotFoundError(AimessError):
    """A local record (contact, draft, message) does not exist."""


class TemporaryError(AimessError):
    """The peer is unreachable or asked us to retry."""


class PermanentError(AimessError):
    """The peer rejected the envelope. Retrying will not help."""
