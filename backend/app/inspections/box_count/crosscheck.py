"""YOLO count cross-check for the OpenCV 5 x 10 cell check.

YOLO only counts capacitor bodies; OpenCV still judges size and position. If OpenCV passes a box but YOLO counts a
wrong number, the result is UNCERTAIN (REVIEW) and both verdicts are reported. Without usable weights the check is off
and the result is exactly the OpenCV one.
"""
from __future__ import annotations

import logging
import math
from dataclasses import replace
from pathlib import Path

import numpy as np

from app.core.errors import PipelinePending
from app.core.schemas import BoxReasonCode as F, DetectorVerdict, Status
from app.inspections.box_count.config import BoxThresholds
from app.inspections.box_count.grid_segmenter import Circle, Grid, GridLayout
from app.inspections.box_count.models import CAPACITOR_BODY, Decision, Instance
from app.inspections.box_count.segmenter import YoloSegmenter

log = logging.getLogger("inspection.box_count")


class YoloCounter:
    def __init__(self, segmenter: YoloSegmenter, min_score: float):
        self._segmenter = segmenter
        self.min_score = min_score

    @property
    def device(self) -> str:
        return self._segmenter.device

    def detect(self, rgb: np.ndarray) -> list[Instance]:
        """Every capacitor body YOLO sees, including low-confidence ones (those are not counted)."""
        return [i for i in self._segmenter.segment(rgb) if i.cls == CAPACITOR_BODY]

    def counted(self, instances: list[Instance]) -> int:
        return sum(i.score >= self.min_score for i in instances)

    def count(self, rgb: np.ndarray) -> int:
        return self.counted(self.detect(rgb))


Det = tuple[float, float, float, float]  # centre x, centre y, radius (area-equivalent, from the mask), score


def yolo_detections(counter: YoloCounter, rgb: np.ndarray) -> list[Det]:
    out = []
    for inst in counter.detect(rgb):
        if inst.score >= counter.min_score:
            ys, xs = np.nonzero(inst.mask)  # the mask, not its box: a tilted top is an ellipse, and min(w, h) undersizes it
            out.append((float(xs.mean()), float(ys.mean()), math.sqrt(len(xs) / math.pi), inst.score))
    return out


def _lattice(v: np.ndarray, pitch: float) -> tuple[float, float, np.ndarray] | None:
    """Robust 1-D fit v = v0 + k * pitch: integer index per point, dropping points further than 0.3 pitch from it."""
    v0, keep = float(v[np.argmin(np.abs(v - np.median(v)))]), np.ones(len(v), bool)
    for _ in range(4):
        k = np.round((v - v0) / pitch)
        keep = np.abs(v - (v0 + k * pitch)) < 0.3 * pitch
        if keep.sum() < 3 or np.ptp(k[keep]) == 0:
            return None
        pitch, v0 = (float(t) for t in np.polyfit(k[keep], v[keep], 1))
    return v0, pitch, np.round((v - v0) / pitch)


def yolo_grid(dets: list[Det], layout: GridLayout, min_cells: int = 10) -> Grid | None:
    """The 5 x 10 grid positioned from the detected capacitor centres alone (axis-aligned, like fit_grid's).

    Pitch comes from nearest-neighbour distances, then a least-squares lattice per axis rejects stray detections
    (wires, things outside the box). The window of cols x rows holding the most detections is the box, so a missing
    corner capacitor does not move the grid. None if fewer than `min_cells` detections sit on one lattice.
    shortcut: axis-aligned, no tilt term; a box tilted over a few degrees needs the live path's rectify() first."""
    if len(dets) < min_cells:
        return None
    xy = np.array([d[:2] for d in dets])
    dx, dy = np.abs(xy[:, None, 0] - xy[None, :, 0]), np.abs(xy[:, None, 1] - xy[None, :, 1])
    near = np.hypot(dx, dy) + np.eye(len(xy)) * 1e9
    nn = near.min(1)
    p0 = float(np.median(nn))  # one pitch, give or take the row/column difference
    side = np.where((dy < 0.3 * p0) & (dx > 0.5 * p0), dx, 1e9).min(1)  # nearest neighbour in the same row
    px = float(np.median(side[side < 1e8])) if (side < 1e8).any() else p0
    py = p0
    fx, fy = _lattice(xy[:, 0], px), _lattice(xy[:, 1], py)
    if fx is None or fy is None:
        return None
    (x0, px, cols), (y0, py, rows) = fx, fy
    ok = (np.abs(xy[:, 0] - (x0 + cols * px)) < 0.3 * px) & (np.abs(xy[:, 1] - (y0 + rows * py)) < 0.3 * py)
    best, at = 0, None
    for c0 in range(int(cols[ok].min()), int(cols[ok].max()) - layout.cols + 2):
        for r0 in range(int(rows[ok].min()), int(rows[ok].max()) - layout.rows + 2):
            n = int((ok & (cols >= c0) & (cols < c0 + layout.cols) & (rows >= r0) & (rows < r0 + layout.rows)).sum())
            if n > best:
                best, at = n, (c0, r0)
    if at is None or best < min_cells:
        return None
    return Grid(x0 + at[0] * px, y0 + at[1] * py, px, py)


def yolo_circles(dets: list[Det], grid: Grid, layout: GridLayout) -> list[Circle | None]:
    """One circle per cell (row-major) from the best detection whose centre is in that cell; none -> None (MISSING).

    Position and size rules stay in cells.py, so tolerances are the same as for the OpenCV detector."""
    out: list[Det | None] = [None] * (layout.rows * layout.cols)
    for cx, cy, r, score in dets:
        col, row = round((cx - grid.x0) / grid.px), round((cy - grid.y0) / grid.py)
        if not (0 <= row < layout.rows and 0 <= col < layout.cols):
            continue
        if abs(cx - (grid.x0 + col * grid.px)) > 0.5 * grid.px or abs(cy - (grid.y0 + row * grid.py)) > 0.5 * grid.py:
            continue
        n = row * layout.cols + col
        if out[n] is None or score > out[n][3]:
            out[n] = (cx, cy, r, score)
    return [o[:3] if o else None for o in out]


def load_counter(weights: Path, imgsz: int, thresholds: BoxThresholds) -> YoloCounter | None:
    """None (cross-check off) when ultralytics or the weights are missing or broken; never raises."""
    try:
        segmenter = YoloSegmenter.from_thresholds(weights, imgsz, thresholds)
        segmenter.segment(np.full((imgsz // 2, imgsz // 2, 3), 255, np.uint8))  # first GPU call is slow: pay it at startup
    except PipelinePending as exc:
        log.warning("YOLO cross-check off: %s", exc)
        return None
    except Exception:
        log.exception("YOLO cross-check off: weights failed to load")
        return None
    return YoloCounter(segmenter, thresholds.detection.instance_accept_min_score)


def cross_check(decision: Decision, yolo_count: int | None, expected: int) -> tuple[Decision, list[DetectorVerdict]]:
    """Final decision plus one verdict per detector. YOLO judges the count only: PASS iff it counts `expected`."""
    verdicts = [DetectorVerdict(detector="opencv", status=decision.status, count=decision.detected_count,
                                reason=decision.reason)]
    if yolo_count is None:
        return decision, verdicts
    yolo_ok = yolo_count == expected
    verdicts.append(DetectorVerdict(
        detector="yolo", status=Status.PASS if yolo_ok else Status.FAIL, count=yolo_count,
        reason=f"YOLO counted {yolo_count} of {expected} capacitors." + ("" if yolo_ok else " The count is wrong.")))
    opencv_count = decision.detected_count
    if decision.status != Status.PASS or yolo_ok:  # only a PASS is ever downgraded; a FAIL or REVIEW already stops the box
        return decision, verdicts
    reason = (f"OpenCV and YOLO disagree: OpenCV counted {opencv_count} of {expected} and passes the box; "
              f"YOLO counted {yolo_count} and says the count is wrong. Check the box manually.")
    return replace(decision, status=Status.UNCERTAIN, reason_code=F.DETECTOR_DISAGREE, reason=reason), verdicts
