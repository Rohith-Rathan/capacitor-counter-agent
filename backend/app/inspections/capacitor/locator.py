"""Capacitor localisation port.

- FullFrameLocator (`ocr_only`): no detector; the whole frame is the candidate. Results are
  always marked capacitor_verified=false. POC default until detector weights exist.
- YoloLocator (`yolo`): single-class YOLO detector with CUSTOM weights. No pretrained capacitor
  weights are known to exist; missing weights/package raise PipelinePending (never a stand-in).
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

from app.core.config import CapacitorSettings, Thresholds
from app.core.yolo import load_yolo
from app.inspections.capacitor.models import CapacitorCandidate


class Locator(Protocol):
    locator_required: bool

    def locate(self, rgb: np.ndarray) -> list[CapacitorCandidate]: ...


class FullFrameLocator:
    locator_required = False

    def locate(self, rgb: np.ndarray) -> list[CapacitorCandidate]:
        h, w = rgb.shape[:2]
        return [CapacitorCandidate(box=(0, 0, w, h), score=None)]


class YoloLocator:
    locator_required = True

    def __init__(self, weights: Path, min_confidence: float):
        self._model = load_yolo(weights, "capacitor_detector_weights", "Capacitor detector")
        self._min_confidence = min_confidence

    def locate(self, rgb: np.ndarray) -> list[CapacitorCandidate]:
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        result = self._model.predict(bgr, conf=self._min_confidence, verbose=False)[0]
        out: list[CapacitorCandidate] = []
        for box, conf in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist()):
            x1, y1, x2, y2 = (int(round(v)) for v in box)
            out.append(CapacitorCandidate(box=(x1, y1, x2, y2), score=float(conf)))
        return out


def build_locator(settings: CapacitorSettings, thresholds: Thresholds) -> Locator:
    if settings.locator_mode == "ocr_only":
        return FullFrameLocator()
    return YoloLocator(settings.yolo_weights, thresholds.locator_min_confidence)
