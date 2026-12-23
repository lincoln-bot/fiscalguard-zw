"""Exceptions shared by invoice extraction and the UI."""


class InvalidDocument(ValueError):
    """An upload that cannot be rendered for either extraction mode."""


class VisionError(RuntimeError):
    """A provider failure safe to display without raw SDK payloads."""

    def __init__(self, provider, status, message):
        self.status = status
        self.message = message
        code = f"{status} " if status else ""
        super().__init__(f"{provider} API Error: {code}{message}")


class AuditConflict(RuntimeError):
    """The receipt changed while a fresh scan was in progress."""
