"""Per-step pictures for the capacitor "Image Processing" cards (steps 3-9). Built only when the engine is traced."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from app.core.stage_images import thumb
from app.inspections.capacitor.models import CapacitorCandidate, MfdReading, OcrLine

GREEN, AMBER, GREY = (22, 163, 74), (217, 119, 6), (148, 163, 184)

# (title, what the function does); step 3 is built by the API, which owns validate_image
STEP_INFO = {
    3: ("Validate and resize", "validate_image in image_input.py checks the format, rotates the image upright and "
                               "shrinks it for reading, keeping a high-resolution copy for the zoomed re-read."),
    4: ("Locate the capacitor", "build_locator in locator.py: ocr_only treats the whole image as the capacitor; "
                                "yolo mode crops it with a YOLO detector."),
    5: ("Prepare the crop", "_roi in engine.py adds a margin, upscales to at least 640 px and boosts contrast "
                            "(detector crops only)."),
    6: ("First OCR read", "PaddleOcrEngine in ocr.py reads all the text on the GPU (CPU if no CUDA); if no MFD is "
                          "found it rotates the image 90, 180 and 270 degrees and reads again while time remains."),
    7: ("Parse the MFD", "parse_lines in parser.py keeps only a number attached to a capacitance unit (MFD, UF); "
                        "voltage, dates and reference numbers are ignored."),
    8: ("Zoom confirm", "_zoom_confirm in engine.py re-reads each value from a zoomed crop of the original-resolution "
                       "pixels (same OCR device); a value is trusted only if the second read agrees."),
    9: ("Decide", "decide in decision.py applies ordered rules, first match wins; an uncertain reading can never "
                  "become PASS."),
}


@dataclass(frozen=True, eq=False)
class Stage:
    step: int
    ms: float
    headline: str
    observation: str
    image: np.ndarray | None = None

    @property
    def title(self) -> str:
        return STEP_INFO[self.step][0]

    @property
    def detail(self) -> str:
        return STEP_INFO[self.step][1]


@dataclass
class Trace:
    """What the engine saw at each step of the first candidate; filled in only when tracing."""

    locate_ms: float = 0.0
    prep_ms: float = 0.0
    ocr_ms: float = 0.0
    parse_ms: float = 0.0
    zoom_ms: float = 0.0
    candidates: list[CapacitorCandidate] = field(default_factory=list)
    roi: np.ndarray | None = None          # what the first OCR pass was given
    ocr_image: np.ndarray | None = None    # the (rotated) image of the last first-phase pass
    lines: list[OcrLine] = field(default_factory=list)
    rotation: int = 0
    passes: int = 0
    parsed: list[MfdReading] = field(default_factory=list)  # before the zoomed confirmation
    zoom_crop: np.ndarray | None = None


def _polys(img: np.ndarray, s: float, polygons, colour, width: int = 2) -> None:
    for poly in polygons:
        if poly:
            cv2.polylines(img, [np.array([(x * s, y * s) for x, y in poly], np.int32)], True, colour, width)


def draw_candidates(rgb: np.ndarray, candidates: list[CapacitorCandidate]) -> np.ndarray:
    img, s = thumb(rgb)
    for c in candidates:
        x1, y1, x2, y2 = (int(v * s) for v in c.box)
        cv2.rectangle(img, (x1 + 3, y1 + 3), (x2 - 3, y2 - 3), GREEN, 3)
    return img


def draw_lines(rgb: np.ndarray, lines: list[OcrLine]) -> np.ndarray:
    img, s = thumb(rgb)
    _polys(img, s, [l.polygon for l in lines], GREEN)
    return img


def draw_readings(rgb: np.ndarray, lines: list[OcrLine], readings: list[MfdReading]) -> np.ndarray:
    img, s = thumb(rgb)
    _polys(img, s, [l.polygon for l in lines], GREY, 1)
    for r in readings:
        if r.bbox:
            x1, y1, x2, y2 = (int(v * s) for v in r.bbox)
            cv2.rectangle(img, (x1, y1), (x2, y2), AMBER, 3)
    return img


def short(text: str, n: int = 22) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"
