"""End-to-end smoke test against a RUNNING backend using the real OCR model.

Usage (backend running on :8000):  .venv\\Scripts\\python scripts\\smoke_capacitor.py [--runs N]
Exit code 0 only if every run returns HTTP 200, the contract keys, PASS / PROCEED and "2.25 MFD".
This is the model-driven replacement for eyeballing the UI. One sample proves wiring, not accuracy.
"""
from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_IMAGE = ROOT / "backend" / "calibration" / "samples" / "amcap_2p25_mfd.png"
OPENAPI = ROOT / "specs" / "001-capacitor-spec-detection" / "contracts" / "capacitor-inspection.openapi.yaml"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--image", type=Path, default=DEFAULT_IMAGE)
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    schema = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))["components"]["schemas"]["InspectionResult"]
    failures: list[str] = []
    times: list[int] = []
    wall: list[float] = []

    with httpx.Client(base_url=args.url, timeout=args.timeout) as client:
        cfg = client.get("/api/inspection/capacitor/config")
        print("config:", cfg.status_code, cfg.json())
        for run in range(1, args.runs + 1):
            with args.image.open("rb") as fh:
                resp = client.post("/api/inspection/capacitor", files={"image": (args.image.name, fh, "image/png")})
            wall.append(resp.elapsed.total_seconds())
            if resp.status_code != 200:
                failures.append(f"run {run}: HTTP {resp.status_code} {resp.text[:200]}")
                continue
            body = resp.json()
            missing = [k for k in schema["required"] if k not in body]
            extra = sorted(set(body) - set(schema["properties"]))
            checks = {
                "contract keys present": not missing,
                "no undeclared keys": not extra,
                "status == PASS": body.get("status") == "PASS",
                "motor_command == PROCEED": body.get("motor_command") == "PROCEED",
                'detected_value == "2.25 MFD"': body.get("detected_value") == "2.25 MFD",
                "control_mode == SIMULATED": body.get("control_mode") == "SIMULATED",
                "capacitor_verified == False (ocr_only)": body.get("capacitor_verified") is False,
            }
            times.append(int(body.get("processing_ms", 0)))
            print(f"run {run}: status={body.get('status')} cmd={body.get('motor_command')} "
                  f"detected={body.get('detected_value')} conf={body.get('confidence')} "
                  f"processing_ms={body.get('processing_ms')} wall_s={wall[-1]:.1f}")
            for name, ok in checks.items():
                if not ok:
                    failures.append(f"run {run}: FAILED check '{name}' (missing={missing}, extra={extra}, body={body})")

    if times:
        print(f"processing_ms min/median/max = {min(times)}/{int(statistics.median(times))}/{max(times)}")
    if failures:
        print("SMOKE FAILED")
        for f in failures:
            print(" -", f)
        return 1
    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
