"""Grid fit and per-cell circle measurement on a SYNTHETIC top view (white discs + wires on cardboard).
Proves the measurement on clean geometry, not accuracy on real photos: see the shortcut note in grid_segmenter.py."""
import numpy as np
import pytest

from app.core.image_input import ValidatedImage
from app.inspections.box_count.config import BoxCountSettings, load_box_thresholds
from app.inspections.box_count.engine_v1 import BoxCountEngine
from app.inspections.box_count.grid_segmenter import GridLayout, fit_grid, measure_cells
from tests.fakes import BOX_H, BOX_PITCH, BOX_W, box_scene

MM = BOX_PITCH / 28.4


def run(img):
    s = BoxCountSettings()
    return BoxCountEngine(s, load_box_thresholds(s.thresholds_path)).inspect(
        ValidatedImage(rgb=img, width=BOX_W, height=BOX_H, format="png"))


def test_full_box_passes_with_ok_diameters():
    o = run(box_scene())
    assert o.decision.status == "PASS" and not o.flags
    assert all(abs(c.diameter_mm - 28.0) < 1.5 and c.shift_mm < 1.0 for c in o.cells)


def test_grid_is_fitted_where_the_box_is():
    g = fit_grid(box_scene(x0=95, y0=45))
    assert g is not None and abs(g.x0 - 95) <= 2 and abs(g.y0 - 45) <= 2 and abs(g.px - BOX_PITCH) <= 1


def test_belt_shift_of_the_whole_box_still_passes():
    assert run(box_scene(x0=95, y0=45)).decision.status == "PASS"


def test_missing_cell_is_the_only_missing_one():
    o = run(box_scene(missing={(4, 2)}))
    assert [(c.row, c.col) for c in o.cells if c.status == "MISSING"] == [(5, 3)]
    assert o.decision.detected_count == 49


def test_many_missing_cells_are_all_found_missing_not_invented():
    missing = {(r, c) for r in range(10) for c in range(5) if (r * 5 + c) % 4 == 0}
    o = run(box_scene(missing=missing))
    assert {(c.row - 1, c.col - 1) for c in o.cells if c.status == "MISSING"} == missing


def test_a_neighbour_pushed_into_a_cell_is_not_taken_for_its_capacitor_nor_reported_as_missing():
    """(3,3) sits 9.5 mm toward the empty cell (3,2): that cell is REVIEW (overlap may explain it), the mover MISALIGNED."""
    o = run(box_scene(missing={(3, 2)}, over={(3, 3): (-int(9.5 * MM), 0, 24)}))
    by = {(c.row, c.col): c.status for c in o.cells}
    assert by[(4, 3)] == "REVIEW" and by[(4, 4)] == "MISALIGNED"
    assert o.decision.status == "FAIL"  # the clear failure still decides


def test_clean_box_has_no_review_cells():
    o = run(box_scene())
    assert o.decision.cell_counts["REVIEW"] == 0 and o.decision.cell_counts["OK"] == 50


@pytest.mark.parametrize("radius_px, mm", [(24, 27.8), (19, 22.0), (27, 31.7)])
def test_measured_diameter_is_within_a_millimetre(radius_px, mm):
    o = run(box_scene(over={(5, 2): (0, 0, radius_px)}))
    cell = next(c for c in o.cells if (c.row, c.col) == (6, 3))
    assert abs(cell.diameter_mm - mm) <= 1.0


def test_scattered_oversized_tops_are_not_a_grid():
    """Regression: a loose pile of large tops let 48 of 50 small slot discs land on white."""
    import cv2

    img = box_scene(missing={(r, c) for r in range(10) for c in range(5)})
    rng = np.random.default_rng(1)
    for _ in range(22):
        cv2.circle(img, (int(rng.integers(80, BOX_W - 80)), int(rng.integers(80, BOX_H - 80))), 60, (205, 208, 214), -1)
    o = run(img)
    assert (o.decision.status, o.decision.detected_count) == ("UNCERTAIN", None) and o.cells == []


def test_too_few_capacitors_to_anchor_the_grid_is_never_pass():
    img = box_scene(missing={(r, c) for r in range(10) for c in range(5) if (r + c) % 3})
    assert run(img).decision.status != "PASS"


def test_low_resolution_is_flagged_not_judged():
    import cv2

    small = cv2.resize(box_scene(), None, fx=0.6, fy=0.6, interpolation=cv2.INTER_AREA)  # pitch ~29 px < 40
    o = run(small)
    assert o.decision.status == "UNCERTAIN" and "LOW_RESOLUTION" in {f.value for f in o.flags}


def test_measure_cells_returns_one_entry_per_cell_row_major():
    img = box_scene(missing={(0, 1)})
    g = GridLayout()
    circles = measure_cells(img, fit_grid(img, g), g, 0.5)
    assert len(circles) == 50 and circles[1] is None and circles[0] is not None
