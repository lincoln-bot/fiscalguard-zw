"""Exceptions shared by invoice extraction and the UI."""


class InvalidDocument(ValueError):
    """An upload that cannot be rendered for either extraction mode."""


class VisionError(RuntimeError):
    """A provider failure safe to display without raw SDK payloads."""

    def __init__(self, provider, status, message):
        self.provider = provider
        self.status = status
        self.message = message
        code = f"{status} " if status else ""
        super().__init__(f"{provider} API Error: {code}{message}")

    @classmethod
    def from_attempts(cls, failures):
        """Keep the primary HTTP status and report distinct fallback errors."""
        _, primary = failures[0]
        seen = {str(primary)}
        messages = [primary.message]
        for model, error in failures[1:]:
            if str(error) not in seen:
                messages.append(f"{model}: {error}")
                seen.add(str(error))
        return cls(primary.provider, primary.status, " | ".join(messages))


class AuditConflict(RuntimeError):
    """The receipt changed while a fresh scan was in progress."""
