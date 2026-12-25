"""Live conveyor pipeline on SYNTHETIC video: verdict accuracy over varied poses/defects, plus processing time.

Each scenario is one box crossing a 1280x720 belt at 15 fps (varied angle, speed, scale, wire layout, belt noise).
Boxes that should pass must get PASS; any box with a real defect must never get PASS (false PASS). Timings are
per processed frame on this machine, split into frames that only locate+track and frames that also measure.
Synthetic geometry only: no real camera, lighting, lens distortion or belt vibration.

Run from backend/:  python -m scripts.bench_live
"""
from __future__ import annotations

import collections
import time

import numpy as np

from app.core.schemas import Status
from app.inspections.box_count.config import BoxCountSettings, load_box_thresholds
from app.inspections.box_count.engine_v1 import BoxCountEngine
from app.inspections.box_count.live import LiveInspector, live_layout
from tests.fakes import BOX_PITCH, belt_video, box_scene_centred

FRAME = (720, 1280)
MM = BOX_PITCH / 28.4
DEFECTS = {
    "missing": dict(missing={(4, 2)}),
    "shift 9.5 mm": dict(over={(5, 2): (0, -int(9.5 * MM), 24)}),
    "small 22 mm": dict(over={(6, 3): (0, 0, 19)}),
    "large 32 mm": dict(over={(1, 3): (0, 0, 27)}),
}


def main() -> None:
    settings = BoxCountSettings()
    th = load_box_thresholds(settings.thresholds_path)
    rng = np.random.default_rng(7)
    scenarios = []
    for k in range(8):  # clean boxes, varied
        scenarios.append(("clean", "pass", dict(wire_seed=k), float(rng.uniform(-14, 14)), float(rng.uniform(250, 450)), float(rng.uniform(0.9, 1.1))))
    for name, kw in DEFECTS.items():
        for k in range(3):
            scenarios.append((name, "not pass", dict(wire_seed=10 + k, **kw), float(rng.uniform(-14, 14)), float(rng.uniform(250, 450)), float(rng.uniform(0.9, 1.1))))

    result = collections.defaultdict(collections.Counter)
    locate_ms, measure_ms, frames_to_verdict = [], [], []
    for name, expected, scene, angle, speed, scale in scenarios:
        li = LiveInspector(BoxCountEngine(settings, th, layout=live_layout(th)), th)
        box = dict(img=box_scene_centred(**scene), x0=-120, y=360, speed=speed, angle=angle, scale=scale)
        n = int(60 * 400 / speed)  # long enough to cross the full-visibility window
        verdicts = []
        for i, (frame, t) in enumerate(belt_video([box], n, frame_hw=FRAME)):
            t0 = time.perf_counter()
            rep = li.process(frame, t)
            (measure_ms if rep.inspected else locate_ms).append(1000 * (time.perf_counter() - t0))
            if rep.verdicts and not verdicts:
                frames_to_verdict.append(i)
            verdicts += rep.verdicts
        verdicts += li.flush()
        status = verdicts[0].verdict.status.value if len(verdicts) == 1 else f"{len(verdicts)} verdicts"
        result[(name, expected)][status] += 1
        if expected == "pass" and status != "PASS":
            print(f"  clean box not PASS (angle {angle:.1f}, speed {speed:.0f}, scale {scale:.2f}, {scene}): "
                  + (verdicts[0].verdict.reason if verdicts else "no verdict"))
    print(f"{'scenario':14} {'should':9} verdicts")
    for (name, expected), c in result.items():
        print(f"{name:14} {expected:9} {dict(c)}")
    clean = result[("clean", "pass")]
    n_def = sum(sum(c.values()) for (nm, ex), c in result.items() if ex == "not pass")
    false_pass = sum(c[Status.PASS.value] for (nm, ex), c in result.items() if ex == "not pass")
    print(f"\nclean boxes PASS {clean['PASS']}/{sum(clean.values())}; defective boxes false PASS {false_pass}/{n_def}")
    for label, ms in (("locate+track only", locate_ms), ("locate+track+measure", measure_ms)):
        a = np.array(ms)
        print(f"{label:22} n={a.size:4d}  median {np.median(a):6.1f} ms  p95 {np.percentile(a, 95):6.1f} ms  max {a.max():6.1f} ms")
    print(f"verdict issued at frame {int(np.median(frames_to_verdict))} median (15 fps)")


if __name__ == "__main__":
    main()
