"""Pipeline value types for the capacitor inspection (data-model.md, pipeline entities)."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum

from app.core.schemas import ConfidenceDetail, ReasonCode, Status


@dataclass(frozen=True)
class OcrLine:
    text: str
    score: float
    polygon: tuple[tuple[float, float], ...] = ()
    rotation: int = 0

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        if not self.polygon:
            return (0.0, 0.0, 0.0, 0.0)
        xs = [p[0] for p in self.polygon]
        ys = [p[1] for p in self.polygon]
        return (min(xs), min(ys), max(xs), max(ys))


class ReadingKind(str, Enum):
    SIMPLE = "SIMPLE"
    COMPOUND = "COMPOUND"


@dataclass(frozen=True)
class MfdReading:
    value: Decimal
    kind: ReadingKind
    raw_text: str
    score: float
    candidate_index: int = 0
    rotation: int = 0
    bbox: tuple[float, float, float, float] | None = None  # source text region (working-image px)
    verified: bool = True  # False: first-pass read that the zoomed second read did not confirm


@dataclass(frozen=True)
class CapacitorCandidate:
    box: tuple[int, int, int, int]  # x1, y1, x2, y2 in working-image pixels
    score: float | None  # None when no detector ran (ocr_only)


@dataclass
class Evidence:
    candidates: list[CapacitorCandidate]
    readings: list[MfdReading]
    locator_required: bool  # True in yolo mode: a located capacitor is needed
    capacitor_verified: bool
    ocr_passes: int = 0
    elapsed_ms: int = 0
    time_budget_hit: bool = False


@dataclass(frozen=True)
class Decision:
    status: Status
    reason_code: ReasonCode
    reason: str
    detected_value: Decimal | None
    confidence: float | None
    confidence_detail: ConfidenceDetail = field(default_factory=ConfidenceDetail)
