"""Runtime gate (plan U3): prove the OCR model loads and runs on this machine.

Usage (from backend/):  .venv\\Scripts\\python scripts\\check_ocr_runtime.py [image]
Exit code 0 = OCR ran and returned lines; non-zero = OCR unusable here.
"""
from __future__ import annotations

import sys
import time
from importlib import metadata
from pathlib import Path

import os

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

import numpy as np
from PIL import Image

DEFAULT_SAMPLE = Path(__file__).resolve().parents[1] / "calibration" / "samples" / "amcap_2p25_mfd.png"


def main() -> int:
    image_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SAMPLE
    for pkg in ("paddlepaddle", "paddleocr", "opencv-python-headless", "numpy", "pillow"):
        try:
            print(f"{pkg}=={metadata.version(pkg)}")
        except metadata.PackageNotFoundError:
            print(f"{pkg}: NOT INSTALLED")
            return 2

    from app.core.config import load_settings

    settings = load_settings()
    img = Image.open(image_path).convert("RGB")
    if max(img.size) > settings.max_long_edge:
        scale = settings.max_long_edge / max(img.size)
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.Resampling.LANCZOS)
    rgb = np.array(img)
    print(f"image: {image_path.name} {rgb.shape[1]}x{rgb.shape[0]}")

    t0 = time.perf_counter()
    from paddleocr import PaddleOCR

    ocr = PaddleOCR(
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=True,
        text_detection_model_name=settings.ocr_det_model,
        text_recognition_model_name=settings.ocr_rec_model,
        cpu_threads=settings.ocr_cpu_threads,
        enable_mkldnn=False,  # oneDNN path crashes on Windows CPU (PaddlePaddle 3.3.1 PIR bug)
    )
    print(f"load_s={time.perf_counter() - t0:.2f}")

    for i in range(2):
        t1 = time.perf_counter()
        results = ocr.predict(rgb)
        print(f"run{i + 1}_s={time.perf_counter() - t1:.2f}")

    lines = 0
    for res in results:
        data = res if isinstance(res, dict) else res.json["res"]
        for text, score in zip(data["rec_texts"], data["rec_scores"]):
            lines += 1
            print(f"  {score:.3f}  {text}")
    print(f"lines={lines}")
    return 0 if lines > 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
