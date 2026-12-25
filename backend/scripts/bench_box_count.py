"""Controlled detector comparison on SYNTHETIC boxes: original Hough-only measurement vs Hough + rim refinement.

Same images, same grid fit, same classification; only the per-cell circle measurement differs. Reports, per scale,
how often boxes that SHOULD pass do (false FAIL / REVIEW rates) and how often boxes with a real defect wrongly do
(false PASS), plus measurement error and time. Synthetic geometry only: it says nothing about real camera frames.

Run from backend/:  python -m scripts.bench_box_count [--scales 0.9 1.0 1.25]
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import time

import cv2
import numpy as np

from app.core.image_input import ValidatedImage
from app.inspections.box_count import engine as engine_module
from app.inspections.box_count.config import BoxCountSettings, load_box_thresholds
from app.inspections.box_count.engine_v1 import BoxCountEngine
from app.inspections.box_count.grid_segmenter import fit_grid
from tests.fakes import BOX_PITCH, box_scene, degrade

MM = BOX_PITCH / 28.4  # px per mm in the unscaled scene
TRUE_DIAMETER_MM = 27.66  # area-equivalent diameter of the rendered radius-24 disc
# (name, expected, scene kwargs, post-processing). A shift toward a touching neighbour overlaps it (REVIEW by design),
# so the 'should pass' shift is diagonal
CASES = (
    [("clean", "pass", dict(wire_seed=s), None) for s in (None, 1, 2)]
    + [("dim+shadow+noise", "pass", dict(wire_seed=3), degrade), ("shift 4 mm diag", "pass", dict(over={(5, 2): (int(2.83 * MM), int(2.83 * MM), 24)}), None)]
    + [("shift 7.5 mm", "not pass", dict(over={(5, 2): (int(7.5 * MM), 0, 24)}), None),
       ("shift 9.5 mm", "not pass", dict(over={(2, 1): (0, -int(9.5 * MM), 24)}), None),
       ("missing", "not pass", dict(missing={(4, 2)}), None),
       ("small 22 mm", "not pass", dict(over={(6, 3): (0, 0, 19)}), None),
       ("large 32 mm", "not pass", dict(over={(1, 3): (0, 0, 27)}), None)]
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scales", type=float, nargs="+", default=[0.9, 1.0, 1.25])
    scales = ap.parse_args().scales
    settings = BoxCountSettings()
    thresholds = load_box_thresholds(settings.thresholds_path)
    engines = {"hough": BoxCountEngine(settings, thresholds, refine=False), "hough+refine": BoxCountEngine(settings, thresholds)}

    memo: dict[str, object] = {}  # the grid fit is identical for both variants and slow: fit each image once
    real_fit = fit_grid

    def cached_fit(rgb, g=None, hint=None):
        key = hashlib.md5(rgb.tobytes()).hexdigest()
        if key not in memo:
            memo[key] = real_fit(rgb, g)
        return memo[key]

    engine_module.fit_grid = cached_fit

    stats = {v: collections.defaultdict(collections.Counter) for v in engines}
    err = {v: [] for v in engines}
    ms = {v: [] for v in engines}
    for scale in scales:
        for off in ((70, 70), (95, 45)):
            for name, expected, kw, post in CASES:
                img = box_scene(x0=off[0], y0=off[1], **kw)
                img = post(img) if post else img
                if scale != 1.0:
                    img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
                image = ValidatedImage(rgb=img, width=img.shape[1], height=img.shape[0], format="png")
                engine_module.fit_grid(img)  # warm the memo so timings below exclude the shared grid fit
                for v, eng in engines.items():
                    t = time.perf_counter()
                    out = eng.inspect(image)
                    ms[v].append(1000 * (time.perf_counter() - t))
                    stats[v][(expected, scale)][out.decision.status.value] += 1
                    if expected == "pass" and out.decision.status.value != "PASS":
                        print(f"  [{v}] {scale}x {name} offset {off}: {out.decision.status.value} - {out.decision.reason[:110]}")
                    if name == "clean":
                        err[v] += [c.diameter_mm - TRUE_DIAMETER_MM for c in out.cells if c.diameter_mm]
    for v in engines:
        e = np.array(err[v])
        print(f"\n== {v}: clean-box diameter error mean {e.mean():+.2f} mm, sd {e.std():.2f}, worst {np.abs(e).max():.2f}; "
              f"measure+classify {np.mean(ms[v]):.0f} ms/box (grid fit excluded)")
        for scale in scales:
            p, n = stats[v][("pass", scale)], stats[v][("not pass", scale)]
            tp, tn = sum(p.values()), sum(n.values())
            print(f"  {scale:4.2f}x  should-pass: PASS {p['PASS']}/{tp}  FAIL {p['FAIL']}  REVIEW {p['UNCERTAIN']}"
                  f"   | defects: false PASS {n['PASS']}/{tn}  (FAIL {n['FAIL']}, UNCERTAIN {n['UNCERTAIN']})")


if __name__ == "__main__":
    main()
