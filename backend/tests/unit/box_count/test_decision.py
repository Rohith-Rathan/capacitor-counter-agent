"""decide_cells(): box verdict, precedence and wording (synthetic cells, no pixels)."""
import pytest

from app.core.schemas import BOX_FLAG_ORDER, BoxReasonCode as F, Status
from app.inspections.box_count.decision import decide_cells
from app.inspections.box_count.models import MISALIGNED, MISSING, OK, REVIEW, SIZE_ANOMALY, Cell


def grid(bad=None):
    """50 cells, row-major; bad maps 1-based (row, col) -> status."""
    bad = bad or {}
    return [Cell(r, c, bad.get((r, c), OK), 28.0, 0.0, (0, 0, 1, 1)) for r in range(1, 11) for c in range(1, 6)]


def test_all_cells_ok_passes():
    d = decide_cells(grid(), set(), 50)
    assert (d.status, d.reason_code, d.detected_count) == (Status.PASS, F.CELLS_OK, 50)
    assert d.cell_counts[OK] == 50 and "50" in d.reason


@pytest.mark.parametrize("status, code", [(MISSING, F.CELL_MISSING), (MISALIGNED, F.CELL_MISALIGNED),
                                          (SIZE_ANOMALY, F.CELL_SIZE_ANOMALY)])
def test_any_single_bad_cell_fails_the_box(status, code):
    d = decide_cells(grid({(4, 3): status}), set(), 50)
    assert (d.status, d.reason_code) == (Status.FAIL, code)
    assert "r4c3" in d.reason and "49 of 50" in d.reason


def test_misaligned_and_size_anomaly_without_missing_still_fail_with_all_present():
    d = decide_cells(grid({(1, 1): MISALIGNED, (2, 2): SIZE_ANOMALY}), set(), 50)
    assert d.status == Status.FAIL and d.detected_count == 50


def test_most_severe_class_names_the_reason():
    bad = {(1, 1): SIZE_ANOMALY, (2, 2): MISALIGNED, (3, 3): MISSING}
    assert decide_cells(grid(bad), set(), 50).reason_code == F.CELL_MISSING
    del bad[(3, 3)]
    assert decide_cells(grid(bad), set(), 50).reason_code == F.CELL_MISALIGNED


def test_detected_count_excludes_missing_only():
    d = decide_cells(grid({(1, 1): MISSING, (1, 2): MISSING, (1, 3): MISALIGNED}), set(), 50)
    assert d.detected_count == 48 and d.cell_counts == {OK: 47, MISSING: 2, MISALIGNED: 1, SIZE_ANOMALY: 0, REVIEW: 0}


def test_long_cell_list_is_truncated():
    bad = {(r, 1): MISSING for r in range(1, 9)}
    assert "+3 more" in decide_cells(grid(bad), set(), 50).reason


def test_review_cell_without_a_clear_failure_is_uncertain_never_pass():
    d = decide_cells(grid({(2, 2): REVIEW, (7, 4): REVIEW}), set(), 50)
    assert (d.status, d.reason_code, d.detected_count) == (Status.UNCERTAIN, F.CELL_REVIEW, 50)
    assert "r2c2" in d.reason and "r7c4" in d.reason and "48 of 50" in d.reason


def test_a_clear_failure_outranks_review_and_mentions_it():
    d = decide_cells(grid({(1, 1): MISALIGNED, (2, 2): REVIEW}), set(), 50)
    assert (d.status, d.reason_code) == (Status.FAIL, F.CELL_MISALIGNED) and "to review (r2c2)" in d.reason


def test_a_flag_outranks_review():
    assert decide_cells(grid({(2, 2): REVIEW}), {F.IMAGE_QUALITY}, 50).reason_code == F.IMAGE_QUALITY


@pytest.mark.parametrize("flag", list(BOX_FLAG_ORDER))
def test_any_flag_is_uncertain_and_never_pass(flag):
    d = decide_cells(grid(), {flag}, 50)
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, flag)


def test_first_flag_in_order_is_the_reason_and_others_are_listed():
    d = decide_cells(grid(), {F.OVERLAP_OCCLUSION, F.IMAGE_QUALITY, F.BODY_CUT_OFF}, 50)
    assert d.reason_code == F.IMAGE_QUALITY and "Also:" in d.reason


def test_flag_beats_a_failing_cell_result():
    d = decide_cells(grid({(1, 1): MISSING}), {F.LOW_RESOLUTION}, 50)
    assert d.status == Status.UNCERTAIN and d.detected_count == 49


def test_no_cells_means_box_not_found_without_a_count():
    d = decide_cells([], set(), 50)
    assert (d.status, d.reason_code, d.detected_count) == (Status.UNCERTAIN, F.BOX_NOT_FOUND, None)
