"""Find the packing box in a live frame and warp it to a fixed-scale top view (OpenCV only, pure).

The capacitor tops are the one feature every box has, so the box is the largest blob of "capacitor-top" pixels
(same colour test as grid_segmenter). Its minimum-area rectangle gives position, size and rotation; the rectangle is
then warped so one cell is `canonical_pitch_px` wide whatever the box's size or angle in the frame. The per-cell
measurement therefore always runs at the scale it was tuned for, and millimetres come from the fitted lattice
pitch afterwards (cell_mm / px), exactly as for a still image.

shortcut: perspective is not corrected (a rectangle, not a homography); fine for a camera looking straight down the
belt, re-check with a tilted camera. Rows are assumed to run along the box's long side.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from app.inspections.box_count.config import LiveLimits
from app.inspections.box_count.grid_segmenter import GridLayout, _top_masks

Vec = tuple[float, float]


@dataclass(frozen=True)
class BoxFind:
    centre: Vec        # frame pixels
    long_px: float     # length of the tops' rectangle along the rows, frame pixels
    short_px: float
    axis: Vec          # unit vector along the rows (image y points down)
    complete: bool     # whole box inside the frame with a margin, and a plausible 1:2 shape


def tops_extent_cells(layout: GridLayout, diameter_over_cell: float) -> tuple[float, float]:
    """(short, long) side of the rectangle spanned by the capacitor tops, in cell pitches."""
    return layout.cols - 1 + diameter_over_cell, layout.rows - 1 + diameter_over_cell


def locate_boxes(rgb: np.ndarray, layout: GridLayout, live: LiveLimits, margin_px: int,
                 ref_axis: Vec | None = None) -> list[BoxFind]:
    """Every box-sized blob of capacitor tops in the frame (several boxes may be in view), largest first."""
    h, w = rgb.shape[:2]
    k = min(1.0, live.locate_width_px / w)
    small = cv2.resize(rgb, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else rgb
    sy, sx = small.shape[:2]
    top, _ = _top_masks(small, layout)
    mask = cv2.morphologyEx((top * 255).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))  # bridge wire cuts
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    ref = ref_axis or (0.0, 1.0)
    found: list[tuple[float, BoxFind]] = []
    for c in contours:
        area = cv2.contourArea(c)
        if area < live.min_box_area_frac * sx * sy:
            continue
        (cx, cy), (rw, rh), angle = cv2.minAreaRect(cv2.convexHull(c))
        short, long_ = sorted((rw, rh))
        if short < 1:
            continue
        a = np.deg2rad(angle if rw >= rh else angle + 90.0)  # direction of the long side
        axis = (float(np.cos(a)), float(np.sin(a)))
        if axis[0] * ref[0] + axis[1] * ref[1] < 0:
            axis = (-axis[0], -axis[1])  # keep row 1 on the same end of the box from frame to frame
        half_x = abs(axis[0]) * long_ / 2 + abs(axis[1]) * short / 2  # half-extent of the rotated rectangle
        half_y = abs(axis[1]) * long_ / 2 + abs(axis[0]) * short / 2
        m = margin_px * k
        inside = cx - half_x >= m and cy - half_y >= m and cx + half_x <= sx - m and cy + half_y <= sy - m
        shape_ok = live.aspect_min <= long_ / short <= live.aspect_max
        found.append((area, BoxFind((cx / k, cy / k), long_ / k, short / k, axis, bool(inside and shape_ok))))
    return [f for _, f in sorted(found, key=lambda p: -p[0])]


def rectify(rgb: np.ndarray, find: BoxFind, layout: GridLayout, diameter_over_cell: float, pitch_px: int) -> np.ndarray:
    """Top view of the box, cell pitch `pitch_px`, one pitch of margin all round. Image y runs along the rows."""
    sc, lc = tops_extent_cells(layout, diameter_over_cell)
    out_w, out_h = int(round((sc + 2) * pitch_px)), int(round((lc + 2) * pitch_px))
    u = np.array(find.axis, np.float32)           # along the rows -> canonical y
    v = np.array([u[1], -u[0]], np.float32)       # across the rows -> canonical x (proper rotation, no mirror)
    c = np.array(find.centre, np.float32)
    a, b = find.long_px / 2, find.short_px / 2
    src = np.array([c - b * v - a * u, c + b * v - a * u, c + b * v + a * u, c - b * v + a * u], np.float32)
    m = pitch_px
    dst = np.array([(m, m), (out_w - m, m), (out_w - m, out_h - m), (m, out_h - m)], np.float32)
    return cv2.warpPerspective(rgb, cv2.getPerspectiveTransform(src, dst), (out_w, out_h), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_REPLICATE)
