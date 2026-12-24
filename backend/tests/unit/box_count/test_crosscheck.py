from app.core.schemas import BoxReasonCode as F, Status
from app.inspections.box_count.crosscheck import cross_check
from app.inspections.box_count.models import Decision


def _d(status, code, count):
    return Decision(status, code, count, {}, "opencv reason")


PASS = _d(Status.PASS, F.CELLS_OK, 50)


def test_yolo_off_keeps_opencv_only():
    decision, verdicts = cross_check(PASS, None, 50)
    assert decision is PASS and [v.detector for v in verdicts] == ["opencv"]


def test_both_agree_pass():
    decision, verdicts = cross_check(PASS, 50, 50)
    assert decision.status == Status.PASS and [v.status for v in verdicts] == [Status.PASS, Status.PASS]


def test_yolo_disagrees_with_pass_goes_to_review_with_reason():
    decision, verdicts = cross_check(PASS, 47, 50)
    assert (decision.status, decision.reason_code) == (Status.UNCERTAIN, F.DETECTOR_DISAGREE)
    assert "OpenCV counted 50" in decision.reason and "YOLO counted 47" in decision.reason
    assert [v.status for v in verdicts] == [Status.PASS, Status.FAIL]


def test_opencv_fail_stays_fail_even_if_yolo_counts_full():
    fail = _d(Status.FAIL, F.CELL_MISSING, 48)
    decision, verdicts = cross_check(fail, 50, 50)
    assert decision is fail and [v.status for v in verdicts] == [Status.FAIL, Status.PASS]


def test_both_see_wrong_count_stays_fail():
    fail = _d(Status.FAIL, F.CELL_MISSING, 48)
    assert cross_check(fail, 48, 50)[0] is fail


def test_opencv_geometry_fail_with_right_count_stays_fail():
    fail = _d(Status.FAIL, F.CELL_MISALIGNED, 50)
    assert cross_check(fail, 50, 50)[0] is fail


def test_opencv_review_is_not_overridden():
    review = _d(Status.UNCERTAIN, F.CELL_REVIEW, 50)
    assert cross_check(review, 40, 50)[0] is review
