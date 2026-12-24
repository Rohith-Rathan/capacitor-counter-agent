"""Convert labelme annotations into a YOLO-seg dataset for the box segmenter (Spec 002, T040).

Run from `backend/`:   .venv\\Scripts\\python -m training.prepare_dataset

Input  : backend/training/box_seg/raw/   images + labelme .json files (one per image)
         Classes: `capacitor_body` (body footprint only, never wires) and `packing_box` (inner box region).
         File names: `<box_id>__<anything>.jpg` so images of one physical box stay in one split.
Output : backend/training/box_seg/dataset/   images/{train,val}, labels/{train,val}, dataset.yaml, manifest.json

Images are re-encoded the way the API sees them (EXIF orientation applied, long edge <= imgsz), and
each JSON's recorded size must match the oriented original, so labels and pixels cannot be silently rotated apart.
Training box_ids must never be used for calibration: pass --calibration-labels to enforce that.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

from PIL import Image, ImageOps

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.image_input import _resize_long_edge  # noqa: E402  same resize as inference
from calibration.common import stratified_split  # noqa: E402

CLASSES = ("capacitor_body", "packing_box")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
DEFAULT_RAW = BACKEND_DIR / "training" / "box_seg" / "raw"
DEFAULT_OUT = BACKEND_DIR / "training" / "box_seg" / "dataset"


class DatasetError(ValueError):
    """The annotations are not usable; the message names the file."""


def box_id_of(stem: str) -> str:
    return stem.split("__", 1)[0] if "__" in stem else stem


def shape_to_polygon(shape: dict, name: str) -> list[tuple[float, float]]:
    kind, points = shape.get("shape_type", "polygon"), shape.get("points") or []
    if kind == "rectangle" and len(points) == 2:
        (x1, y1), (x2, y2) = points
        return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    if kind != "polygon":
        raise DatasetError(f"{name}: shape type '{kind}' is not supported (use polygon).")
    if len(points) < 3:
        raise DatasetError(f"{name}: a polygon has fewer than 3 points.")
    return [(float(x), float(y)) for x, y in points]


def label_lines(annotation: dict, size: tuple[int, int], name: str) -> list[str]:
    """YOLO-seg lines `class x1 y1 x2 y2 ...` (normalised) for one labelme document."""
    width, height = size
    if (annotation.get("imageWidth"), annotation.get("imageHeight")) != (width, height):
        raise DatasetError(
            f"{name}: annotation is for {annotation.get('imageWidth')}x{annotation.get('imageHeight')} "
            f"but the EXIF-oriented image is {width}x{height}. Re-annotate or re-export it.")
    lines = []
    for shape in annotation.get("shapes", []):
        label = shape.get("label")
        if label not in CLASSES:
            raise DatasetError(f"{name}: unknown label '{label}' (allowed: {', '.join(CLASSES)}).")
        coords = []
        for x, y in shape_to_polygon(shape, name):
            coords += [f"{min(1.0, max(0.0, x / width)):.6f}", f"{min(1.0, max(0.0, y / height)):.6f}"]
        lines.append(f"{CLASSES.index(label)} " + " ".join(coords))
    return lines


def calibration_box_ids(path: Path) -> set[str]:
    with path.open(newline="", encoding="utf-8") as fh:
        return {row["box_id"].strip() for row in csv.DictReader(fh) if row.get("box_id", "").strip()}


def prepare(raw: Path, out: Path, *, imgsz: int, val_fraction: float, seed: int,
            calibration_labels: Path | None = None) -> dict:
    pairs = []
    for image in sorted(p for p in raw.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES):
        annotation = image.with_suffix(".json")
        if annotation.is_file():
            pairs.append((image, annotation))
        else:
            print(f"skip (no annotation yet): {image.name}")
    if not pairs:
        raise DatasetError(f"no annotated images found in {raw}")

    if calibration_labels is not None:
        clash = {box_id_of(i.stem) for i, _ in pairs} & calibration_box_ids(calibration_labels)
        if clash:
            raise DatasetError("these box_ids are in the calibration set and cannot be used for training: "
                               + ", ".join(sorted(clash)))

    train, val = stratified_split(pairs, stratum_of=lambda p: 0, order_key=lambda p: p[0].name,
                                  fraction=val_fraction, seed=seed, group_of=lambda p: box_id_of(p[0].stem))
    if not train or not val:
        raise DatasetError(f"need at least 2 distinct box_ids to split train/val (got train={len(train)}, "
                           f"val={len(val)} images). Add more boxes or lower --val-fraction.")

    if out.exists():
        shutil.rmtree(out)
    stats = {"instances": Counter(), "no_box": [], "no_bodies": []}
    for split, items in (("train", train), ("val", val)):
        (out / "images" / split).mkdir(parents=True)
        (out / "labels" / split).mkdir(parents=True)
        for image, annotation in items:
            with Image.open(image) as src:
                oriented = ImageOps.exif_transpose(src).convert("RGB")
            # the annotation was drawn on the oriented, un-resized image; normalising makes the resize safe
            lines = label_lines(json.loads(annotation.read_text(encoding="utf-8")), oriented.size, image.name)
            img = _resize_long_edge(oriented, imgsz)
            counts = Counter(int(line.split(" ", 1)[0]) for line in lines)
            stats["instances"].update(counts)
            if not counts[1]:
                stats["no_box"].append(image.name)
            if not counts[0]:
                stats["no_bodies"].append(image.name)
            img.save(out / "images" / split / f"{image.stem}.jpg", quality=95)
            (out / "labels" / split / f"{image.stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    (out / "dataset.yaml").write_text(
        "# generated by training/prepare_dataset.py\ntrain: images/train\nval: images/val\nnames:\n"
        + "".join(f"  {i}: {name}\n" for i, name in enumerate(CLASSES)), encoding="utf-8")
    digest = hashlib.sha256("".join(sorted(p[0].name for p in train + val)).encode()).hexdigest()[:16]
    manifest = {
        "imgsz": imgsz, "seed": seed, "val_fraction": val_fraction, "sample_set_sha": digest,
        "train_box_ids": sorted({box_id_of(p[0].stem) for p in train}),
        "val_box_ids": sorted({box_id_of(p[0].stem) for p in val}),
        "images": {"train": len(train), "val": len(val)},
        "instances": {CLASSES[k]: v for k, v in sorted(stats["instances"].items())},
        "images_without_packing_box": stats["no_box"], "images_without_bodies": stats["no_bodies"],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--imgsz", type=int, default=1280, help="must equal BOX_IMGSZ used by the API")
    ap.add_argument("--val-fraction", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--calibration-labels", type=Path, default=BACKEND_DIR / "calibration" / "box_labels.csv",
                    help="box_labels.csv; its box_ids are refused for training (skipped if the file is absent)")
    args = ap.parse_args(argv)
    cal = args.calibration_labels if args.calibration_labels.is_file() else None
    try:
        m = prepare(args.raw, args.out, imgsz=args.imgsz, val_fraction=args.val_fraction, seed=args.seed,
                    calibration_labels=cal)
    except DatasetError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"dataset: {args.out}\n  images  train={m['images']['train']} val={m['images']['val']}"
          f"\n  instances {m['instances']}\n  sample_set_sha {m['sample_set_sha']}")
    if m["images_without_packing_box"]:
        print(f"  WARNING no packing_box polygon in: {', '.join(m['images_without_packing_box'])}")
    if m["images_without_bodies"]:
        print(f"  note: no capacitor_body in (empty boxes are valid only if truly empty): "
              f"{', '.join(m['images_without_bodies'])}")
    if cal is None:
        print("  note: calibration/box_labels.csv not found, so the calibration-overlap check was skipped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
