"""Combining the per-frame cell results of one tracked box (pure rules, no images)."""
import pytest

from app.core.schemas import Status
from app.inspections.box_count.config import TemporalLimits
from app.inspections.box_count.models import Cell
from app.inspections.box_count.temporal import aggregate

LIM = TemporalLimits()


def frame(**bad) -> list[Cell]:
    """One frame of 50 cells; bad maps 'r3c2' -> status."""
    return [Cell(r, c, bad.get(f"r{r}c{c}", "OK"), 28.0, 0.5, (0, 0, 1, 1)) for r in range(1, 11) for c in range(1, 6)]


def test_enough_clean_frames_pass():
    v = aggregate([frame()] * 3, LIM)
    assert v.status == Status.PASS and v.frames == 3


@pytest.mark.parametrize("n", [0, 1, 2])
def test_too_few_frames_is_never_pass(n):
    assert aggregate([frame()] * n, LIM).status == Status.UNCERTAIN


def test_repeated_missing_capacitor_fails_even_with_a_good_frame_between():
    v = aggregate([frame(r3c2="MISSING"), frame(), frame(r3c2="MISSING"), frame(r3c2="MISSING")], LIM)
    assert v.status == Status.FAIL and v.cells[(3, 2)] == "MISSING" and "r3c2" in v.reason


def test_one_bad_frame_is_not_confirmed_but_it_still_blocks_pass():
    v = aggregate([frame(r3c2="MISSING")] + [frame()] * 5, LIM)  # a wire may have hidden it once
    assert v.status == Status.UNCERTAIN and v.cells[(3, 2)] == "REVIEW"


def test_a_defect_in_a_minority_of_frames_is_not_averaged_away():
    v = aggregate([frame(r1c1="MISALIGNED")] * 2 + [frame()] * 6, LIM)  # 2 of 8: below fail_frac, never PASS
    assert v.status == Status.UNCERTAIN


def test_review_noise_in_a_few_frames_does_not_block_pass():
    v = aggregate([frame(r5c5="REVIEW")] + [frame()] * 4, LIM)  # 4 of 5 OK = 80% >= 75%
    assert v.status == Status.PASS


def test_mostly_review_is_uncertain():
    assert aggregate([frame(r5c5="REVIEW")] * 3 + [frame()], LIM).status == Status.UNCERTAIN


def test_most_common_failure_class_is_reported():
    v = aggregate([frame(r2c2="SIZE_ANOMALY"), frame(r2c2="MISALIGNED"), frame(r2c2="MISALIGNED")], LIM)
    assert v.status == Status.FAIL and v.cells[(2, 2)] == "MISALIGNED"


def test_failure_needs_the_configured_number_of_frames():
    two = aggregate([frame(r1c1="MISSING")] * 2, LIM)
    one = aggregate([frame(r1c1="MISSING")], LIM)
    assert two.status == Status.FAIL and one.status == Status.UNCERTAIN
