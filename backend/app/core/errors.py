"""Shared exceptions. Mapped to the InspectionError envelope in core/http_errors.py."""
from __future__ import annotations


class PipelinePending(Exception):
    """A required model/integration is not available. Reported as pending, never faked."""

    def __init__(self, pending: list[str], message: str | None = None):
        self.pending = pending
        super().__init__(message or f"Integration pending: {', '.join(pending)}")


class InferenceError(Exception):
    """Unexpected failure while running a model. Details are logged, never returned."""
