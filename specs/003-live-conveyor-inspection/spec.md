# Spec 003: Live conveyor inspection (extends Spec 002's per-cell check to moving boxes)

Status: library implemented and tested on SYNTHETIC video only. No real-camera validation, no API/UI endpoint yet.
Physical tolerances stay those of Spec 002 (`cell` group, millimetres); nothing here changes them.

## Verified findings (synthetic, reproducible: `python -m scripts.bench_box_count`, `python -m scripts.bench_live`, run from `backend/`)
- The original per-cell Hough circle (kept as baseline: `measure_cells(..., refine=False)`) failed clean boxes at some scales:
  0.9x 0/10 passed, 1.0x 6/10, 1.25x 1/10 (varied wire layouts, 2 offsets). 0 false PASS in all variants.
- Root cause is the per-cell circle, not the grid fit, thresholds or resampling. The fitted pitch/origin were right
  (to a pixel). Hough sizes circles in whole-pixel bins and its strongest vote in a cell sometimes is a circle bridging
  two touching capacitors (r 29 px where 21.6 is true; 37-41 mm "diameters"); the fill test cannot reject it because the
  neighbour is also white. Pitch 28.4 mm for a 28.0 mm capacitor means neighbours always touch (0.4 mm gap).
  The -0.4..-1 mm bias came from the same integer radius bins.
- Second, smaller error: `fit_grid` returns whole-pixel origin/pitch (+-1 px = 0.6 mm, the size of the REVIEW band;
  drift over 10 rows when the true pitch is not an integer).
- Not the cause: morphology, rim-support ranking (both previously reverted; not reintroduced), thresholds (unchanged).

## Changes justified by that evidence
1. `refine_circle`: sub-pixel rim from rays cast out of the cell's nominal centre; robust circle fit; strict final gates
   (rim seen all round, rim points on a circle). When it cannot be fitted the Hough circle stands (baseline behaviour).
2. `refit_grid`: sub-pixel origin and pitch from the measured centres (robust line fit; displaced capacitors are outliers).
3. `fit_grid(hint=...)` window search and strided `_contrast`: same results, 3x cheaper (needed for live).
Measured on 30 should-pass and 30 defect boxes per variant (3 scales x 2 offsets x 5/5 cases): baseline passed 7/30 clean,
refined 30/30; false PASS 0/30 both; diameter error sd 1.18 -> 0.19 mm, worst 12.75 -> 0.57 mm.

## Live pipeline (`locate.py`, `tracking.py`, `temporal.py`, `live.py`)
frame -> `locate_boxes` (reduced-resolution blob of capacitor tops, min-area rectangle: position, size, rotation)
-> `BoxTracker` (constant-velocity nearest-prediction; new track per unseen box; evidence is per track)
-> when a track is confirmed, wholly in view and big enough in camera pixels (`min_pitch_px` applies to the source
pitch, rectifying cannot invent resolution): `rectify` to a fixed-scale top view (cell pitch `canonical_pitch_px`)
-> existing `BoxCountEngine` (layout fit with hint, measure, classify, flags) -> `aggregate` over frames -> verdict.
- Scale: mm come from the fitted lattice pitch (`cell_mm / px`) measured at the capacitor-top plane, per axis, as in Spec 002.
  The rectangle only normalises size so the measurement runs at the scale it was tuned for; it is not the ruler.
- Temporal rule (`temporal.py`): per cell, hard failure in >= `fail_min_frames` and >= `fail_frac` of frames -> FAIL;
  any hard failure seen but unconfirmed -> REVIEW (blocks PASS); OK in >= `ok_frac` and never failed -> OK.
  Box PASS needs >= `min_frames` evidence frames and every cell OK. Frames with no grid / bad quality / too small are not evidence.
- Verdict is issued at `max_frames` evidence frames (latency bound) or when the track ends; tracks never share evidence.
- Config: optional `live` (processing) and `temporal` groups in `box_count.thresholds.json`, validated like `cell`
  (unknown keys, ranges, cross-field rules). Existing groups/defaults unchanged. Recommended separation (not done: would
  silently change existing files): `cell` still mixes physical size, tolerances, detection and overlap settings.

## Performance (this dev machine, single thread, 1280x720 synthetic frames; targets are assumptions to re-set on the real camera/PC)
| Stage | Target | Measured |
|---|---|---|
| locate + track, every frame | p95 <= 30 ms | median 5 ms, p95 8 ms |
| measure one frame of one box | p95 <= 250 ms | median 106 ms, p95 193 ms |
| verdict latency after box fully visible | <= 3 s at 15 fps | median frame 27 (box fully visible from about frame 11) = 1.1 s |
Assumptions: caller feeds the latest frame (drops stale ones); one box measured at a time; belt speed <= ~400 px/s at 15 fps.
Every frame is located and tracked; only every `inspect_every_n`-th frame of a confirmed box is measured.

## Acceptance criteria and status
- Clean boxes pass at 0.9x-1.25x, varied wires/lighting/position/rotation (+-15 deg): met (synthetic).
- No defective box PASSes: 0/30 static, 0/12 live (synthetic).
- A single bad or good frame cannot decide a box: `test_temporal.py`.
- Sequential boxes, dropped frames, blank gaps, partial boxes, too-small boxes: `test_live.py`.
- NOT validated: real camera, motion blur, lens distortion, real lighting, perspective, belt vibration, real wires.

## Risks and open questions
- Perspective is not corrected (rectangle, not homography); needs a real camera mounting to decide.
- A whole missing end row shortens the rectangle (~10% scale error): the lattice fit then fails -> UNCERTAIN (safe, not FAIL).
- Two physical boxes riding nose to tail inside one gate could merge tracks; greedy matching is a shortcut.
- A box lost for more than `max_misses` frames and seen again becomes a new track (re-inspected, never mixed).
- Capacitors tilted in the box shift their tops and overlap neighbours' tops in the image; overlap is REVIEW by design.
- Thresholds are still provisional (Spec 002): shift 6.5 / 8.4 mm, diameter margin 1 mm, overlap 0.90, min pitch 40 px.
