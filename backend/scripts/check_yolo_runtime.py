"""Runtime gate (Spec 002 plan U3): prove ultralytics/torch import and run on this machine.

Usage (from backend/):
    .venv\\Scripts\\python scripts\\check_yolo_runtime.py                       # import check only
    .venv\\Scripts\\python scripts\\check_yolo_runtime.py --weights W.pt --image I.png

Import-only mode proves the packages load. With --weights and --image it also loads the weights,
runs one prediction and prints load/inference time and the instance count per class.
Exit code 0 = ran; non-zero = unusable here. No stand-in model is ever used.
"""
from __future__ import annotations

import argparse
import sys
import time
from importlib import metadata
from pathlib import Path

PACKAGES = ("torch", "torchvision", "ultralytics", "opencv-python-headless", "numpy")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weights", type=Path)
    parser.add_argument("--image", type=Path)
    parser.add_argument("--imgsz", type=int, default=1280)
    args = parser.parse_args(argv)

    for pkg in PACKAGES:
        try:
            print(f"{pkg}=={metadata.version(pkg)}")
        except metadata.PackageNotFoundError:
            print(f"{pkg}: NOT INSTALLED")
            return 2

    t0 = time.perf_counter()
    try:
        import torch
        from ultralytics import YOLO
    except Exception as exc:  # report, never fall back
        print(f"IMPORT FAILED: {type(exc).__name__}: {exc}")
        return 3
    print(f"import ok in {time.perf_counter() - t0:.1f}s; cuda_available={torch.cuda.is_available()}")

    if not args.weights and not args.image:
        print("import-only check passed (no weights/image given: inference NOT measured)")
        return 0
    if not (args.weights and args.image):
        print("give both --weights and --image to measure inference")
        return 4
    for path in (args.weights, args.image):
        if not path.is_file():
            print(f"file not found: {path}")
            return 5

    t0 = time.perf_counter()
    model = YOLO(str(args.weights))
    print(f"weights loaded in {time.perf_counter() - t0:.1f}s")
    t0 = time.perf_counter()
    result = model.predict(str(args.image), imgsz=args.imgsz, verbose=False, device="cpu")[0]
    print(f"inference {time.perf_counter() - t0:.2f}s at imgsz={args.imgsz} (first call includes warm-up)")
    names = result.names
    counts: dict[str, int] = {}
    for cls in (result.boxes.cls.tolist() if result.boxes is not None else []):
        counts[names[int(cls)]] = counts.get(names[int(cls)], 0) + 1
    print(f"instances by class: {counts or 'none'}; masks={'yes' if result.masks is not None else 'no'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
