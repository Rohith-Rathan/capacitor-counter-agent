"""Shared helpers for the Image Processing cards: a small copy of the working image, and its data: URL."""
from __future__ import annotations

import base64

import cv2
import numpy as np

THUMB_PX = 560


def thumb(rgb: np.ndarray) -> tuple[np.ndarray, float]:
    """(copy at most THUMB_PX on its long edge, scale from working pixels)."""
    s = min(1.0, THUMB_PX / max(rgb.shape[:2]))
    out = cv2.resize(rgb, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else rgb.copy()
    return out, s


def to_data_url(rgb: np.ndarray) -> str:
    ok, buf = cv2.imencode(".jpg", np.ascontiguousarray(rgb[:, :, ::-1]), [cv2.IMWRITE_JPEG_QUALITY, 72])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")
