"""Shared guard for loading custom YOLO weights.

ultralytics is an optional dependency (requirements-yolo.txt, AGPL-3.0). Missing weights or a
missing package raise PipelinePending - there is never a stand-in model.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.errors import PipelinePending


def load_yolo(weights: Path, pending_name: str, label: str) -> Any:
    """Load YOLO weights, or raise PipelinePending naming what is missing.

    pending_name: the integration key reported to the UI, e.g. "capacitor_detector_weights".
    label: human wording for the message, e.g. "Capacitor detector".
    """
    if not Path(weights).is_file():
        raise PipelinePending([pending_name], f"{label} weights not found at {weights}.")
    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise PipelinePending(["ultralytics_package"], "ultralytics is not installed.") from exc
    return YOLO(str(weights))
