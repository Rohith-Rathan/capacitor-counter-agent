"""Pipeline value types for the box-count inspection (data-model.md, pipeline entities).

Reliability flags reuse BoxReasonCode from core/schemas.py; there is no second enum.
Classes holding numpy masks use eq=False: array equality is ambiguous and never needed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from app.core.schemas import BoxReasonCode, Status

CAPACITOR_BODY = "capacitor_body"
PACKING_BOX = "packing_box"
EMPTY_SLOT = "empty_slot"  # grid segmenter only: a slot with no capacitor evidence (never counted)

OK, MISSING, MISALIGNED, SIZE_ANOMALY, REVIEW = "OK", "MISSING", "MISALIGNED", "SIZE_ANOMALY", "REVIEW"
CELL_STATUSES = (OK, MISSING, MISALIGNED, SIZE_ANOMALY, REVIEW)
CellStatus = Literal["OK", "MISSING", "MISALIGNED", "SIZE_ANOMALY", "REVIEW"]

BodyStatus = Literal["counted", "ambiguous", "excluded"]
ExcludeReason = Literal["outside_box", "duplicate", "too_small", "wire_like"]


@dataclass(frozen=True)
class Cell:
    """One grid cell of the OpenCV check. row/col are 1-based; box is (x1, y1, x2, y2) in working-image pixels
    (the found circle, or the nominal cell when nothing was found)."""

    row: int
    col: int
    status: CellStatus
    diameter_mm: float | None
    shift_mm: float | None
    box: tuple[int, int, int, int]


@dataclass(frozen=True, eq=False)
class Instance:
    """Raw segmenter output. mask: bool[H, W] at working-image size; box: (x1, y1, x2, y2)."""

    cls: str
    score: float
    mask: np.ndarray
    box: tuple[int, int, int, int]


@dataclass(frozen=True, eq=False)
class BoxRegion:
    mask: np.ndarray
    score: float
    touches_border: bool


@dataclass(frozen=True, eq=False)
class Body:
    instance: Instance
    area_px: int
    aspect_ratio: float
    solidity: float
    touches_border: bool
    status: BodyStatus
    exclude_reason: ExcludeReason | None = None


@dataclass
class ReliabilityReport:
    flags: set[BoxReasonCode] = field(default_factory=set)
    overlapping_pairs: list[tuple[int, int, float]] = field(default_factory=list)
    median_area: float | None = None
    blur_score: float = 0.0
    saturated_fraction: float = 0.0
    median_body_px: float | None = None


@dataclass
class Evidence:
    box: BoxRegion | None
    bodies: list[Body]
    reliability: ReliabilityReport
    elapsed_ms: int = 0
    empty_slots: list[Instance] = field(default_factory=list)


@dataclass(frozen=True)
class Decision:
    status: Status
    reason_code: BoxReasonCode
    detected_count: int | None  # cells holding a capacitor (OK + misaligned + size anomaly); None without a grid
    cell_counts: dict[str, int]
    reason: str
