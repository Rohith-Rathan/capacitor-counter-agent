"""Pure box decision (no I/O, no models, no thresholds argument).

Any raised reliability flag wins over every cell result: the first flag in BOX_FLAG_ORDER becomes the reason_code
and UNCERTAIN can never become PASS. Otherwise the box passes only if EVERY expected cell is OK; a missing,
misaligned or mis-sized cell fails it, reported by the most severe class present (missing > misaligned > size anomaly).
With no clear failure, a cell that needs REVIEW (near a limit, or overlapping a neighbour) makes the box UNCERTAIN: stop,
let a person look; never PASS.
"""
from __future__ import annotations

from app.core.schemas import BOX_FLAG_ORDER, BoxReasonCode as F, Status
from app.inspections.box_count.models import (
    CELL_STATUSES, MISALIGNED, MISSING, OK, REVIEW, SIZE_ANOMALY, Cell, Decision,
)

NOTE = "Each cell is checked for a capacitor, its centring and its size."

_WHY: dict[F, str] = {
    F.IMAGE_QUALITY: "the image is too blurry or badly exposed",
    F.LOW_RESOLUTION: "the cells are too small in the image to measure the capacitors",
    F.BOX_NOT_FOUND: "the 5 x 10 packing grid was not found",
    F.BOX_NOT_FULLY_VISIBLE: "the packing box is not fully inside the image",
    F.BODY_CUT_OFF: "a capacitor is cut off by the image edge",
    F.AMBIGUOUS_DETECTIONS: "some detections are too uncertain to judge",
    F.OVERLAP_OCCLUSION: "capacitors overlap or hide one another",
    F.INCONSISTENT_BODY_SIZE: "capacitor sizes are inconsistent, so some may be merged or partly hidden",
}

_FAIL_CODE = {MISSING: F.CELL_MISSING, MISALIGNED: F.CELL_MISALIGNED, SIZE_ANOMALY: F.CELL_SIZE_ANOMALY}
_LABEL = {MISSING: "missing", MISALIGNED: "misaligned", SIZE_ANOMALY: "size anomaly", REVIEW: "to review"}
_LIST_MAX = 5


def _capacitors(n: int) -> str:
    return f"{n} capacitor{'' if n == 1 else 's'}"


def _where(cells: list[Cell], status: str) -> str:
    spots = [f"r{c.row}c{c.col}" for c in cells if c.status == status]
    return ", ".join(spots[:_LIST_MAX]) + (f" +{len(spots) - _LIST_MAX} more" if len(spots) > _LIST_MAX else "")


def decide_cells(cells: list[Cell], flags: set[F], expected_quantity: int) -> Decision:
    if not cells:  # no grid, nothing to judge
        flags = flags | {F.BOX_NOT_FOUND}
    counts = {s: sum(c.status == s for c in cells) for s in CELL_STATUSES}
    present = len(cells) - counts[MISSING] if cells else None

    raised = [f for f in BOX_FLAG_ORDER if f in flags]
    if raised:
        reason = f"The box cannot be verified reliably: {_WHY[raised[0]]}."
        if len(raised) > 1:
            reason += " Also: " + "; ".join(_WHY[f] for f in raised[1:]) + "."
        if cells:
            reason += f" {counts[OK]} of {expected_quantity} cells OK. {NOTE}"
        return Decision(Status.UNCERTAIN, raised[0], present, counts, reason)

    if counts[OK] == expected_quantity:
        return Decision(Status.PASS, F.CELLS_OK, present, counts,
                        f"All {expected_quantity} cells OK: {_capacitors(present)} present, centred and the right size.")

    bad = [s for s in (MISSING, MISALIGNED, SIZE_ANOMALY) if counts[s]]
    shown = bad + ([REVIEW] if counts[REVIEW] else [])
    parts = [f"{counts[s]} {_LABEL[s]} ({_where(cells, s)})" for s in shown]
    reason = f"Only {counts[OK]} of {expected_quantity} cells OK: " + "; ".join(parts) + f". {NOTE}"
    if not bad:
        reason += " A cell to review is near a tolerance limit or overlaps a neighbour, so it is not judged automatically."
        return Decision(Status.UNCERTAIN, F.CELL_REVIEW, present, counts, reason)
    return Decision(Status.FAIL, _FAIL_CODE[bad[0]], present, counts, reason)
