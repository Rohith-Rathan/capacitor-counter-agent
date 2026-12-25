"""OpenCV-only cell measurement for the box's fixed rows x cols layout. No model weights, no YOLO.

  1. marks "capacitor-top" pixels (neutral colour; cardboard is warm, wires are yellow/black),
  2. fits the layout (offset + pitch) so slot centres are as white and the seams between slots as dark as possible,
     which also follows a belt shift or a different zoom, and ignores a missing capacitor (`fit_grid`),
  3. measures every cell (`measure_cells`): sub-pixel rim from rays cast out of the cell centre (`refine_circle`);
     where that fails, a circle Hough whose best circle has its centre in the cell and whose area is mostly capacitor
     top. Wire pixels are ignored when judging fill. Hough alone sizes circles in whole-pixel bins and sometimes
     bridges two touching capacitors, which failed clean boxes at some scales (see scripts/bench_box_count.py).
Classification (missing / misaligned / size anomaly) is in cells.py; this module only measures pixels.
When the picture is not this layout (centres not clearly whiter than seams, grid does not fit the frame)
`fit_grid` returns None and the engine reports the box as not found.

shortcut: colour limits and the pitch range are tuned on hand-held photos, not on the production camera;
recalibrate on real frames. Assumes rows run along the image's long axis (camera orientation is fixed).
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

HOUGH_VOTES = 10            # accumulator threshold; low on purpose, the fill check rejects invented circles
WINDOW_FRAC = 0.85          # Hough search window half-size, fraction of pitch (a shifted capacitor must fit inside)
RADIUS_FRAC = (0.25, 0.75)  # circle radius searched, fraction of pitch (+-10% sizing is judged later, in mm)

RAYS, RAY_STEP_PX = 72, 0.5  # refinement: rays per circle, sample spacing
BAND_FRAC = (0.30, 0.15, 0.06)  # per re-centring pass: rim points must lie this close to the expected radius, as a share of it
RIM_FIT_TOL = 0.04  # median distance of rim points from the fitted circle, as a share of its radius (clean: 0.003-0.006)
MAX_RIM_GAP = np.deg2rad(110)  # largest angle of the rim without a point (touching neighbours hide a few degrees each)
PRESENT_MIN = 0.25  # an empty cell's centre scores ~0 here; an occupied one, even off-centre and under a wire, well above
NOMINAL_RADIUS_FRAC = 0.49  # 28 mm capacitor in a 28.4 mm cell, radius / pitch; only sets how far the first rays reach

Circle = tuple[float, float, float]  # centre x, centre y, radius, in working-image pixels


@dataclass(frozen=True)
class GridLayout:
    rows: int = 10
    cols: int = 5
    pitch_frac: tuple[float, float] = (0.06, 0.16)  # slot pitch as a fraction of the image short edge
    pitch_ratio: tuple[float, float] = (0.85, 1.18)  # allowed row pitch / column pitch (perspective, tilt)
    disc_frac: float = 0.35   # evidence disc radius, fraction of pitch
    seam_frac: float = 0.12   # radius of the probe at the point between four slots, fraction of pitch
    lab_b_max: int = 131      # LAB b above this is warm (cardboard / yellow wire), not a white top
    lab_l_min: int = 100      # darker than this is shadow, floor or black wire
    min_contrast: float = 0.25  # slot centres must beat the seams by this much, else it is not this layout


@dataclass(frozen=True)
class Grid:
    """Fitted layout: centre of the top-left cell and the cell pitch, in working-image pixels (whole pixels from
    `fit_grid`, sub-pixel after `refit_grid`)."""

    x0: float
    y0: float
    px: float
    py: float


def _line(idx: np.ndarray, pos: np.ndarray) -> tuple[float, float] | None:
    """Robust (offset, slope) of position against cell index; points far from the line (shifted capacitors) are dropped."""
    if np.unique(idx).size < 2:
        return None
    keep = np.ones(idx.size, bool)
    for _ in range(3):
        slope, offset = np.polyfit(idx[keep], pos[keep], 1)
        res = np.abs(pos - (offset + slope * idx))
        mad = np.median(res[keep])
        new = res <= max(1.5, 3 * 1.4826 * mad)
        if new.sum() < 10 or (new == keep).all():
            break
        keep = new
    return float(offset), float(slope)


def refit_grid(grid: Grid, circles: list["Circle | None"], g: GridLayout) -> Grid:
    """Sub-pixel layout from the measured circle centres: `fit_grid` finds the layout in whole pixels, which is as coarse
    as the +-1 px that the review bands are about (and drifts over 10 rows when the true pitch is not an integer).
    A robust line through centre against column / row index gives the exact origin and pitch; misplaced capacitors
    are outliers of that line, so they do not move the grid. Too few circles: the original grid."""
    found = [(n, c) for n, c in enumerate(circles) if c is not None]
    if len(found) < 10:
        return grid
    rows, cols = np.array([divmod(n, g.cols) for n, _ in found]).T
    xs, ys = np.array([(c[0], c[1]) for _, c in found]).T
    fx, fy = _line(cols, xs), _line(rows, ys)
    if fx is None or fy is None or abs(fx[1] - grid.px) > 0.1 * grid.px or abs(fy[1] - grid.py) > 0.1 * grid.py:
        return grid
    return Grid(fx[0], fy[0], fx[1], fy[1])


def _top_masks(rgb: np.ndarray, g: GridLayout) -> tuple[np.ndarray, np.ndarray]:
    """(capacitor_top, usable): usable excludes yellow wire pixels, which say nothing either way."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    top = (lab[..., 2] < g.lab_b_max) & (lab[..., 0] > g.lab_l_min)
    yellow = (hsv[..., 0] >= 18) & (hsv[..., 0] <= 38) & (hsv[..., 1] > 120) & (hsv[..., 2] > 120)
    return top.astype(np.float32), (~yellow).astype(np.float32)


def _disc(radius: int) -> np.ndarray:
    k = np.zeros((2 * radius + 1, 2 * radius + 1), np.float32)
    cv2.circle(k, (radius, radius), radius, 1.0, -1)
    return k / k.sum()


def _coverage(top: np.ndarray, usable: np.ndarray, radius: int) -> np.ndarray:
    kernel = _disc(radius)
    seen = cv2.filter2D(top, -1, kernel, borderType=cv2.BORDER_CONSTANT)
    room = cv2.filter2D(usable, -1, kernel, borderType=cv2.BORDER_CONSTANT)
    return np.clip(seen / np.maximum(room, 0.25), 0.0, 1.0)  # floor: a disc mostly under wire proves nothing


def _contrast(cov, seam, g: GridLayout, xs, ys, px, py):
    """Mean slot-centre coverage minus mean seam coverage, for every (y, x) start in ys x xs (evenly spaced ranges)."""
    sx = int(xs[1] - xs[0]) if xs.size > 1 else 1
    sy = int(ys[1] - ys[0]) if ys.size > 1 else 1

    def window(m, dy, dx):  # the map shifted by (dy, dx), sampled at every start: a strided view, no index arrays
        return m[ys[0] + dy: ys[-1] + dy + 1: sy, xs[0] + dx: xs[-1] + dx + 1: sx]

    centre = sum(window(cov, r * py, c * px) for r in range(g.rows) for c in range(g.cols))
    seams = sum(window(seam, int(round((r + 0.5) * py)), int(round((c + 0.5) * px)))
                for r in range(g.rows - 1) for c in range(g.cols - 1))
    return centre / (g.rows * g.cols) - seams / ((g.rows - 1) * (g.cols - 1))


def _fit(cov, seam, g: GridLayout, pitches: np.ndarray, step: int, x_rng=None, y_rng=None):
    """Best (contrast, x0, y0, px, py) over layouts that fit wholly inside the frame."""
    h, w = cov.shape
    best = (-9.0, 0, 0, 0, 0)
    for px in pitches.astype(int):
        for py in pitches.astype(int):
            if not g.pitch_ratio[0] <= py / px <= g.pitch_ratio[1]:
                continue
            m = int(0.4 * min(px, py))
            xmax, ymax = w - m - (g.cols - 1) * px, h - m - (g.rows - 1) * py  # the whole grid must fit in frame
            xs = np.arange(m, xmax + 1, step) if x_rng is None else x_rng[(x_rng >= m) & (x_rng <= xmax)]
            ys = np.arange(m, ymax + 1, step) if y_rng is None else y_rng[(y_rng >= m) & (y_rng <= ymax)]
            if xs.size == 0 or ys.size == 0:
                continue
            score = _contrast(cov, seam, g, xs, ys, px, py)
            iy, ix = np.unravel_index(int(score.argmax()), score.shape)
            if score[iy, ix] > best[0]:
                best = (float(score[iy, ix]), int(xs[ix]), int(ys[iy]), int(px), int(py))
    return best


def fit_grid(rgb: np.ndarray, g: GridLayout | None = None, hint: Grid | None = None) -> Grid | None:
    """The box's cell layout in this image, or None when the picture is not this layout.
    hint: where the layout should be to within a few pixels (a rectified crop, whose scale and position are known);
    the search is then a small window around it instead of the whole frame. Without one, the whole frame is searched."""
    g = g or GridLayout()
    h, w = rgb.shape[:2]
    short = min(h, w)
    top, usable = _top_masks(rgb, g)
    lo, hi = (max(8, int(short * f)) for f in g.pitch_frac)
    mid = (lo + hi) // 2
    r_mid, s_mid = max(2, int(g.disc_frac * mid)), max(1, int(g.seam_frac * mid))

    # coarse fit on a 1/4-size map, then refine at full size
    q = 4
    shrink = lambda m: cv2.resize(m, (w // q, h // q), interpolation=cv2.INTER_AREA)
    cov_mid, seam_mid = _coverage(top, usable, r_mid), _coverage(top, usable, s_mid)
    if hint is None:
        _, x0, y0, px, py = _fit(shrink(cov_mid), shrink(seam_mid), g, np.arange(max(2, lo // q), hi // q + 1), step=1)
        x0, y0, px, py = x0 * q, y0 * q, px * q, py * q
        span, reach = 2 * q, 2 * q  # the coarse fit is good to about +-q/2 in pitch and a few pixels in offset
    else:  # the layout is known to a few pixels: skip the coarse search, look in a small window around the hint
        x0, y0, px, py = (int(round(v)) for v in (hint.x0, hint.y0, hint.px, hint.py))
        span, reach = 2, q
    if px == 0:  # no placement of the whole layout fits in the frame
        return None
    pitches = np.arange(max(lo, px - span), min(hi, px + span) + 1)
    xr, yr = np.arange(max(0, x0 - reach), x0 + reach + 1), np.arange(max(0, y0 - reach), y0 + reach + 1)
    contrast, x0, y0, px, py = _fit(cov_mid, seam_mid, g, pitches, step=1, x_rng=xr, y_rng=yr)
    if px == 0 or contrast < g.min_contrast:  # centres not clearly whiter than seams: not this layout
        return None
    return Grid(x0, y0, px, py)


def _fill(top: np.ndarray, usable: np.ndarray, x: float, y: float, r: float) -> float:
    """Fraction of the circle's non-wire pixels that look like capacitor top."""
    x0, y0 = max(0, int(x - r)), max(0, int(y - r))
    x1, y1 = min(top.shape[1], int(x + r) + 2), min(top.shape[0], int(y + r) + 2)
    yy, xx = np.ogrid[y0:y1, x0:x1]
    inside = ((xx - x) ** 2 + (yy - y) ** 2 <= r * r) & (usable[y0:y1, x0:x1] > 0)
    return float(top[y0:y1, x0:x1][inside].mean()) if inside.any() else 0.0


def refine_circle(soft: np.ndarray, usable: np.ndarray, start: Circle, r_lo: float, r_hi: float) -> Circle | None:
    """Sub-pixel circle from where the capacitor top actually ends, seen from a start circle inside it.

    Rays leave the centre; each one's rim is the first high -> low crossing of the blurred top mask (interpolated),
    yellow-wire pixels never count as "outside". A least-squares circle through the rim points, dropping outliers
    (a wire, or a ray that slipped through the seam into a touching neighbour), gives centre and radius; repeated from
    the new centre. None if the rim points leave a gap wider than MAX_RIM_GAP or do not lie on a circle (RIM_FIT_TOL):
    the caller then falls back to the Hough circle. Unlike a Hough vote this has no integer radius bins and cannot bridge two touching capacitors.
    """
    cx, cy, r = start
    ang = np.linspace(0, 2 * np.pi, RAYS, endpoint=False)
    for band in BAND_FRAC:
        s = np.arange(0.2 * r, 2.0 * r, RAY_STEP_PX, dtype=np.float32)  # far enough to reach the rim of a shifted capacitor
        mx = (cx + np.cos(ang)[:, None] * s).astype(np.float32)
        my = (cy + np.sin(ang)[:, None] * s).astype(np.float32)
        v = cv2.remap(soft, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        u = cv2.remap(usable, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=1)
        low = (v < 0.5) & (u > 0.5)
        # rim = first index with two low samples in a row, after the ray has been on capacitor top at least once
        rim = low[:, :-1] & low[:, 1:] & (np.cumsum(~low, axis=1)[:, :-1] > 0)
        ok = rim.any(axis=1) & (rim.argmax(axis=1) > 0)
        if ok.sum() < RAYS // 3:
            return None
        i = rim.argmax(axis=1)[ok]
        a = np.flatnonzero(ok)
        v0, v1 = v[a, i - 1], v[a, i]
        sr = s[i - 1] + np.clip((v0 - 0.5) / np.maximum(v0 - v1, 1e-6), 0, 1) * RAY_STEP_PX
        near = np.abs(sr - r) <= band * r  # far rims of overlapping neighbours are not this capacitor's rim
        if near.sum() < RAYS // 3:
            return None
        a, sr = a[near], sr[near]
        p = np.c_[cx + np.cos(ang[a]) * sr, cy + np.sin(ang[a]) * sr]
        for _ in range(3):  # Kasa fit, then drop points far from it
            sol = np.linalg.lstsq(np.c_[2 * p, np.ones(len(p))], (p ** 2).sum(1), rcond=None)[0]
            fr = float(np.sqrt(max(sol[2] + sol[0] ** 2 + sol[1] ** 2, 1e-6)))
            res = np.abs(np.hypot(p[:, 0] - sol[0], p[:, 1] - sol[1]) - fr)
            keep = res <= max(1.0, 2.5 * np.median(res))
            if keep.all() or keep.sum() < len(p) // 3:
                break
            p = p[keep]
        moved = np.hypot(sol[0] - cx, sol[1] - cy) + abs(fr - r)
        cx, cy, r = float(sol[0]), float(sol[1]), fr
        seen = np.sort(np.arctan2(p[:, 1] - cy, p[:, 0] - cx))
        final = band == BAND_FRAC[-1] or moved < 0.05 and band < BAND_FRAC[0]
        if not r_lo <= r <= r_hi or final and (np.diff(np.r_[seen, seen[0] + 2 * np.pi]).max() > MAX_RIM_GAP
                                               or np.median(res) > RIM_FIT_TOL * r):
            return None  # not a clean ring: a fragment of rim, or a merged outline (overlap with a neighbour)
        if final:
            break  # converged: another pass would not change the circle
    return cx, cy, r


def measure_cells(rgb: np.ndarray, grid: Grid, g: GridLayout, min_fill: float, refine: bool = True) -> list[Circle | None]:
    """One circle (or None) per cell, row-major. A circle counts only if its centre is inside its own cell (so a
    neighbour's edge is never taken for this cell) and at least `min_fill` of it is capacitor top.

    refine=True: rays are cast from the cell's nominal centre (`refine_circle`); if that cannot be fitted, from the
    Hough circle; if that fails too, the Hough circle stands. refine=False is the original Hough-only detector, kept
    as the comparison baseline (scripts/bench_box_count.py)."""
    top, usable = _top_masks(rgb, g)
    h, w = top.shape
    pitch = min(grid.px, grid.py)
    edges = cv2.GaussianBlur((top * 255).astype(np.uint8), (0, 0), max(1.0, 0.03 * pitch))
    soft = cv2.GaussianBlur(top, (0, 0), max(0.7, 0.02 * pitch)) if refine else None
    hx, hy = int(WINDOW_FRAC * grid.px), int(WINDOW_FRAC * grid.py)
    r_lo, r_hi = int(RADIUS_FRAC[0] * pitch), int(RADIUS_FRAC[1] * pitch)

    def accept(c: Circle | None, cx: int, cy: int) -> Circle | None:
        ok = c is not None and abs(c[0] - cx) <= 0.5 * grid.px and abs(c[1] - cy) <= 0.5 * grid.py
        return c if ok and _fill(top, usable, *c) >= min_fill else None

    out: list[Circle | None] = []
    for r in range(g.rows):
        for c in range(g.cols):
            cx, cy = int(round(grid.x0)) + int(round(c * grid.px)), int(round(grid.y0)) + int(round(r * grid.py))
            if refine and _fill(top, usable, cx, cy, 0.35 * NOMINAL_RADIUS_FRAC * pitch) >= PRESENT_MIN:
                fine = accept(refine_circle(soft, usable, (float(cx), float(cy), NOMINAL_RADIUS_FRAC * pitch), r_lo, r_hi), cx, cy)
                if fine is not None:
                    out.append(fine)
                    continue
            xa, ya = max(0, cx - hx), max(0, cy - hy)
            roi = np.ascontiguousarray(edges[ya:min(h, cy + hy + 1), xa:min(w, cx + hx + 1)])
            found = cv2.HoughCircles(roi, cv2.HOUGH_GRADIENT, dp=1, minDist=pitch * 0.5, param1=100,
                                     param2=HOUGH_VOTES, minRadius=r_lo, maxRadius=r_hi)
            best: Circle | None = None
            for x, y, rad in (found[0] if found is not None else []):  # strongest vote first
                cand = accept((float(x + xa), float(y + ya), float(rad)), cx, cy)
                if cand is not None:
                    best = cand
                    break
            if best is not None and refine:
                best = accept(refine_circle(soft, usable, best, r_lo, r_hi), cx, cy) or best
            out.append(best)
    return out
