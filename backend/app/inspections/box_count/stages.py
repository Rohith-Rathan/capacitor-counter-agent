"""Per-step pictures for the "Image Processing" cards: each step of the OpenCV + YOLO check drawn onto the image.

Pure and cheap: nothing here runs unless the engine is asked to trace. Drawing happens on a small copy (see
core/stage_images.py), so the pictures are light enough to send with the result.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from app.core.stage_images import thumb
from app.inspections.box_count.grid_segmenter import Circle, Grid, GridLayout, _top_masks
from app.inspections.box_count.models import Cell, Instance
from app.inspections.box_count.whitecap import CapCheck

GREEN, RED, AMBER, PURPLE, BLUE, GREY = (22, 163, 74), (220, 38, 38), (217, 119, 6), (124, 58, 237), (2, 132, 199), (148, 163, 184)
CELL_COLOUR = {"OK": GREEN, "MISSING": RED, "MISALIGNED": AMBER, "SIZE_ANOMALY": PURPLE, "REVIEW": BLUE}

# (title, what the function does) per step; step 4 is built by the API, which owns validate_image
STEP_INFO = {
    4: ("Validate and resize", "validate_image in image_input.py checks the format, rotates the image upright and "
                               "shrinks it to at most 1280 px on the long edge."),
    5: ("Find the 5×10 grid", "yolo_grid in crosscheck.py fits the 5-column by 10-row lattice to the YOLO "
                              "detections; if that fails, fit_grid in grid_segmenter.py looks for white capacitor tops "
                              "instead. With BOX_DETECTOR=opencv only fit_grid runs."),
    6: ("Measure each cell", "yolo_circles in crosscheck.py takes the capacitor circle in every cell from the YOLO "
                             "detections (measure_cells in grid_segmenter.py with BOX_DETECTOR=opencv), then refit_grid "
                             "sharpens the grid position and spacing."),
    7: ("Classify the cells", "build_cells in cells.py labels each cell OK, missing, misaligned, size anomaly or "
                              "review from its diameter and centre shift in mm."),
    8: ("Check image reliability", "assess in reliability.py checks blur, blown-out or crushed pixels and whether the "
                                   "box is cut off."),
    9: ("Verdict", "decide_cells in decision.py turns the cells and flags into PASS, FAIL or REVIEW with a "
                          "reason."),
    10: ("Detect capacitors with YOLO", "YoloCounter in crosscheck.py runs the box segmenter weights, box_segmenter.pt (on the GPU when CUDA is "
                                        "available) and keeps every capacitor body it is confident about. Only runs "
                                        "with BOX_DETECTOR=yolo; it is listed first and numbered in order by the API."),
    11: ("Remove the wires", "wire_mask in whitecap.py marks yellow and black wire pixels (plus their blurred edges, 2 px) so "
                             "only the capacitor top is judged. Yellow on the picture = removed."),
    12: ("Check for a white cap", "check_caps in whitecap.py needs, inside each YOLO circle, mostly white pixels once wires are "
                                 "removed, forming a filled round disc. A circle with no white cap is not counted."),
    13: ("Count and verdict", "decide_count in engine.py compares the white-cap count with the expected quantity: "
                            "exactly equal passes; fewer or more fails."),
}


@dataclass(frozen=True, eq=False)
class Stage:
    step: int
    ms: float
    headline: str
    observation: str
    image: np.ndarray | None = None  # RGB thumbnail, or None for steps that have nothing to draw

    @property
    def title(self) -> str:
        return STEP_INFO[self.step][0]

    @property
    def detail(self) -> str:
        return STEP_INFO[self.step][1]


def draw_grid(rgb: np.ndarray, grid: Grid | None, layout: GridLayout) -> np.ndarray:
    img, s = thumb(rgb)
    if grid is None:  # show what OpenCV took for capacitor tops, so it is clear why no lattice fitted
        top, _ = _top_masks(rgb, layout)
        mask = cv2.resize(top, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_AREA) > 0.5
        img[mask] = (0.55 * img[mask] + 0.45 * np.array(GREEN)).astype(np.uint8)
        return img
    for r in range(layout.rows):
        for c in range(layout.cols):
            cv2.circle(img, (int((grid.x0 + c * grid.px) * s), int((grid.y0 + r * grid.py) * s)), 4, RED, -1)
    cv2.rectangle(img, (int((grid.x0 - grid.px / 2) * s), int((grid.y0 - grid.py / 2) * s)),
                  (int((grid.x0 + (layout.cols - 0.5) * grid.px) * s), int((grid.y0 + (layout.rows - 0.5) * grid.py) * s)),
                  AMBER, 2)
    return img


def draw_circles(rgb: np.ndarray, circles: list[Circle | None]) -> np.ndarray:
    img, s = thumb(rgb)
    for c in circles:
        if c is not None:
            cv2.circle(img, (int(c[0] * s), int(c[1] * s)), max(2, int(c[2] * s)), GREEN, 2)
    return img


def draw_cells(rgb: np.ndarray, cells: list[Cell]) -> np.ndarray:
    img, s = thumb(rgb)
    for c in cells:
        x1, y1, x2, y2 = (v * s for v in c.box)
        cv2.ellipse(img, (int((x1 + x2) / 2), int((y1 + y2) / 2)), (max(2, int((x2 - x1) / 2)), max(2, int((y2 - y1) / 2))),
                    0, 0, 360, CELL_COLOUR[c.status], 2)
    return img


def draw_region(rgb: np.ndarray, mask: np.ndarray, ok: bool) -> np.ndarray:
    img, s = thumb(rgb)
    x, y, w, h = cv2.boundingRect(mask.astype(np.uint8))
    cv2.rectangle(img, (int(x * s), int(y * s)), (int((x + w) * s), int((y + h) * s)), GREEN if ok else AMBER, 3)
    return img


def draw_instances(rgb: np.ndarray, instances: list[Instance], min_score: float) -> np.ndarray:
    img, s = thumb(rgb)
    for i in instances:
        x1, y1, x2, y2 = (int(v * s) for v in i.box)
        cv2.rectangle(img, (x1, y1), (x2, y2), GREEN if i.score >= min_score else GREY, 2)
    return img


def draw_wires(rgb: np.ndarray, wires: np.ndarray) -> np.ndarray:
    img, s = thumb(rgb)
    mask = cv2.resize(wires.astype(np.uint8), (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
    img[mask] = (0.35 * img[mask] + 0.65 * np.array(AMBER)).astype(np.uint8)
    return img


def draw_checks(rgb: np.ndarray, checks: list[CapCheck]) -> np.ndarray:
    img, s = thumb(rgb)
    for c in checks:
        cv2.circle(img, (int(c.x * s), int(c.y * s)), max(2, int(c.r * s)), GREEN if c.ok else RED, 2)
    return img
