"""v2 OpenCV check: is there really a white capacitor top inside each YOLO circle? No grid, so any number of capacitors works.

Per circle: wire pixels (yellow, black) are removed; what is left must be white (capacitor top, not cardboard or floor),
and the white area with the wire gaps closed must be a filled round disc. A circle that fails is not a capacitor top (a
missing capacitor shows no white cap) and is not counted. Pure: pixels in, verdicts out.

shortcut: limits are tuned on a few hand-held photos, not on the production camera; recalibrate on real frames.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from app.inspections.box_count.grid_segmenter import GridLayout, _top_masks

Det = tuple[float, float, float, float]  # centre x, centre y, radius, score (crosscheck.yolo_detections)

MIN_VISIBLE = 0.15   # share of the circle left once wires are removed; less than that proves nothing either way
MIN_WHITE = 0.75     # share of the visible (non-wire) pixels that must look like a white capacitor top
MIN_ROUND = 0.80     # white area (wire gaps closed) / area of the smallest circle around it
MIN_FILLED = 0.60    # white area (wire gaps closed) / area of the YOLO circle
EDGE_PX = 2          # wire mask growth, pixels
DUPLICATE = 0.6      # two detections closer than this many radii are one capacitor


@dataclass(frozen=True)
class CapCheck:
    x: float
    y: float
    r: float
    ok: bool
    white: float   # share of visible pixels that are white
    round_: float  # roundness of the white area


def dedupe(dets: list[Det]) -> list[Det]:
    """Strongest first; a weaker detection sitting on a stronger one is dropped, so one capacitor is never counted twice."""
    kept: list[Det] = []
    for d in sorted(dets, key=lambda d: -d[3]):
        if all(math.hypot(d[0] - k[0], d[1] - k[1]) >= DUPLICATE * min(d[2], k[2]) for k in kept):
            kept.append(d)
    return kept


def wire_mask(rgb: np.ndarray, layout: GridLayout | None = None) -> np.ndarray:
    """Yellow wire pixels plus black wire / shadow pixels, grown a little: a wire's blurred edge is neither white nor wire."""
    g = layout or GridLayout()
    usable = _top_masks(rgb, g)[1]
    lab_l = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)[..., 0]
    raw = ((usable == 0) | (lab_l <= g.lab_l_min)).astype(np.uint8)
    return cv2.dilate(raw, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * EDGE_PX + 1,) * 2)).astype(bool)


def check_caps(rgb: np.ndarray, dets: list[Det], layout: GridLayout | None = None) -> list[CapCheck]:
    g = layout or GridLayout()
    top = _top_masks(rgb, g)[0] > 0
    wire = wire_mask(rgb, g)
    h, w = top.shape
    out: list[CapCheck] = []
    for cx, cy, r, _ in dedupe(dets):
        x0, y0, x1, y1 = max(0, int(cx - r)), max(0, int(cy - r)), min(w, int(cx + r) + 2), min(h, int(cy + r) + 2)
        yy, xx = np.ogrid[y0:y1, x0:x1]
        disc = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
        t, wr = top[y0:y1, x0:x1], wire[y0:y1, x0:x1]
        seen = disc & ~wr  # the circle with the wires taken out
        visible = seen.sum() / max(disc.sum(), 1)
        white = float((t & seen).sum() / max(seen.sum(), 1))
        # wire gaps closed: wire pixels that sit inside the cap do not break its outline
        filled = ((t | wr) & disc).astype(np.uint8)
        filled = cv2.morphologyEx(filled, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(filled)
        round_, area = 0.0, 0
        if n > 1:
            best = 1 + int(stats[1:, cv2.CC_STAT_AREA].argmax())
            area = int(stats[best, cv2.CC_STAT_AREA])
            pts = cv2.findNonZero((labels == best).astype(np.uint8))
            (_, _), enc = cv2.minEnclosingCircle(pts)
            round_ = area / max(math.pi * enc * enc, 1.0)
        ok = visible >= MIN_VISIBLE and white >= MIN_WHITE and round_ >= MIN_ROUND and area >= MIN_FILLED * disc.sum()
        out.append(CapCheck(cx, cy, r, bool(ok), white, round_))
    return out
