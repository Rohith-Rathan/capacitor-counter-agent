"""Segmentation port for the box-count pipeline.

YoloSegmenter runs a YOLO instance-segmentation model with CUSTOM weights (classes `capacitor_body`
and `packing_box`). No pretrained model for these classes is known to exist: missing weights or a
missing ultralytics package raise PipelinePending via core.yolo.load_yolo. There is no stand-in detector.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from app.core.yolo import load_yolo
from app.inspections.box_count.config import BoxThresholds
from app.inspections.box_count.models import CAPACITOR_BODY, PACKING_BOX, Instance

_CLASSES = (CAPACITOR_BODY, PACKING_BOX)


class BodySegmenter(Protocol):
    def segment(self, rgb: np.ndarray) -> list[Instance]:
        """Instances with boolean masks at the size of `rgb` (H x W)."""
        ...


class YoloSegmenter:
    def __init__(self, weights: Path, imgsz: int, min_confidence: float):
        self._model = load_yolo(weights, "box_segmentation_weights", "Box segmenter")
        self._imgsz = imgsz
        self._min_confidence = min_confidence

    @classmethod
    def from_thresholds(cls, weights: Path, imgsz: int, thresholds: BoxThresholds) -> "YoloSegmenter":
        """Ask the model for everything the filters may still use: ambiguous-band bodies and the box."""
        floor = min(thresholds.detection.instance_ambiguous_floor, thresholds.detection.box_min_score)
        return cls(weights, imgsz, floor)

    @property
    def device(self) -> str:
        """Where inference runs. Ultralytics picks the device on the first predict (model.device stays 'cpu'), so ask the predictor after warm-up."""
        device = getattr(getattr(self._model, "predictor", None), "device", None)
        return "GPU" if getattr(device, "type", "cpu") == "cuda" else "CPU"

    def segment(self, rgb: np.ndarray) -> list[Instance]:
        height, width = rgb.shape[:2]
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        result = self._model.predict(bgr, imgsz=self._imgsz, conf=self._min_confidence, verbose=False)[0]
        if result.masks is None or result.boxes is None:
            return []
        out: list[Instance] = []
        for polygon, cls_id, score in zip(result.masks.xy, result.boxes.cls.tolist(), result.boxes.conf.tolist()):
            name = result.names[int(cls_id)]
            if name not in _CLASSES or len(polygon) < 3:
                continue
            mask = np.zeros((height, width), dtype=np.uint8)
            cv2.fillPoly(mask, [np.round(np.asarray(polygon)).astype(np.int32)], 1)
            if not mask.any():
                continue
            ys, xs = np.nonzero(mask)
            out.append(Instance(cls=name, score=float(score), mask=mask.astype(bool),
                                box=(int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)))
        return out
