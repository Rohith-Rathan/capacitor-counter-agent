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
                   lim: CellLimits) -> list[Cell]:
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
                    nx, ny = grid.x0 + nc * grid.px, grid.y0 + nr * grid.py
                    if math.hypot(x - nx, y - ny) < lim.overlap_review_ratio * (r + r_nominal):
                        flagged.add(j)
    return [replace(c, status=REVIEW) if n in flagged and c.status in (OK, MISSING) else c for n, c in enumerate(cells)]


def build_cells(grid: Grid, circles: list[Circle | None], layout: GridLayout, lim: CellLimits) -> list[Cell]:
    """Row-major cells. Scale is taken from the fitted pitch: one cell is `lim.cell_mm` wide and tall."""
    mm_x, mm_y = lim.cell_mm / grid.px, lim.cell_mm / grid.py
    out: list[Cell] = []
    for n, circle in enumerate(circles):
        row, col = divmod(n, layout.cols)
        nx, ny = grid.x0 + col * grid.px, grid.y0 + row * grid.py
        if circle is None:
            diameter = shift = None
            box = (int(nx - grid.px / 2), int(ny - grid.py / 2), int(nx + grid.px / 2), int(ny + grid.py / 2))
        else:
            x, y, r = circle
            diameter = 2 * r * (mm_x + mm_y) / 2
            shift = math.hypot((x - nx) * mm_x, (y - ny) * mm_y)
            box = (int(x - r), int(y - r), int(x + r), int(y + r))
        out.append(Cell(row + 1, col + 1, classify_cell(diameter, shift, lim), diameter, shift, box))
    return _flag_overlaps(out, circles, grid, layout, lim)
