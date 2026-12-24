"""Per-pipeline runtime state. One pipeline being unavailable never affects another."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class PipelineState:
    name: str
    engine: Any = None
    ready: bool = False
    pending: list[str] = field(default_factory=list)
    detail: str | None = None
    meta: dict = field(default_factory=dict)  # e.g. loaded thresholds
    lock: threading.Lock = field(default_factory=threading.Lock)  # one inference at a time per pipeline
