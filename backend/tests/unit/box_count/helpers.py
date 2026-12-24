"""Builders for Spec 002 unit tests: SYNTHETIC masks and evidence made inside the tests.

They exercise rules and geometry only. Nothing here is detector output, so passing tests built on
them says nothing about counting accuracy (that comes from the calibration report).

Interface these tests fix for the implementation (T013-T020):
  models.py       Instance, BoxRegion, Body, ReliabilityReport, Evidence, Decision, CAPACITOR_BODY, PACKING_BOX
  config.py       BoxThresholds(detection, wire_filter, reliability, quality, calibrated, calibration, note) with
                  groups DetectionLimits / WireFilterLimits / ReliabilityLimits / QualityLimits, BoxCalibration
  bodies.py       select_box(instances, thresholds) -> BoxRegion | None
                  build_bodies(instances, box, thresholds) -> list[Body]
  reliability.py  assess(rgb, box, bodies, thresholds) -> ReliabilityReport   (flags are BoxReasonCode members)
  decision.py     decide_count(evidence, expected_quantity) -> Decision
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from app.core.schemas import BoxReasonCode
from app.inspections.box_count.config import (
    BoxThresholds,
    DetectionLimits,
    QualityLimits,
    ReliabilityLimits,
    WireFilterLimits,
)
from app.inspections.box_count.models import (
    CAPACITOR_BODY,
    PACKING_BOX,
    Body,
    BoxRegion,
    Evidence,
    Instance,
    ReliabilityReport,
)

FRAME = (200, 200)  # (height, width)
BOX_RECT = (10, 10, 190, 190)  # x1, y1, x2, y2 (exclusive)


# ----------------------------------------------------------------------------------- masks
def blank(shape=FRAME) -> np.ndarray:
    return np.zeros(shape, dtype=bool)


def disc(cx: int, cy: int, r: int, shape=FRAME) -> np.ndarray:
    yy, xx = np.ogrid[: shape[0], : shape[1]]
    return (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r


def rect(x1: int, y1: int, x2: int, y2: int, shape=FRAME) -> np.ndarray:
    m = blank(shape)
    m[y1:y2, x1:x2] = True
    return m


def plus(cx: int, cy: int, arm: int, thick: int = 3, shape=FRAME) -> np.ndarray:
    """Two thin crossing strokes: roughly square extent, very low solidity (a tangle of wire)."""
    h = thick // 2
    return rect(cx - arm, cy - h, cx + arm, cy + h + 1, shape) | rect(cx - h, cy - arm, cx + h + 1, cy + arm, shape)


def bbox(mask: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(mask)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


# ------------------------------------------------------------------------------ pipeline pieces
def inst(mask: np.ndarray, score: float = 0.9, cls: str = CAPACITOR_BODY) -> Instance:
    return Instance(cls=cls, score=score, mask=mask, box=bbox(mask))


def box_inst(mask: np.ndarray | None = None, score: float = 0.95) -> Instance:
    return inst(rect(*BOX_RECT) if mask is None else mask, score, PACKING_BOX)


def region(mask: np.ndarray | None = None, score: float = 0.95, touches_border: bool = False) -> BoxRegion:
    return BoxRegion(mask=rect(*BOX_RECT) if mask is None else mask, score=score, touches_border=touches_border)


def body(mask: np.ndarray, status: str = "counted", score: float = 0.9, exclude_reason: str | None = None,
         touches_border: bool = False) -> Body:
    """A Body with only the fields reliability/decision read; shape metrics are not under test there."""
    return Body(instance=inst(mask, score), area_px=int(mask.sum()), aspect_ratio=1.0, solidity=1.0,
                touches_border=touches_border, status=status, exclude_reason=exclude_reason)


def discs(n: int, r: int = 8, cols: int = 5, x0: int = 30, y0: int = 30, pitch: int = 28, **kw) -> list[Body]:
    """n well-separated counted bodies on a grid inside the box."""
    return [body(disc(x0 + (i % cols) * pitch, y0 + (i // cols) * pitch, r), **kw) for i in range(n)]


# ------------------------------------------------------------------------------------ thresholds
def make_thresholds(**groups: dict) -> BoxThresholds:
    """Valid test thresholds; pass e.g. reliability={"overlap_max_ratio": 0.5} to override one limit."""
    base = BoxThresholds(
        detection=DetectionLimits(box_min_score=0.5, instance_accept_min_score=0.6,
                                  instance_ambiguous_floor=0.3, dedupe_mask_iou=0.7),
        wire_filter=WireFilterLimits(body_min_area_frac=0.002, wire_max_aspect_ratio=4.0,
                                     wire_min_solidity=0.6),
        reliability=ReliabilityLimits(overlap_max_ratio=0.3, area_low_factor=0.5, area_high_factor=1.6,
                                      min_n_for_size_stats=5, edge_margin_px=3, min_body_px=12),
        quality=QualityLimits(min_blur_score=20.0, max_saturated_fraction=0.2),
    )
    return replace(base, **{g: replace(getattr(base, g), **vals) for g, vals in groups.items()})


# ------------------------------------------------------------------------------------- images
def sharp_rgb(shape=FRAME, seed: int = 0) -> np.ndarray:
    """High-frequency noise: a 'sharp, well exposed' frame (Laplacian variance in the thousands)."""
    return np.random.default_rng(seed).integers(60, 200, (*shape, 3), dtype=np.uint8)


# ------------------------------------------------------------------------------------ evidence
_TINY = disc(5, 5, 2, (10, 10))


def evidence(n: int = 50, *, scores: list[float] | None = None, box_score: float | None = 0.95,
             flags=(), ambiguous: int = 0, excluded: int = 0) -> Evidence:
    """Evidence for decide_count: n counted bodies, plus optional ambiguous/excluded ones.

    box_score=None means no box region was found.
    """
    counted = scores if scores is not None else [0.9] * n
    bodies = [body(_TINY, "counted", s) for s in counted]
    bodies += [body(_TINY, "ambiguous", 0.4) for _ in range(ambiguous)]
    bodies += [body(_TINY, "excluded", 0.8, "wire_like") for _ in range(excluded)]
    box = None if box_score is None else region(score=box_score)
    return Evidence(box=box, bodies=bodies, reliability=ReliabilityReport(flags=set(flags)))


F = BoxReasonCode  # short alias for flags in tests
