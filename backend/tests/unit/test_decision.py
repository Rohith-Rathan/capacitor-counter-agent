from decimal import Decimal

import pytest

from app.core.config import Thresholds
from app.core.schemas import ReasonCode, Status
from app.inspections.capacitor.decision import decide
from app.inspections.capacitor.models import CapacitorCandidate, Evidence, MfdReading, ReadingKind

T = Thresholds(locator_min_confidence=0.5, ocr_min_confidence=0.9, near_miss_min_confidence=0.95)
EXPECTED = Decimal("2.25")


def R(value, score=0.99, kind=ReadingKind.SIMPLE):
    return MfdReading(Decimal(str(value)), kind, f"{value} MFD", score)


def ev(readings=(), candidates=None, locator_required=False, time_budget_hit=False):
    if candidates is None:
        candidates = [CapacitorCandidate((0, 0, 10, 10), None)]
    return Evidence(
        candidates=list(candidates),
        readings=list(readings),
        locator_required=locator_required,
        capacitor_verified=locator_required,
        time_budget_hit=time_budget_hit,
    )


def run(readings=(), expected=EXPECTED, thresholds=T, **kw):
    return decide(ev(readings, **kw), expected, thresholds)


# ---- row 10 / 9: match and mismatch -------------------------------------------------
def test_match_is_pass():
    d = run([R("2.25", 0.95)])
    assert (d.status, d.reason_code) == (Status.PASS, ReasonCode.MATCH)
    assert d.detected_value == Decimal("2.25")
    assert d.confidence == pytest.approx(0.95)


def test_decimal_equality_is_numeric_not_textual():
    assert run([R("2.250", 0.95)]).status == Status.PASS


@pytest.mark.parametrize("value", ["3", "10", "1", "4.5", "0.47"])
def test_other_value_is_fail(value):
    d = run([R(value, 0.97)])
    assert (d.status, d.reason_code) == (Status.FAIL, ReasonCode.MISMATCH)
    assert d.detected_value == Decimal(value)
    assert "2.25 MFD" in d.reason and f"{value} MFD" in d.reason


def test_expected_value_is_configurable():
    assert run([R("3", 0.97)], expected=Decimal("3")).status == Status.PASS
    assert run([R("2.25", 0.97)], expected=Decimal("3")).status == Status.FAIL


# ---- row 2: locator ------------------------------------------------------------------
def test_no_capacitor_in_yolo_mode_even_if_text_was_read():
    d = run([R("2.25", 0.99)], candidates=[], locator_required=True)
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, ReasonCode.NO_CAPACITOR)
    assert d.confidence is None


def test_candidate_below_locator_threshold_counts_as_no_capacitor():
    d = run([R("2.25")], candidates=[CapacitorCandidate((0, 0, 5, 5), 0.3)], locator_required=True)
    assert d.reason_code == ReasonCode.NO_CAPACITOR


def test_ocr_only_mode_does_not_need_a_candidate():
    d = run([R("2.25", 0.95)], candidates=[], locator_required=False)
    assert d.status == Status.PASS


def test_confidence_is_min_of_locator_and_ocr():
    d = run([R("2.25", 0.95)], candidates=[CapacitorCandidate((0, 0, 5, 5), 0.6)], locator_required=True)
    assert d.status == Status.PASS
    assert d.confidence == pytest.approx(0.6)
    assert d.confidence_detail.locator == pytest.approx(0.6)
    assert d.confidence_detail.ocr == pytest.approx(0.95)


# ---- rows 3 / 4: nothing readable -----------------------------------------------------
def test_time_budget_without_reading():
    d = run([], time_budget_hit=True)
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, ReasonCode.TIME_BUDGET_EXCEEDED)


def test_time_budget_hit_but_reading_present_is_judged_normally():
    assert run([R("2.25", 0.95)], time_budget_hit=True).status == Status.PASS


def test_no_reading_is_spec_not_found():
    d = run([])
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, ReasonCode.SPEC_NOT_FOUND)
    assert d.detected_value is None and d.confidence is None
    assert "camera view" in d.reason


# ---- row 5: conflicts ------------------------------------------------------------------
def test_two_distinct_values_conflict_even_if_one_is_the_expected_value():
    d = run([R("2.25", 0.99), R("3", 0.99)])
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, ReasonCode.CONFLICTING_READINGS)
    assert d.detected_value is None


def test_compound_rating_is_conflicting():
    d = run([R("30", 0.99, kind=ReadingKind.COMPOUND)])
    assert d.reason_code == ReasonCode.CONFLICTING_READINGS


def test_same_value_read_twice_is_not_a_conflict_and_uses_best_score():
    d = run([R("2.25", 0.5), R("2.25", 0.95)])
    assert d.status == Status.PASS and d.confidence == pytest.approx(0.95)


# ---- row 6: low confidence ---------------------------------------------------------------
def test_ocr_threshold_boundary():
    assert run([R("2.25", 0.90)]).status == Status.PASS
    below = run([R("2.25", 0.8999)])
    assert (below.status, below.reason_code) == (Status.UNCERTAIN, ReasonCode.LOW_CONFIDENCE)
    assert below.detected_value == Decimal("2.25")  # tentative reading is shown, never trusted


def test_low_confidence_beats_mismatch():
    d = run([R("3", 0.5)])
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, ReasonCode.LOW_CONFIDENCE)


# ---- row 7: decimal-point ambiguity --------------------------------------------------------
@pytest.mark.parametrize("value", ["225", "22.5", "0.225", "2250"])
def test_same_digits_different_decimal_position_is_ambiguous_at_any_confidence(value):
    d = run([R(value, 1.0)])
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, ReasonCode.AMBIGUOUS_READING)


# ---- row 8: near miss ------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["2.5", "2.35", "1.25", "12.25", "2.2"])
def test_near_miss_needs_higher_confidence_to_fail(value):
    weak = run([R(value, 0.92)])
    assert (weak.status, weak.reason_code) == (Status.UNCERTAIN, ReasonCode.AMBIGUOUS_READING)
    strong = run([R(value, 0.95)])
    assert (strong.status, strong.reason_code) == (Status.FAIL, ReasonCode.MISMATCH)


def test_far_value_does_not_need_near_miss_confidence():
    assert run([R("3", 0.92)]).status == Status.FAIL


# ---- invariants ------------------------------------------------------------------------------
def test_pass_only_when_exact_match_and_confident_and_unconflicted():
    values = ["2.25", "2.250", "3", "2.5", "225", "22.5", "0.5", "10"]
    scores = [0.0, 0.5, 0.89, 0.9, 0.94, 0.95, 1.0]
    for v in values:
        for s in scores:
            d = run([R(v, s)])
            if d.status == Status.PASS:
                assert Decimal(v) == EXPECTED and s >= T.ocr_min_confidence
            # an uncertain/failed outcome never maps to PASS by construction
            assert (d.status == Status.PASS) == (d.reason_code == ReasonCode.MATCH)


def test_every_decision_has_an_explanation():
    cases = [run([]), run([R("2.25", .95)]), run([R("3", .95)]), run([R("2.25", .5)]), run([R("225")]),
             run([R("2.25"), R("3")]), run([], time_budget_hit=True), run([], candidates=[], locator_required=True)]
    assert all(c.reason.strip() for c in cases)


# ---- zoom-confirmation (unverified readings) ------------------------------------------------
def test_unverified_reading_is_never_trusted_even_if_it_matches():
    unverified = MfdReading(Decimal("2.25"), ReadingKind.SIMPLE, "2.25 MFD", 0.99, verified=False)
    d = run([unverified])
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, ReasonCode.LOW_CONFIDENCE)
    assert "confirmed" in d.reason


def test_verified_reading_wins_over_unverified_duplicate_of_same_value():
    unverified = MfdReading(Decimal("2.25"), ReadingKind.SIMPLE, "2.25 MFD", 0.99, verified=False)
    assert run([unverified, R("2.25", 0.95)]).status == Status.PASS


def test_unverified_plus_different_verified_value_conflicts():
    unverified = MfdReading(Decimal("2.25"), ReadingKind.SIMPLE, "2.25 MFD", 0.99, verified=False)
    assert run([unverified, R("3", 0.99)]).reason_code == ReasonCode.CONFLICTING_READINGS
