"""Pure decision rules (plan.md, Decision logic). No I/O, no models, no randomness.

Ordered; the first matching row wins. UNCERTAIN can never become PASS.
"""
from __future__ import annotations

from decimal import Decimal

from app.core.config import Thresholds, format_decimal
from app.core.schemas import ConfidenceDetail, ReasonCode, Status
from app.inspections.capacitor.models import Decision, Evidence, MfdReading, ReadingKind


def _label(value: Decimal) -> str:
    return f"{format_decimal(value)} MFD"


def _digits(value: Decimal) -> tuple[int, ...]:
    return Decimal(value).normalize().as_tuple().digits


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _is_near_miss(value: Decimal, expected: Decimal) -> bool:
    return _edit_distance(format_decimal(value), format_decimal(expected)) <= 1


def _uncertain(code: ReasonCode, reason: str, value: Decimal | None = None,
               detail: ConfidenceDetail | None = None) -> Decision:
    return Decision(Status.UNCERTAIN, code, reason, value, None, detail or ConfidenceDetail())


def decide(evidence: Evidence, expected: Decimal, thresholds: Thresholds) -> Decision:
    # Row 2: a capacitor must have been located when the locator is required (yolo mode).
    located = [c for c in evidence.candidates
               if c.score is None or c.score >= thresholds.locator_min_confidence]
    if evidence.locator_required and not located:
        return _uncertain(ReasonCode.NO_CAPACITOR, "No capacitor was found in the image.")

    readings = evidence.readings
    # Row 3: out of time with nothing read.
    if not readings and evidence.time_budget_hit:
        return _uncertain(ReasonCode.TIME_BUDGET_EXCEEDED,
                          "Analysis ran out of time before the printed MFD could be read.")
    # Row 4: nothing read at all (single camera view: print not visible, blurred, or absent).
    if not readings:
        return _uncertain(ReasonCode.SPEC_NOT_FOUND,
                          "The printed MFD could not be found or read from this camera view.")

    # Row 5: compound/dual rating, or more than one distinct value.
    distinct = {r.value for r in readings}
    if any(r.kind == ReadingKind.COMPOUND for r in readings) or len(distinct) > 1:
        shown = ", ".join(sorted(_label(v) for v in distinct))
        return _uncertain(ReasonCode.CONFLICTING_READINGS,
                          f"More than one capacitance rating was read ({shown}); the specification "
                          "cannot be trusted.")

    # Single agreed value: keep the best evidence for it.
    best: MfdReading = max(readings, key=lambda r: (r.verified, r.score))
    value = best.value
    locator_scores = [c.score for c in located if c.score is not None]
    locator_score = max(locator_scores) if locator_scores else None
    ocr_score = best.score
    confidence = min(s for s in (locator_score, ocr_score) if s is not None)
    detail = ConfidenceDetail(locator=locator_score, ocr=ocr_score)

    def done(status: Status, code: ReasonCode, reason: str) -> Decision:
        return Decision(status, code, reason, value, confidence, detail)

    # Row 6: the zoomed second read did not confirm the first reading.
    if not best.verified:
        return Decision(
            Status.UNCERTAIN, ReasonCode.LOW_CONFIDENCE,
            f"{_label(value)} was read in the full image but could not be confirmed by a closer "
            "second read, so it is not trusted.",
            value, confidence, detail)

    # Row 6: weak OCR evidence.
    if ocr_score < thresholds.ocr_min_confidence:
        return Decision(
            Status.UNCERTAIN, ReasonCode.LOW_CONFIDENCE,
            f"{_label(value)} was read but with low confidence (score {ocr_score:.2f}, minimum "
            f"{thresholds.ocr_min_confidence:.2f}), so it is not trusted.",
            value, confidence, detail)

    # Row 7: same digits as expected but decimal point elsewhere (225, 22.5 ...): a dropped or
    # shifted decimal point is a likely OCR error, so never decide on it.
    if value != expected and _digits(value) == _digits(expected):
        return Decision(
            Status.UNCERTAIN, ReasonCode.AMBIGUOUS_READING,
            f"{_label(value)} has the same digits as the expected {_label(expected)} but a different "
            "decimal position; the decimal point may have been misread.",
            value, confidence, detail)

    # Row 8: one character from the expected value needs stronger evidence before a FAIL.
    if value != expected and _is_near_miss(value, expected) \
            and ocr_score < thresholds.near_miss_min_confidence:
        return Decision(
            Status.UNCERTAIN, ReasonCode.AMBIGUOUS_READING,
            f"{_label(value)} is very close to the expected {_label(expected)} and the reading "
            f"confidence ({ocr_score:.2f}) is below the {thresholds.near_miss_min_confidence:.2f} "
            "needed to call it a different specification.",
            value, confidence, detail)

    # Row 9 / 10.
    if value != expected:
        return done(Status.FAIL, ReasonCode.MISMATCH,
                    f"Incorrect capacitor specification: detected {_label(value)}, expected {_label(expected)}.")
    return done(Status.PASS, ReasonCode.MATCH,
                f"Detected {_label(value)}, which matches the expected {_label(expected)}.")
