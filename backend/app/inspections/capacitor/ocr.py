"""OCR port and PaddleOCR adapter, plus small image helpers for the zoomed re-read."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from app.core.config import CapacitorSettings
from app.core.errors import PipelinePending
from app.inspections.capacitor.models import OcrLine


class OcrEngine(Protocol):
    def read(self, rgb: np.ndarray) -> list[OcrLine]: ...


def _add_cuda_dlls() -> None:
    """Put the pip-installed CUDA runtime (nvidia-*-cu11 wheels) on PATH: the Windows Paddle GPU wheel does not bundle it."""
    for base in (Path(sys.prefix) / "Lib" / "site-packages" / "nvidia", Path(sys.prefix) / "lib" / "site-packages" / "nvidia"):
        for bin_dir in base.glob("*/bin"):
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


class PaddleOcrEngine:
    """PaddleOCR on the GPU when Paddle has CUDA, else CPU. Models are loaded once. Not thread-safe: callers serialise access."""

    def __init__(self, settings: CapacitorSettings):
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        _add_cuda_dlls()
        try:
            from paddleocr import PaddleOCR  # before paddle: it imports torch, which cannot load after paddle's DLLs
            import paddle
        except ImportError as exc:
            raise PipelinePending(["paddleocr_package"], "paddleocr is not installed.") from exc
        gpu = paddle.device.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0
        self.device = "GPU" if gpu else "CPU"
        try:
            self._ocr = PaddleOCR(
                device="gpu:0" if gpu else "cpu",
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=True,
                text_detection_model_name=settings.ocr_det_model,
                text_recognition_model_name=settings.ocr_rec_model,
                cpu_threads=settings.ocr_cpu_threads,
                # The oneDNN path crashes on Windows CPU with PaddlePaddle 3.3.1 (research D17).
                enable_mkldnn=False,
            )
        except Exception as exc:  # model download/load failure -> pending, not a crash
            raise PipelinePending(["ocr_models"], f"OCR models could not be loaded: {exc}") from exc
        self.read(np.full((256, 256, 3), 255, np.uint8))  # first GPU call costs ~4 s; pay it at startup, not on the first request

    def read(self, rgb: np.ndarray) -> list[OcrLine]:
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])  # PaddleOCR expects OpenCV (BGR) arrays
        lines: list[OcrLine] = []
        for res in self._ocr.predict(bgr):
            for text, score, poly in zip(res["rec_texts"], res["rec_scores"], res["rec_polys"]):
                lines.append(
                    OcrLine(
                        text=str(text),
                        score=float(score),
                        polygon=tuple((float(x), float(y)) for x, y in np.asarray(poly).reshape(-1, 2)),
                    )
                )
        return lines


# ---- image helpers ---------------------------------------------------------------------------
def rotate_cw(arr: np.ndarray, degrees: int) -> np.ndarray:
    """Rotate clockwise by a multiple of 90 degrees."""
    return np.ascontiguousarray(np.rot90(arr, k=(-degrees // 90) % 4))


def enhance_contrast(rgb: np.ndarray) -> np.ndarray:
    """CLAHE on luminance only (no binarisation). Used for detector crops."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    lab[:, :, 0] = clahe.apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def crop_box(arr: np.ndarray, box: tuple[float, float, float, float]) -> np.ndarray:
    h, w = arr.shape[:2]
    x0 = max(0, int(box[0]))
    y0 = max(0, int(box[1]))
    x1 = min(w, int(round(box[2])))
    y1 = min(h, int(round(box[3])))
    return np.ascontiguousarray(arr[y0:y1, x0:x1])


def resize_by(arr: np.ndarray, factor: float) -> np.ndarray:
    if abs(factor - 1.0) < 1e-3:
        return arr
    h, w = arr.shape[:2]
    interp = cv2.INTER_CUBIC if factor > 1 else cv2.INTER_AREA
    return cv2.resize(arr, (max(1, round(w * factor)), max(1, round(h * factor))), interpolation=interp)
