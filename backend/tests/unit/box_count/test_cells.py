"""Per-cell rules at their exact boundaries (plan: 28 mm +-10%, shift <= 30% of diameter, occupancy >= 50% area)."""
import math

import pytest

from app.inspections.box_count.cells import build_cells, classify_cell
from app.inspections.box_count.config import CellLimits
from app.inspections.box_count.grid_segmenter import Grid, GridLayout
from app.inspections.box_count.models import MISALIGNED, MISSING, OK, REVIEW, SIZE_ANOMALY

L = CellLimits()


def test_limits_derive_from_the_plan():
    assert L.diameter_range_mm == pytest.approx((25.2, 30.8))
    assert L.max_shift_mm == pytest.approx(8.4)
    assert L.min_radius_mm == pytest.approx(9.9, abs=0.01)  # radius for 50% of the 14 mm circle's area


@pytest.mark.parametrize("d, shift, want", [
    (28.0, 0.0, OK), (26.2, 0.0, OK), (29.8, 0.0, OK), (28.0, 6.5, OK),
    (26.1, 0.0, REVIEW), (25.2, 0.0, REVIEW), (29.9, 0.0, REVIEW), (30.8, 0.0, REVIEW),   # inside the limit, near it
    (28.0, 6.6, REVIEW), (28.0, 8.4, REVIEW),
    (25.1, 0.0, SIZE_ANOMALY), (30.9, 0.0, SIZE_ANOMALY), (19.9, 0.0, SIZE_ANOMALY),
    (28.0, 8.5, MISALIGNED),
    (19.7, 0.0, MISSING),              # radius 9.85 mm: under half the expected area
    (None, None, MISSING),
    (19.7, 12.0, MISSING),             # too small to count as a capacitor, whatever its position
    (31.5, 9.0, MISALIGNED),           # both wrong: reported misaligned
])
def test_classify_cell(d, shift, want):
    assert classify_cell(d, shift, L) == want


def test_build_cells_converts_pixels_to_mm_from_the_fitted_pitch():
    grid = Grid(x0=100, y0=100, px=50, py=50)            # 50 px = 28.4 mm
    layout = GridLayout()
    circles = [None] * 50
    circles[0] = (100 + 10, 100, 24.65)                  # first cell: 10 px right = 5.68 mm, diameter 49.3 px = 28.0 mm
    circles[1] = (150, 100 + 20, 24.65)                  # 20 px = 11.4 mm down: misaligned
    cells = build_cells(grid, circles, layout, L)
    assert (cells[0].row, cells[0].col, cells[0].status) == (1, 1, OK)
    assert cells[0].shift_mm == pytest.approx(5.68, abs=0.01) and cells[0].diameter_mm == pytest.approx(28.0, abs=0.05)
    assert cells[1].status == MISALIGNED and cells[1].shift_mm == pytest.approx(11.36, abs=0.01)
    assert (cells[2].status, cells[2].diameter_mm, cells[2].shift_mm) == (MISSING, None, None)
    assert (cells[49].row, cells[49].col) == (10, 5)


def test_shift_uses_each_axis_own_scale():
    grid = Grid(x0=100, y0=100, px=40, py=60)            # perspective: 40 px and 60 px per 28.4 mm
    circles = [None] * 50
    circles[0] = (100 + 10, 100 + 15, 20.0)              # 7.1 mm in x, 7.1 mm in y
    assert build_cells(grid, circles, GridLayout(), L)[0].shift_mm == pytest.approx(math.hypot(7.1, 7.1), abs=0.01)


def _cells_with(circles):
    grid = Grid(x0=100, y0=100, px=50, py=50)  # 50 px = 28.4 mm; nominal radius 24.65 px
    padded = circles + [None] * (50 - len(circles))
    return build_cells(grid, padded, GridLayout(), L)


def full_row(**changes):
    """Row 1 of five centred 28 mm capacitors (x = 100, 150, ...), with per-index circle overrides."""
    row = [(100.0 + 50 * c, 100.0, 24.65) for c in range(5)]
    for i, circle in changes.items():
        row[int(i[1:])] = circle
    return row + [(100.0 + 50 * c, 150.0, 24.65) for c in range(5)]  # row 2 too, so row 1 has all its neighbours


def test_touching_neighbours_at_the_nominal_pitch_are_not_overlap():
    cells = _cells_with(full_row())
    assert [c.status for c in cells[:10]] == [OK] * 10


def test_overlapping_neighbours_are_both_reviewed():
    cells = _cells_with(full_row(c1=(150.0 - 6, 100.0, 24.65)))  # 3.4 mm toward c0: centre distance 44 < 0.9 * 49.3
    assert [c.status for c in cells[:3]] == [REVIEW, REVIEW, OK] or [c.status for c in cells[:3]] == [REVIEW, REVIEW, REVIEW]
    assert cells[0].status == REVIEW and cells[1].status == REVIEW


def test_circle_reaching_into_an_empty_cell_makes_it_review_not_missing():
    row = full_row(c1=(150.0 + 15, 100.0, 24.65))  # c1 pushed 8.5 mm toward c2...
    row[2] = None                                   # ...whose own circle was not found
    cells = _cells_with(row)
    assert cells[2].status == REVIEW and cells[1].status == MISALIGNED  # the mover still fails clearly


def test_a_really_empty_cell_beside_centred_neighbours_stays_missing():
    row = full_row()
    row[2] = None
    assert _cells_with(row)[2].status == MISSING


def test_clear_failures_keep_their_label_when_overlapping():
    cells = _cells_with(full_row(c1=(150.0 - 17, 100.0, 24.65)))  # 9.7 mm: misaligned, and overlaps c0
    assert cells[1].status == MISALIGNED


def _perspective_circles(shifted=None):
    """A tilted view: pitch grows from 50 px (top) to 60 px (bottom); every capacitor is 28 mm at its local scale."""
    pitch = lambda r: 50 + r * 10 / 9
    ys = [100 + sum(pitch(k) for k in range(r)) for r in range(10)]
    out = [(150 + c * pitch(r), ys[r], 24.65 * pitch(r) / 50) for r in range(10) for c in range(5)]
    for n, c in (shifted or {}).items():
        out[n] = (out[n][0] + c[0], out[n][1] + c[1], out[n][2])
    return out


def test_perspective_does_not_make_near_capacitors_oversized():
    circles = _perspective_circles()
    cells = build_cells(Grid(x0=150, y0=100, px=55, py=55), circles, GridLayout(), L)  # one uniform pitch for all rows
    assert all(c.status == OK for c in cells)
    assert max(c.diameter_mm for c in cells) - min(c.diameter_mm for c in cells) < 0.6  # a uniform scale would spread this by about 5 mm


def test_perspective_still_flags_a_really_shifted_capacitor():
    circles = _perspective_circles({44: (0, -16)})  # 16 px up in a 60 px row = about 7.6 mm, past the review band
    cells = build_cells(Grid(x0=150, y0=100, px=55, py=55), circles, GridLayout(), L)
    assert cells[44].status != OK
    assert sum(c.status != OK for c in cells) <= 2  # the shifted one, and the neighbour it now overlaps
