"""v1 (frozen, BOX_DETECTOR=opencv): BoxCountEngine for the fixed 5 x 10 grid: fit grid -> measure cells -> classify -> decide. v2 is engine.py.

OpenCV judges every cell; an optional YOLO counter (crosscheck.py) only double-checks the count. Imports nothing from FastAPI,
upload handling or output adapters (FR-014). Without a grid no cell can be judged, so no cells are reported.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace

import numpy as np

from app.core.config import ConfigError
from app.core.image_input import ValidatedImage
from app.core.schemas import BOX_FLAG_ORDER, BoxReasonCode as F, DetectorVerdict
from app.inspections.box_count.cells import build_cells
from app.inspections.box_count.config import BoxCountSettings, BoxThresholds
from app.inspections.box_count.crosscheck import YoloCounter, cross_check, yolo_circles, yolo_detections, yolo_grid
from app.inspections.box_count import stages as viz
from app.inspections.box_count.decision import decide_cells
from app.inspections.box_count.geometry import extent, touches_border
from app.inspections.box_count.grid_segmenter import Grid, GridLayout, fit_grid, measure_cells, refit_grid
from app.inspections.box_count.models import BoxRegion, Cell, Decision
from app.inspections.box_count.reliability import assess


@dataclass(frozen=True)
class Outcome:
    cells: list[Cell]
    flags: set[F]
    decision: Decision
    elapsed_ms: int = 0
    verdicts: tuple[DetectorVerdict, ...] = ()
    stages: tuple[viz.Stage, ...] = ()  # steps 5-10, only when inspect(trace=True)


log = logging.getLogger("inspection.box_count")


def _grid_region(grid: Grid, shape, layout: GridLayout, margin: int) -> BoxRegion:
    """The fitted grid rectangle, clipped to the frame; it touches the border if the grid does not fit with margin."""
    h, w = shape[:2]
    mask = np.zeros((h, w), bool)
    y0, y1 = int(grid.y0 - grid.py / 2), int(grid.y0 + (layout.rows - 1) * grid.py + grid.py / 2)
    x0, x1 = int(grid.x0 - grid.px / 2), int(grid.x0 + (layout.cols - 1) * grid.px + grid.px / 2)
    mask[max(0, y0):min(h, y1), max(0, x0):min(w, x1)] = True
    return BoxRegion(mask=mask, score=1.0, touches_border=touches_border(extent(mask), mask.shape, margin))


class BoxCountEngine:
    def __init__(self, settings: BoxCountSettings, thresholds: BoxThresholds, layout: GridLayout | None = None,
                 refine: bool = True, counter: YoloCounter | None = None, detector: str = "opencv"):
        if detector == "yolo" and counter is None:
            raise ConfigError("BOX_DETECTOR=yolo needs working YOLO weights (BOX_SEGMENTER_WEIGHTS)")
        self._yolo_primary = detector == "yolo"
        self._settings = settings
        self._thresholds = thresholds
        self._layout = layout or GridLayout()
        self._counter = counter  # None = OpenCV only
        self._refine = refine  # False = the original Hough-only measurement, kept for comparison
        cells = self._layout.rows * self._layout.cols
        if settings.expected_quantity != cells:
            raise ConfigError(f"expected_quantity must be {cells}: the box is checked as a {self._layout.cols} x "
                              f"{self._layout.rows} grid, so PASS means every one of those cells is OK")

    @property
    def layout(self) -> GridLayout:
        return self._layout

    def inspect(self, image: ValidatedImage, grid_hint: Grid | None = None, trace: bool = False) -> Outcome:
        """trace=True also records one Stage (time, result, picture) per step for the Image Processing cards."""
        started = mark = time.perf_counter()
        stages: list[viz.Stage] = []
        rgb, layout, lim = image.rgb, self._layout, self._thresholds.cell
        status_label = {"PASS": "PASS", "FAIL": "FAIL", "UNCERTAIN": "REVIEW"}

        def lap() -> float:
            return (time.perf_counter() - mark) * 1000

        def add(step: int, ms: float, headline: str, observation: str, draw=None) -> None:
            nonlocal mark
            if trace:
                stages.append(viz.Stage(step, round(ms, 1), headline, observation, draw() if draw else None))
            mark = time.perf_counter()  # drawing is not charged to the next step

        dets = yolo_detections(self._counter, rgb) if self._yolo_primary else []
        if self._yolo_primary:
            n = self._settings.expected_quantity
            add(10, lap(), f"{len(dets)} capacitors detected",
                f"Green circles are the capacitors YOLO found on the {self._counter.device} (confidence at least "
                f"{self._counter.min_score:.2f}); {n} are expected. Weaker detections are ignored.",
                lambda: viz.draw_circles(rgb, dets))
        grid = (yolo_grid(dets, layout) if self._yolo_primary else None) or fit_grid(rgb, layout, grid_hint)  # YOLO centres first
        add(5, lap(), "Grid found" if grid else "No grid found",
            f"Cell pitch {grid.px:.0f} × {grid.py:.0f} px. Red dots are the 50 cell centres, the amber frame is the box." if grid else
            "Capacitor tops are not clearly whiter than the gaps between cells, so this is not a neat 5×10 layout "
            "(green = what OpenCV treats as a capacitor top). Measuring and classifying are skipped.",
            lambda: viz.draw_grid(rgb, grid, layout))
        cells: list[Cell] = []
        box = None
        if grid is not None:
            if self._yolo_primary:  # YOLO finds the capacitors, OpenCV's grid judges them
                circles = yolo_circles(dets, grid, layout)
            else:
                circles = measure_cells(rgb, grid, layout, lim.occupancy_min, self._refine)
            if self._refine:
                grid = refit_grid(grid, circles, layout)  # sub-pixel origin and pitch, so mm are not +-1 px off
            found = sum(c is not None for c in circles)
            add(6, lap(), f"{found} of {len(circles)} circles found",
                f"Green circles are what {'YOLO' if self._yolo_primary else 'OpenCV'} found. A cell with no circle is empty or too tangled to measure.",
                lambda: viz.draw_circles(rgb, circles))
            cells = build_cells(grid, circles, layout, lim)
            counts = {s: sum(c.status == s for c in cells) for s in viz.CELL_COLOUR}
            add(7, lap(), " · ".join(f"{n} {s.lower().replace('_', ' ')}" for s, n in counts.items() if n) or "No cells",
                "Green = OK, red = missing, amber = misaligned, purple = size anomaly, blue = review.",
                lambda: viz.draw_cells(rgb, cells))
            box = _grid_region(grid, rgb.shape, layout, self._thresholds.reliability.edge_margin_px)
        else:
            add(6, 0, "Skipped", "No grid, so there is nothing to measure.")
            add(7, 0, "Skipped", "No cells were measured, so none can be classified.")
        report = assess(rgb, box, [], self._thresholds)  # image quality + box visibility
        flags = set(report.flags)
        if grid is not None and min(grid.px, grid.py) < lim.min_pitch_px:
            flags.add(F.LOW_RESOLUTION)
        add(8, lap(), ", ".join(f.value for f in BOX_FLAG_ORDER if f in flags) or "No problems found",
            f"Blur score {report.blur_score:.0f}; {report.saturated_fraction * 100:.1f}% of pixels blown out or crushed. "
            + ("Green frame = box fully in view." if box is not None and not flags else
               "Amber frame = a problem was raised." if box is not None else "No box region to outline."),
            (lambda: viz.draw_region(rgb, box.mask, not flags)) if box is not None else None)
        decision = decide_cells(cells, flags, self._settings.expected_quantity)
        if grid is None and self._yolo_primary:  # the layout cannot be verified, but YOLO's count is still real
            n = len(dets)
            decision = replace(decision, detected_count=n,
                               reason=f"{decision.reason} YOLO counted {n} of {self._settings.expected_quantity} capacitors.")
        add(9, lap(), f"{status_label[decision.status.value]}"
            + (f" · {decision.detected_count} of {self._settings.expected_quantity} present"
               if decision.detected_count is not None else ""), decision.reason)
        # YOLO count check (step 10) is hidden for now: the result is OpenCV only. Re-enable by restoring this block.
        # yolo_count, instances = None, []
        # if self._counter is not None:
        #     try:
        #         instances = self._counter.detect(rgb)
        #         yolo_count = self._counter.counted(instances)
        #     except Exception:  # a failing cross-check must not take the OpenCV result down with it
        #         log.exception("YOLO count failed; using the OpenCV result only")
        # if yolo_count is not None:
        #     add(10, lap(), f"YOLO counted {yolo_count}",
        #         f"Green boxes are counted (confidence at least {self._counter.min_score:.2f}); grey ones are weaker "
        #         "and ignored. The count is compared with OpenCV's in the verdict table.",
        #         lambda: viz.draw_instances(rgb, instances, self._counter.min_score))
        # else:
        #     add(10, 0, "Off", "YOLO cross-check is off or failed (weights missing, or BOX_YOLO_CROSSCHECK=0).")
        yolo_count = None
        decision, verdicts = cross_check(decision, yolo_count, self._settings.expected_quantity)
        return Outcome(cells, flags, decision, int((time.perf_counter() - started) * 1000), tuple(verdicts),
                       tuple(stages))
