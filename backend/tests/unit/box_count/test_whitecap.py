import cv2
import numpy as np
import pytest

from app.core.schemas import BoxReasonCode as F, Status
from app.inspections.box_count.engine import decide_count
from app.inspections.box_count.whitecap import check_caps, dedupe

R = 40


def _scene(n_white: int, extra: tuple = ()):
    """Brown cardboard with n_white white caps (a yellow and a black wire across each) plus `extra` (colour) discs."""
    img = np.full((300, 100 + 100 * (n_white + len(extra)), 3), (150, 110, 70), np.uint8)
    dets = []
    for i, colour in enumerate([(235, 235, 235)] * n_white + list(extra)):
        x = 80 + 100 * i
        cv2.circle(img, (x, 150), R, colour, -1)
        cv2.line(img, (x - 30, 140), (x + 30, 160), (230, 200, 20), 5)
        cv2.line(img, (x - 30, 160), (x + 30, 140), (15, 15, 15), 5)
        dets.append((float(x), 150.0, float(R), 0.9))
    return img, dets


def test_counts_only_circles_with_a_white_cap_despite_wires():
    img, dets = _scene(3, extra=((150, 110, 70), (20, 20, 20)))  # a cardboard-coloured and a dark "slot"
    assert [c.ok for c in check_caps(img, dets)] == [True] * 3 + [False] * 2


def test_duplicate_detection_of_one_capacitor_is_counted_once():
    img, dets = _scene(1)
    twice = dets + [(dets[0][0] + 5, 150.0, float(R), 0.5)]
    assert len(dedupe(twice)) == 1 and sum(c.ok for c in check_caps(img, twice)) == 1


@pytest.mark.parametrize("count, status, code", [
    (50, Status.PASS, F.CELLS_OK), (49, Status.FAIL, F.CELL_MISSING), (51, Status.FAIL, F.COUNT_EXCESS)])
def test_less_equal_more_than_expected(count, status, code):
    d = decide_count(count, 0, 50, set())
    assert (d.status, d.reason_code, d.detected_count) == (status, code, count)


def test_a_reliability_flag_never_passes():
    d = decide_count(50, 0, 50, {F.IMAGE_QUALITY})
    assert d.status == Status.UNCERTAIN and d.reason_code == F.IMAGE_QUALITY
