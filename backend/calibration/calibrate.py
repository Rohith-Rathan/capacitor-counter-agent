"""Threshold calibration for the capacitor inspection (plan.md, Calibration plan).

Run from `backend/`:   .venv\\Scripts\\python -m calibration.calibrate [--write]

Runs the REAL OCR pipeline over labelled images, then sweeps confidence thresholds on a tuning
split choosing ZERO false PASS first and maximum PASS recall second, and verifies on a held-out
split. `calibrated: true` is written only with --write AND when every gate passes; otherwise the
report is written and the thresholds file is left untouched. Thresholds are never edited by hand.

labels.csv columns: file,truth,tags      truth = MFD value (e.g. 2.25, 3) or `none` (no valid rating)
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.core.config import Calibration, Thresholds
from app.core.schemas import Status
from app.inspections.capacitor.decision import decide
from app.inspections.capacitor.models import Evidence
from calibration.common import (  # noqa: F401  (Gates / rule_of_three_upper_bound stay importable from here)
    Gates,
    rule_of_three_upper_bound,
    runtime_versions as _runtime_versions,
    sha_of_files,
    stratified_split,
)

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
DEFAULT_LABELS = HERE / "labels.csv"
DEFAULT_SAMPLES = HERE / "samples"
DEFAULT_REPORTS = HERE / "reports"
DEFAULT_THRESHOLDS = BACKEND / "config" / "capacitor.thresholds.json"
EXPECTED = Decimal("2.25")


@dataclass(frozen=True)
class Label:
    file: str
    truth: Decimal | None  # None = no valid rating present
    tags: tuple[str, ...] = ()

    def is_positive(self, expected: Decimal) -> bool:
        return self.truth is not None and self.truth == expected


@dataclass(frozen=True)
class Sample:
    label: Label
    evidence: Evidence


# ---------- pure core (unit-tested on synthetic score tables) ----------

def load_labels(path: Path) -> list[Label]:
    labels: list[Label] = []
    with Path(path).open(newline="", encoding="utf-8") as fh:
        for n, row in enumerate(csv.DictReader(fh), start=2):
            try:
                truth_raw = (row["truth"] or "").strip().lower()
                truth = None if truth_raw in ("", "none") else Decimal(truth_raw)
                file = row["file"].strip()
            except (KeyError, InvalidOperation, AttributeError) as exc:
                raise ValueError(f"{path}:{n}: bad label row {row!r}") from exc
            if not file:
                raise ValueError(f"{path}:{n}: empty file name")
            tags = tuple(t for t in (row.get("tags") or "").replace(";", "|").split("|") if t.strip())
            labels.append(Label(file, truth, tuple(t.strip() for t in tags)))
    return labels


def split(samples: list[Sample], expected: Decimal, fraction: float, seed: int):
    """Seeded stratified split by (positive?, primary tag); reproducible regardless of input order."""
    return stratified_split(
        samples,
        stratum_of=lambda s: (s.label.is_positive(expected), s.label.tags[0] if s.label.tags else ""),
        order_key=lambda s: s.label.file,
        fraction=fraction,
        seed=seed,
    )


def evaluate(samples: list[Sample], expected: Decimal, thresholds: Thresholds) -> dict:
    false_pass = pass_pos = positives = negatives = 0
    for s in samples:
        positive = s.label.is_positive(expected)
        positives += positive
        negatives += not positive
        status = decide(s.evidence, expected, thresholds).status
        if status == Status.PASS:
            if positive:
                pass_pos += 1
            else:
                false_pass += 1
    return {
        "positives": positives, "negatives": negatives, "false_pass": false_pass,
        "pass_on_positives": pass_pos,
        "pass_recall": (pass_pos / positives) if positives else None,
    }


def sweep(tuning: list[Sample], expected: Decimal, base: Thresholds) -> Thresholds | None:
    """Zero false PASS on tuning first, then max PASS recall; ties go to the most conservative pair."""
    best: tuple | None = None
    for ocr_pct in range(50, 100):
        for near_pct in range(ocr_pct, 101):
            cand = replace(base, ocr_min_confidence=ocr_pct / 100, near_miss_min_confidence=near_pct / 100,
                           calibrated=False, calibration=None)
            m = evaluate(tuning, expected, cand)
            if m["false_pass"] != 0:
                continue
            key = (m["pass_on_positives"], ocr_pct, near_pct)
            if best is None or key > best[0]:
                best = (key, cand)
    return best[1] if best else None


def calibrate(samples: list[Sample], expected: Decimal, base: Thresholds, gates: Gates) -> dict:
    """Returns a report dict; `report['thresholds']` is a Thresholds only if every gate passed."""
    tuning, held = split(samples, expected, gates.holdout_fraction, gates.seed)
    pos = sum(s.label.is_positive(expected) for s in samples)
    neg = len(samples) - pos
    report: dict = {
        "samples": len(samples), "positives": pos, "negatives": neg,
        "n_tuning": len(tuning), "n_heldout": len(held),
        "gates": {"min_negatives": gates.min_negatives, "min_positives": gates.min_positives,
                  "holdout_fraction": gates.holdout_fraction, "seed": gates.seed},
        "selected": None, "tuning": None, "heldout": None, "false_pass_upper_95": None,
        "calibrated": False, "reasons": [], "thresholds": None,
    }
    reasons: list[str] = report["reasons"]
    if neg < gates.min_negatives:
        reasons.append(f"insufficient negative samples: {neg} < {gates.min_negatives}")
    if pos < gates.min_positives:
        reasons.append(f"insufficient positive ({expected} MFD) samples: {pos} < {gates.min_positives}")

    chosen = sweep(tuning, expected, base)
    if chosen is None:
        reasons.append("no threshold pair achieves zero false PASS on the tuning split")
    else:
        report["selected"] = {"ocr_min_confidence": chosen.ocr_min_confidence,
                              "near_miss_min_confidence": chosen.near_miss_min_confidence}
        report["tuning"] = evaluate(tuning, expected, chosen)
        held_m = evaluate(held, expected, chosen)
        report["heldout"] = held_m
        if held_m["negatives"] < 1:
            reasons.append("held-out split contains no negatives, so false PASS cannot be verified")
        if held_m["false_pass"] != 0:
            reasons.append(f"held-out false PASS = {held_m['false_pass']} (must be 0)")
        if held_m["false_pass"] == 0:
            report["false_pass_upper_95"] = rule_of_three_upper_bound(held_m["negatives"])

    if not reasons and chosen is not None:
        report["calibrated"] = True
        report["thresholds"] = chosen
    return report


# ---------- real-model run (not unit-tested; exercised by running the script) ----------

def collect_samples(labels: list[Label], samples_dir: Path) -> list[Sample]:
    from app.core.config import CapacitorSettings
    from app.core.image_input import validate_image
    from app.inspections.capacitor.engine import CapacitorEngine
    from app.inspections.capacitor.locator import FullFrameLocator
    from app.inspections.capacitor.ocr import PaddleOcrEngine

    settings = CapacitorSettings()
    loose = Thresholds(locator_min_confidence=0.5, ocr_min_confidence=0.5, near_miss_min_confidence=0.5)
    engine = CapacitorEngine(FullFrameLocator(), PaddleOcrEngine(settings), settings, loose)
    from app.core.image_input import ImageLimits
    limits = ImageLimits(settings.max_upload_bytes, settings.max_pixels, settings.min_short_side_px,
                         settings.allowed_formats)
    out: list[Sample] = []
    for lab in labels:
        path = samples_dir / lab.file
        if not path.is_file():
            raise FileNotFoundError(f"labelled image missing: {path}")
        image = validate_image(path.read_bytes(), limits, max_long_edge=settings.max_long_edge,
                               max_full_edge=settings.max_full_edge)
        out.append(Sample(lab, engine.inspect(image).evidence))
        print(f"  ran {lab.file}", flush=True)
    return out


def sample_set_sha(labels: list[Label], samples_dir: Path) -> str:
    return sha_of_files((lab.file, str(lab.truth), samples_dir / lab.file) for lab in labels)


def runtime_versions() -> dict:
    return _runtime_versions(("paddleocr", "paddlepaddle", "numpy", "opencv-python-headless"))


def write_thresholds(path: Path, chosen: Thresholds, calibration: Calibration) -> None:
    path.write_text(json.dumps({
        "locator_min_confidence": chosen.locator_min_confidence,
        "ocr_min_confidence": chosen.ocr_min_confidence,
        "near_miss_min_confidence": chosen.near_miss_min_confidence,
        "calibrated": True,
        "calibration": calibration.__dict__,
        "note": "Written by backend/calibration/calibrate.py after a passing held-out run. Do not edit by hand.",
    }, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    ap.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES)
    ap.add_argument("--thresholds", type=Path, default=DEFAULT_THRESHOLDS)
    ap.add_argument("--reports", type=Path, default=DEFAULT_REPORTS)
    ap.add_argument("--min-negatives", type=int, default=Gates.min_negatives)
    ap.add_argument("--min-positives", type=int, default=Gates.min_positives)
    ap.add_argument("--holdout", type=float, default=Gates.holdout_fraction)
    ap.add_argument("--seed", type=int, default=Gates.seed)
    ap.add_argument("--write", action="store_true", help="write calibrated thresholds if every gate passes")
    args = ap.parse_args(argv)

    from app.core.config import load_thresholds
    base = load_thresholds(args.thresholds)
    labels = load_labels(args.labels)
    print(f"{len(labels)} labelled images; running the real OCR pipeline...")
    samples = collect_samples(labels, args.samples)
    gates = Gates(args.min_negatives, args.min_positives, args.holdout, args.seed)
    report = calibrate(samples, EXPECTED, base, gates)

    sha = sample_set_sha(labels, args.samples)
    report["sample_set_sha"] = sha
    report["versions"] = runtime_versions()
    report["date"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    chosen = report.pop("thresholds")
    args.reports.mkdir(parents=True, exist_ok=True)
    out = args.reports / f"calibration-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.json"
    out.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")

    print(f"\nreport: {out}")
    print(f"samples={report['samples']} positives={report['positives']} negatives={report['negatives']} "
          f"tuning={report['n_tuning']} heldout={report['n_heldout']}")
    if report["selected"]:
        print("best tuning thresholds:", report["selected"], "| heldout:", report["heldout"])
    if report["calibrated"]:
        if args.write:
            cal = Calibration(date=report["date"], n_tuning=report["n_tuning"], n_heldout=report["n_heldout"],
                              false_pass_heldout=report["heldout"]["false_pass"], sample_set_sha=sha,
                              versions=report["versions"], locator_mode="ocr_only")
            write_thresholds(args.thresholds, chosen, cal)
            print(f"CALIBRATED: wrote {args.thresholds}")
        else:
            print("All gates passed. Re-run with --write to store the calibrated thresholds.")
        return 0
    print("NOT CALIBRATED (thresholds file left unchanged):")
    for r in report["reasons"]:
        print(" -", r)
    return 2


if __name__ == "__main__":
    sys.exit(main())
