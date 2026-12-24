"""Reliability checks: flags that make a visible count untrustworthy (pure; masks and pixels only).

Only `counted` bodies are checked for overlap, cut-off, size and resolution; `ambiguous` bodies raise
AMBIGUOUS_DETECTIONS; `excluded` bodies are ignored. Overlap pairs index into the `bodies` list passed in.
"""
from __future__ import annotations

import cv2
import numpy as np

from app.core.schemas import BoxReasonCode as F
from app.inspections.box_count.config import BoxThresholds
from app.inspections.box_count.geometry import extent, intersection_and_union
from app.inspections.box_count.models import Body, BoxRegion, ReliabilityReport

SATURATED_HIGH, SATURATED_LOW = 250, 5  # gray levels counted as blown-out / crushed


def _quality_region(box: BoxRegion | None, shape: tuple[int, int]) -> np.ndarray:
    """Pixels used for blur/exposure: the box mask eroded so the rim is ignored; whole frame without a box."""
    if box is None:
        return np.ones(shape, dtype=bool)
    erode = max(3, min(shape) // 100)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * erode + 1, 2 * erode + 1))
    inner = cv2.erode(box.mask.astype(np.uint8), kernel).astype(bool)
    if inner.any():
        return inner
    return box.mask if box.mask.any() else np.ones(shape, dtype=bool)


def _overlapping_pairs(counted: list[tuple[int, Body]], limit: float) -> list[tuple[int, int, float]]:
    extents = [extent(b.instance.mask) for _, b in counted]
    pairs: list[tuple[int, int, float]] = []
    for a in range(len(counted)):
        for c in range(a + 1, len(counted)):
            if extents[a] is None or extents[c] is None:
                continue
            (i, ba), (j, bc) = counted[a], counted[c]
            both = intersection_and_union(ba.instance.mask, extents[a], bc.instance.mask, extents[c])
            smaller = min(ba.area_px, bc.area_px)
            if both and both[0] and smaller > 0 and both[0] / smaller > limit:
                pairs.append((i, j, both[0] / smaller))
    return pairs


def assess(rgb: np.ndarray, box: BoxRegion | None, bodies: list[Body],
           thresholds: BoxThresholds) -> ReliabilityReport:
    rel, quality = thresholds.reliability, thresholds.quality
    flags: set[F] = set()
    counted = [(i, b) for i, b in enumerate(bodies) if b.status == "counted"]

    # image quality, measured inside the box once it is found
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    region = _quality_region(box, gray.shape)
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F)[region].var())
    pixels = gray[region]
    saturated = float(np.count_nonzero((pixels >= SATURATED_HIGH) | (pixels <= SATURATED_LOW)) / pixels.size)
    if blur_score < quality.min_blur_score or saturated > quality.max_saturated_fraction:
        flags.add(F.IMAGE_QUALITY)

    # box
    if box is None:
        flags.add(F.BOX_NOT_FOUND)
    elif box.touches_border:
        flags.add(F.BOX_NOT_FULLY_VISIBLE)

    # bodies
    if any(b.touches_border for _, b in counted):
        flags.add(F.BODY_CUT_OFF)
    if any(b.status == "ambiguous" for b in bodies):
        flags.add(F.AMBIGUOUS_DETECTIONS)

    pairs = _overlapping_pairs(counted, rel.overlap_max_ratio)
    if pairs:
        flags.add(F.OVERLAP_OCCLUSION)

    areas = [b.area_px for _, b in counted]
    median_area = float(np.median(areas)) if areas else None
    median_body_px = float(np.median(np.sqrt(areas))) if areas else None
    if median_area is not None and len(areas) >= rel.min_n_for_size_stats and median_area > 0:
        if any(a / median_area > rel.area_high_factor or a / median_area < rel.area_low_factor for a in areas):
            flags.add(F.INCONSISTENT_BODY_SIZE)
    if median_body_px is not None and median_body_px < rel.min_body_px:
        flags.add(F.LOW_RESOLUTION)

    return ReliabilityReport(flags=flags, overlapping_pairs=pairs, median_area=median_area,
                             blur_score=blur_score, saturated_fraction=saturated,
                             median_body_px=median_body_px)
