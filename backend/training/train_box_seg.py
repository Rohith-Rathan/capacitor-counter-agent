"""Fine-tune a YOLO segmentation model for the box segmenter (Spec 002, T040).

Run from `backend/`:   .venv\\Scripts\\python -m training.train_box_seg [--epochs 100] [--device cpu]

Starts from a public COCO-pretrained segmentation checkpoint (downloaded by ultralytics on first use),
trains on training/box_seg/dataset (see prepare_dataset.py) and, with --install, copies the best weights
to the path the API loads (DEFAULT_BOX_WEIGHTS in box_count/config.py, models/box_segmenter_v2.pt). It never overwrites existing weights
without --force.

Validation mAP is NOT counting accuracy. Whether the pipeline may PASS a box is decided only by
calibration (calibration/calibrate_box.py, T041) on held-out boxes the detector never saw.
CPU training at imgsz 1280 is slow; the dataset folder is portable, so the same command can run on a GPU
machine (pass --device 0) and the resulting best.pt copied back.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.inspections.box_count.config import DEFAULT_BOX_WEIGHTS  # noqa: E402  one source for what the API loads
from training.prepare_dataset import CLASSES, DEFAULT_OUT  # noqa: E402

RUNS_DIR = BACKEND_DIR / "training" / "box_seg" / "runs"
INSTALL_PATH = DEFAULT_BOX_WEIGHTS


def install_weights(best: Path, target: Path, *, force: bool) -> None:
    """Copy trained weights to the API's path after checking they carry the expected classes."""
    from ultralytics import YOLO

    names = tuple(YOLO(str(best)).names[i] for i in range(len(CLASSES)))
    if names != CLASSES:
        raise SystemExit(f"refusing to install: model classes {names} != {CLASSES}")
    if target.exists() and not force:
        raise SystemExit(f"{target} already exists; pass --force to replace it.")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best, target)
    print(f"installed {best} -> {target}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, default=DEFAULT_OUT / "dataset.yaml")
    ap.add_argument("--model", default="yolo11n-seg.pt", help="pretrained segmentation checkpoint to start from")
    ap.add_argument("--imgsz", type=int, default=1280, help="must equal BOX_IMGSZ used by the API")
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--batch", type=int, default=2)
    ap.add_argument("--device", default="cpu", help="cpu, or a CUDA index such as 0")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--mask-ratio", type=int, default=4, help="mask supervision is imgsz/ratio; 8 cuts GPU memory ~4x (4 GB cards)")
    ap.add_argument("--patience", type=int, default=30, help="stop after this many epochs without improvement")
    ap.add_argument("--name", default="box_seg")
    ap.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    ap.add_argument("--install", action="store_true", help="copy best.pt to the weights path the API loads (see README)")
    ap.add_argument("--force", action="store_true", help="allow --install to replace existing weights")
    args = ap.parse_args(argv)

    if not args.data.is_file():
        print(f"ERROR: {args.data} not found. Run: python -m training.prepare_dataset", file=sys.stderr)
        return 1
    if args.install and INSTALL_PATH.exists() and not args.force:
        print(f"ERROR: {INSTALL_PATH} already exists; pass --force with --install to replace it.", file=sys.stderr)
        return 1

    from ultralytics import YOLO, settings

    settings.update({"sync": False})  # no anonymous analytics upload from this machine
    model = YOLO(args.model)
    results = model.train(data=str(args.data), imgsz=args.imgsz, epochs=args.epochs, batch=args.batch,
                          device=args.device, workers=args.workers, patience=args.patience, mask_ratio=args.mask_ratio,
                          project=str(args.runs_dir), name=args.name, exist_ok=True, plots=True)
    best = Path(results.save_dir) / "weights" / "best.pt"
    print(f"\nbest weights: {best}")
    metrics = getattr(results, "results_dict", {})
    for key in ("metrics/precision(M)", "metrics/recall(M)", "metrics/mAP50(M)", "metrics/mAP50-95(M)"):
        if key in metrics:
            print(f"  {key}: {metrics[key]:.3f}")
    print("These are detector metrics on the val split, not counting accuracy (see calibration, T041).")
    if args.install:
        install_weights(best, INSTALL_PATH, force=args.force)
    else:
        print(f"Not installed. To use it: re-run with --install, or copy it to {INSTALL_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
