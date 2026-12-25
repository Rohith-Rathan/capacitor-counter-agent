"""Per-cell rules of the grid plan (pure, no I/O). Pixels in, millimetres out.

Order matters and is the whole rule set:
  no circle, or radius below the occupancy limit (< 50% of the expected area, 9.9 mm)  -> MISSING
  centre shift above 30% of the expected diameter (8.4 mm)                              -> MISALIGNED
  diameter outside 28 mm +-10% (25.2 - 30.8 mm)                                         -> SIZE_ANOMALY
  shift or diameter inside the limits but within the review margin of one                -> REVIEW
  otherwise                                                                             -> OK
A cell that is both shifted and mis-sized is reported MISALIGNED; either way the box fails.
Measurements carry about +-1 px of error, so a value that only just passes is not trusted (REVIEW). After
classification, a cell that would be OK or MISSING but sits where a neighbouring circle overlaps it is also REVIEW: one
overlap must not be reported as a missing capacitor, nor hide behind a clean-looking neighbour.
"""
from __future__ import annotations

import math
from dataclasses import replace

import cv2
import numpy as np

from app.inspections.box_count.config import CellLimits
from app.inspections.box_count.grid_segmenter import Circle, Grid, GridLayout
from app.inspections.box_count.models import MISALIGNED, MISSING, OK, REVIEW, SIZE_ANOMALY, Cell, CellStatus


def classify_cell(diameter_mm: float | None, shift_mm: float | None, lim: CellLimits) -> CellStatus:
    if diameter_mm is None or shift_mm is None or diameter_mm / 2 < lim.min_radius_mm:
        return MISSING
    if shift_mm > lim.max_shift_mm:
        return MISALIGNED
    low, high = lim.diameter_range_mm
    if not low <= diameter_mm <= high:
        return SIZE_ANOMALY
    near = (shift_mm > lim.max_shift_mm - lim.shift_review_margin_mm
            or diameter_mm < low + lim.diameter_review_margin_mm or diameter_mm > high - lim.diameter_review_margin_mm)
    return REVIEW if near else OK


def _flag_overlaps(cells: list[Cell], circles: list[Circle | None], grid: Grid, layout: GridLayout,
                   lim: CellLimits, centre) -> list[Cell]:
    """OK/MISSING cells touched by an overlapping neighbour circle become REVIEW. Clear failures keep their label."""
    r_nominal = lim.diameter_mm / 2 * (grid.px + grid.py) / 2 / lim.cell_mm  # px
    found = {i: c for i, c in enumerate(circles) if c is not None and cells[i].status != MISSING}
    flagged: set[int] = set()
    for i, (x, y, r) in found.items():
        row, col = divmod(i, layout.cols)
        for nr in range(max(0, row - 1), min(layout.rows, row + 2)):
            for nc in range(max(0, col - 1), min(layout.cols, col + 2)):
                j = nr * layout.cols + nc
                if j == i:
                    continue
                if j in found:  # two real circles overlapping
                    xj, yj, rj = found[j]
                    if j > i and math.hypot(x - xj, y - yj) < lim.overlap_review_ratio * (r + rj):
                        flagged |= {i, j}
                else:  # this circle reaches into a cell that read empty
                    nx, ny = centre(nr, nc)
                    if math.hypot(x - nx, y - ny) < lim.overlap_review_ratio * (r + r_nominal):
                        flagged.add(j)
    return [replace(c, status=REVIEW) if n in flagged and c.status in (OK, MISSING) else c for n, c in enumerate(cells)]


def _perspective(circles: list[Circle | None], grid: Grid, layout: GridLayout) -> np.ndarray | None:
    """Homography from (col, row) to image pixels, fitted to the found centres (RANSAC, so a shifted capacitor is an
    outlier, not part of the grid). A camera that is not square-on makes the near rows bigger and the pitch uneven; a
    uniform grid then reads near capacitors as oversized and drifts off the true centres. None when there is too little
    to fit or the fit strays from the uniform grid by half a pitch: the caller then uses the uniform grid."""
    pts = [(n % layout.cols, n // layout.cols, c[0], c[1]) for n, c in enumerate(circles) if c is not None]
    if len(pts) < 12 or len({p[0] for p in pts}) < 3 or len({p[1] for p in pts}) < 3:
        return None
    src, dst = np.float32([p[:2] for p in pts]), np.float32([p[2:] for p in pts])
    h, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 0.15 * min(grid.px, grid.py))
    if h is None or inliers.sum() < 0.6 * len(pts):
        return None
    for r in range(layout.rows):
        for c in range(layout.cols):
            x, y = _project(h, c, r)
            if math.hypot(x - (grid.x0 + c * grid.px), y - (grid.y0 + r * grid.py)) > 0.5 * min(grid.px, grid.py):
                return None
    return h


def _project(h: np.ndarray, col: float, row: float) -> tuple[float, float]:
    x, y, w = h @ (col, row, 1.0)
    return x / w, y / w


def build_cells(grid: Grid, circles: list[Circle | None], layout: GridLayout, lim: CellLimits) -> list[Cell]:
    """Row-major cells. One cell is `lim.cell_mm` wide and tall: the scale comes from the local cell pitch when the
    centres fit a perspective grid, else from the uniform fitted pitch."""
    h = _perspective(circles, grid, layout)

    def centre(row: int, col: int) -> tuple[float, float]:
        return _project(h, col, row) if h is not None else (grid.x0 + col * grid.px, grid.y0 + row * grid.py)

    def mm_per_px(row: int, col: int) -> tuple[float, float]:
        if h is None:
            return lim.cell_mm / grid.px, lim.cell_mm / grid.py
        (xa, ya), (xb, yb) = (_project(h, col - 0.5, row), _project(h, col + 0.5, row))
        (xc, yc), (xd, yd) = (_project(h, col, row - 0.5), _project(h, col, row + 0.5))
        return lim.cell_mm / math.hypot(xb - xa, yb - ya), lim.cell_mm / math.hypot(xd - xc, yd - yc)

    out: list[Cell] = []
    for n, circle in enumerate(circles):
        row, col = divmod(n, layout.cols)
        nx, ny = centre(row, col)
        mm_x, mm_y = mm_per_px(row, col)
        if circle is None:
            diameter = shift = None
            box = (int(nx - grid.px / 2), int(ny - grid.py / 2), int(nx + grid.px / 2), int(ny + grid.py / 2))
        else:
            x, y, r = circle
            diameter = 2 * r * (mm_x + mm_y) / 2
            shift = math.hypot((x - nx) * mm_x, (y - ny) * mm_y)
            box = (int(x - r), int(y - r), int(x + r), int(y + r))
        out.append(Cell(row + 1, col + 1, classify_cell(diameter, shift, lim), diameter, shift, box))
    return _flag_overlaps(out, circles, grid, layout, lim, centre)
