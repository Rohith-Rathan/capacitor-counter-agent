"""BoxCountEngine v2: YOLO finds the capacitors -> OpenCV removes the wires and checks each circle is a white round cap ->
count them -> less than, equal to or more than the expected quantity. No fixed grid, so a box may hold any number.
The v1 grid engine is kept in engine_v1.py (BOX_DETECTOR=opencv).

Imports nothing from FastAPI, upload handling or output adapters (FR-014).
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from app.core.config import ConfigError
from app.core.image_input import ValidatedImage
from app.core.schemas import BOX_FLAG_ORDER, BoxReasonCode as F, DetectorVerdict, Status
from app.inspections.box_count import stages as viz
from app.inspections.box_count.config import BoxCountSettings, BoxThresholds
from app.inspections.box_count.crosscheck import YoloCounter, yolo_detections
from app.inspections.box_count.models import BoxRegion, Cell, Decision
from app.inspections.box_count.reliability import assess
from app.inspections.box_count.whitecap import CapCheck, check_caps, wire_mask


@dataclass(frozen=True)
class Outcome:
    cells: list[Cell]
    flags: set[F]
    decision: Decision
    elapsed_ms: int = 0
    verdicts: tuple[DetectorVerdict, ...] = ()
    stages: tuple[viz.Stage, ...] = ()


def _cell(n: int, c: CapCheck) -> Cell:
    """No grid, so no row/col: `row` is the capacitor's number and `col` is 1. Rejected circles are shown as MISSING."""
    return Cell(n, 1, "OK" if c.ok else "MISSING", None, None, (int(c.x - c.r), int(c.y - c.r), int(c.x + c.r), int(c.y + c.r)))


def decide_count(count: int, rejected: int, expected: int, flags: set[F]) -> Decision:
    counts = {"OK": count, "MISSING": rejected}
    note = f" {rejected} YOLO detection{'' if rejected == 1 else 's'} had no white cap and {'was' if rejected == 1 else 'were'} not counted." if rejected else ""
    raised = [f for f in BOX_FLAG_ORDER if f in flags]
    if raised:
        return Decision(Status.UNCERTAIN, raised[0], count, counts,
                        f"The count cannot be trusted: {raised[0].value.replace('_', ' ').lower()}. {count} white caps counted of {expected} expected.{note}")
    if count == expected:
        return Decision(Status.PASS, F.CELLS_OK, count, counts, f"Exactly {expected} capacitors: every one has a white cap.{note}")
    if count < expected:
        return Decision(Status.FAIL, F.CELL_MISSING, count, counts,
                        f"Fewer than {expected}: {count} capacitors counted, {expected - count} missing.{note}")
    return Decision(Status.FAIL, F.COUNT_EXCESS, count, counts,
                    f"More than {expected}: {count} capacitors counted, {count - expected} too many.{note}")


class BoxCountEngine:
    def __init__(self, settings: BoxCountSettings, thresholds: BoxThresholds, counter: YoloCounter | None = None):
        if counter is None:
            raise ConfigError("the v2 box count needs working YOLO weights (BOX_SEGMENTER_WEIGHTS); BOX_DETECTOR=opencv runs v1")
        self._settings, self._thresholds, self._counter = settings, thresholds, counter

    def inspect(self, image: ValidatedImage, trace: bool = False) -> Outcome:
        started = mark = time.perf_counter()
        stages: list[viz.Stage] = []
        rgb, expected = image.rgb, self._settings.expected_quantity

        def add(step: int, headline: str, observation: str, draw=None) -> None:
            nonlocal mark
            ms = (time.perf_counter() - mark) * 1000
            if trace:
                stages.append(viz.Stage(step, round(ms, 1), headline, observation, draw() if draw else None))
            mark = time.perf_counter()  # drawing is not charged to the next step

        dets = yolo_detections(self._counter, rgb)
        add(10, f"{len(dets)} capacitors detected",
            f"Green circles are the capacitors YOLO found on the {self._counter.device} (confidence at least "
            f"{self._counter.min_score:.2f}). Weaker detections are ignored.", lambda: viz.draw_circles(rgb, dets))
        checks = check_caps(rgb, dets)  # also drops duplicate detections of one capacitor
        add(11, "Wires removed", "Yellow and black wire pixels (and their blurred edges) are painted out; what is left in each circle is judged.",
            lambda: viz.draw_wires(rgb, wire_mask(rgb)))
        count = sum(c.ok for c in checks)
        add(12, f"{count} of {len(checks)} circles have a white cap",
            "Green = a white, round, filled cap. Red = no white cap under that circle (nothing there, or not a capacitor): not counted.",
            lambda: viz.draw_checks(rgb, checks))
        h, w = rgb.shape[:2]
        report = assess(rgb, BoxRegion(np.ones((h, w), bool), 1.0, False), [], self._thresholds)  # blur / exposure only
        flags = set(report.flags)
        add(8, ", ".join(f.value for f in BOX_FLAG_ORDER if f in flags) or "No problems found",
            f"Blur score {report.blur_score:.0f}; {report.saturated_fraction * 100:.1f}% of pixels blown out or crushed.")
        decision = decide_count(count, len(checks) - count, expected, flags)
        add(13, f"{decision.status.value} · {count} capacitors", decision.reason)
        cells = [_cell(n, c) for n, c in enumerate(checks, 1)]
        return Outcome(cells, flags, decision, int((time.perf_counter() - started) * 1000), (), tuple(stages))
