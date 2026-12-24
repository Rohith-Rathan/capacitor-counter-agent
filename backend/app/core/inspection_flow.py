"""Request-flow helpers shared by every inspection endpoint (capacitor, box count, ...).

Extracted from api/capacitor.py so a new inspection does not copy them.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from typing import Callable, TypeVar

from app.core.errors import InferenceError, PipelinePending
from app.core.image_input import ImageLimits
from app.core.registry import PipelineState

T = TypeVar("T")


def new_inspection_id() -> str:
    return f"INS-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{secrets.token_hex(2)}"


def image_limits(settings) -> ImageLimits:
    """Upload limits from any settings object exposing the four standard fields."""
    return ImageLimits(settings.max_upload_bytes, settings.max_pixels, settings.min_short_side_px,
                       settings.allowed_formats)


def run_locked(state: PipelineState, fn: Callable[[], T], log: logging.Logger, inspection_id: str) -> T:
    """Run one inference at a time for this pipeline.

    PipelinePending propagates unchanged; any other exception is logged (type only, never image
    data) and re-raised as InferenceError so the client gets a generic message.
    """
    try:
        with state.lock:
            return fn()
    except PipelinePending:
        raise
    except Exception as exc:
        log.error("%s inference failed: %s", inspection_id, type(exc).__name__, exc_info=exc)
        raise InferenceError(type(exc).__name__) from exc
