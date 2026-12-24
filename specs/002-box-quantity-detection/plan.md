# Implementation Plan: Packing Box Quantity Detection

**Branch**: `002-box-quantity-detection` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/002-box-quantity-detection/spec.md`

## Summary

Upload one packing-box image → validate → segment capacitor **bodies** and the box region with a YOLO instance-segmentation model → exclude wires, duplicates and out-of-box objects → count counted bodies → run deterministic reliability checks (overlap, occlusion, cut-off, ambiguity, image quality) → compare with the expected quantity (default 50) → PASS / FAIL / UNCERTAIN with simulated PROCEED / STOP. Only **visible** bodies are counted; hidden or out-of-frame capacitors are never inferred. Any reliability flag makes the result UNCERTAIN. Thresholds are configuration that ship **uncalibrated and labelled as such**, set by a calibration script on labelled sample images. Reuses Spec 001's architecture and shared UI; Spec 001 files are untouched. Rationale and alternatives: [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.12 (shared backend venv with Spec 001); TypeScript 5 / Node (shared frontend)

**Primary Dependencies**: FastAPI, pydantic v2, Pillow, NumPy, opencv-python-headless, ultralytics (YOLO-seg) + torch/torchvision (CPU). Exact pins fixed at implementation after a successful install. (PaddleOCR is not used by this feature.)

**Storage**: None. In-memory processing, no image retention. Config/threshold files only.

**Testing**: pytest (+ httpx TestClient); Vitest + Testing Library

**Target Platform**: Local Windows machine, CPU inference

**Project Type**: web application (backend + frontend), extending the shared app

**Performance Goals**: Result visible ≤ 15 s after clicking Analyse (SC-001). **Unmeasured** until the detector runs on this machine; model size and `imgsz` are chosen against this budget.

**Constraints**: No camera/PLC/motor I/O. No fabricated counts; missing weights → `PIPELINE_PENDING`. Single still image. Count = visible bodies only. Own weights, thresholds, lock, router (independent of Spec 001).

**Scale/Scope**: One image at a time; one card of two on the shared page.

## Constitution Check

`.specify/memory/constitution.md` is still the **unfilled template** — no ratified principles to gate against; nothing silently waived. Checked against CLAUDE.md and the PRD instead:

| Source | Check | Result |
|---|---|---|
| CLAUDE.md §4 | Deterministic code for business rules; no unnecessary LLM calls | Pass — geometry, reliability flags and `decide_count()` are pure code |
| CLAUDE.md §4 | No mocked functionality presented as real | Pass — fakes only under `tests/`; missing weights → `PIPELINE_PENDING` |
| CLAUDE.md §4 | Simple; reuse existing patterns | Pass — reuses Spec 001 ports/envelope; one new port (`BodySegmenter`), justified by D3 |
| CLAUDE.md §7 | No secrets; validate input; no commit/deploy | Pass |
| PRD §7/§8 | Input/Engine/Output separation; uncertain never PASS; independent workflows | Pass |
| PRD §10 | No camera/PLC/motor | Pass |
| Spec FR-011 | Pending integration reported, not faked | Pass |
| Spec "no hidden counting" (user constraint) | Hidden/occluded bodies never inferred | Pass — D2; residual risk R1 stated, not concealed |

Post-design re-check: unchanged. Recommend ratifying the constitution (`/speckit-constitution`) before implementation.

## Architecture

```text
 ImageSource (port)       BoxCountEngine (pure)                                   OutputAdapter (port)
 ┌──────────────┐   ┌──────────────────────────────────────────────────┐   ┌─────────────────────────┐
 │ UploadSource │──▶│ validate → segment → filter → count → reliability │──▶│ SimulatedOutputAdapter  │
 │ (POC)        │   │ → decide_count()                                  │   │ (no I/O)                │
 │ CameraSource │   │ returns BoxCountOutcome; no HTTP/UI/command I/O   │   │ PlcOutputAdapter(future)│
 │ (future)     │   └──────────────────────────────────────────────────┘   └─────────────────────────┘
 └──────────────┘
```

- Engine depends only on image bytes + config (FR-014). Swapping to live camera/PLC = new `ImageSource` / `OutputAdapter`; engine and rules untouched.
- **Reused from Spec 001 plan (`core/`)**: config loader pattern (`calibrated` flag + metadata), `ImageSource`/`UploadSource` + decode-based validation, error envelope and `InspectionError`, `OutputAdapter`/`SimulatedOutputAdapter`, and the frontend `InspectionCard`, `ImageUpload`, `StatusBadge`, `CommandPanel`, `SimulationBanner`, `useInspection`.
- **Cross-spec coordination (no edit to Spec 001 made)**: `core/schemas.py` must expose a *generic* result base (common PRD §6 fields, `inspection_type` as a value) with per-feature subclasses for `reason_code` and extras; `image_input` must take the working long-edge size as a parameter. Whichever feature is implemented first creates `core/`; if it is built capacitor-specific, the first Spec 002 task generalises it without changing Spec 001 behaviour or its contract.
- **Independence**: separate router, weights path, thresholds file, inference lock and readiness flag. Startup must tolerate one pipeline's models being absent.

### Pipeline and data flow

1. **Validate** (`core/image_input.py`): size, decode (JPEG/PNG/WebP by content), pixel cap, minimum short side, EXIF orientation, RGB; downscale long edge to `imgsz` (provisional 1280). Failure → `InspectionError`.
2. **Quality gate**: blur metric (variance of Laplacian) and saturated-pixel fraction, computed on the box region once found (whole frame before). Failure → flag `IMAGE_QUALITY`.
3. **Segment** (`BodySegmenter`): YOLO-seg → instances `(class, score, mask, box)`. Weights missing → `PIPELINE_PENDING`.
4. **Box**: best `packing_box` instance ≥ `box_min_score`, else flag `BOX_NOT_FOUND`. Box mask touching frame border → `BOX_NOT_FULLY_VISIBLE`.
5. **Body filtering** (`bodies.py`, geometry on masks):
   - keep `capacitor_body` with centroid inside box mask (others → ignored, listed as outside-box in `detections` as `excluded`)
   - mask-IoU de-duplication (> `dedupe_mask_iou`)
   - **wire exclusion**: area < `body_min_area_frac` of box area, aspect ratio > `wire_max_aspect_ratio`, or solidity < `wire_min_solidity` → `excluded`
   - split by score into **counted** (≥ `instance_accept_min_score`), **ambiguous** (≥ `instance_ambiguous_floor`), dropped
6. **Reliability** (`reliability.py`): flags per [research D6](research.md): `LOW_RESOLUTION`, `BODY_CUT_OFF`, `AMBIGUOUS_DETECTIONS`, `OVERLAP_OCCLUSION`, `INCONSISTENT_BODY_SIZE` (plus the flags above).
7. **Decide** (`decision.py`, pure): ordered rules below.
8. **Command** (`OutputAdapter`): `PASS → PROCEED`; else `STOP`; `control_mode = SIMULATED`; none on error.

### Decision logic (ordered; first match wins)

| # | Condition | Status | `reason_code` |
|---|---|---|---|
| 1 | Pipeline unavailable / invalid file / inference failure | *Error, no command* | `PIPELINE_PENDING` / `INVALID_IMAGE` / … |
| 2 | Image too blurry / badly exposed | UNCERTAIN | `IMAGE_QUALITY` |
| 3 | Bodies too small to separate | UNCERTAIN | `LOW_RESOLUTION` |
| 4 | No reliable box region | UNCERTAIN | `BOX_NOT_FOUND` |
| 5 | Box touches frame border | UNCERTAIN | `BOX_NOT_FULLY_VISIBLE` |
| 6 | A counted body touches frame border | UNCERTAIN | `BODY_CUT_OFF` |
| 7 | Any ambiguous-band detection | UNCERTAIN | `AMBIGUOUS_DETECTIONS` |
| 8 | Any mask pair overlapping > `overlap_max_ratio` | UNCERTAIN | `OVERLAP_OCCLUSION` |
| 9 | Body area outlier vs median (when n ≥ `min_n_for_size_stats`) | UNCERTAIN | `INCONSISTENT_BODY_SIZE` |
| 10 | `count < expected` (including a reliable 0) | FAIL | `COUNT_BELOW` |
| 11 | `count > expected` | FAIL | `COUNT_ABOVE` |
| 12 | `count == expected` | PASS | `COUNT_MATCH` |

All raised flags are returned in `reliability_flags`, not just the first; `reason_code` is the first by this order. The explanation states the visible count and, for UNCERTAIN, what prevented a reliable count. PASS/FAIL explanations include "Counts capacitors visible in this image."

Expected quantity: positive integer from config (default 50, validated, upper sanity bound e.g. 1000); never hard-coded in logic (FR-004).

### Confidence and thresholds

- `confidence = min(box_score, min counted-instance score)` — raw model score, **not a calibrated probability**; returned with `confidence_detail {box, instance_min, instance_mean}`. Null when the box isn't found. Reliability comes from the flags, not from confidence alone.
- `backend/config/box_count.thresholds.json`, grouped: **detection** (`box_min_score`, `instance_accept_min_score`, `instance_ambiguous_floor`, `dedupe_mask_iou`), **wire filter** (`body_min_area_frac`, `wire_max_aspect_ratio`, `wire_min_solidity`), **reliability** (`overlap_max_ratio`, `area_low_factor`, `area_high_factor`, `min_n_for_size_stats`, `edge_margin_px`, `min_body_px`), **quality** (`min_blur_score`, `max_saturated_fraction`), plus `imgsz`, `calibrated`, `calibration`.
- Shipped values are **provisional development placeholders, conservative, not validated**; file ships `"calibrated": false`; every response carries `thresholds_calibrated`; UI shows "Thresholds not yet calibrated". Startup validation rejects inconsistent sets (e.g. `ambiguous_floor ≥ accept_min`) and rejects `calibrated: true` without metadata or with held-out false PASS ≠ 0. If configured expected quantity ≠ the quantity recorded in `calibration`, `thresholds_calibrated` is reported `false`.

### Calibration (sample-image procedure)

Prerequisites: detector weights (U1) and labelled box images (U2) — neither exists yet.

1. **Collect** real box images from the intended camera, lighting and box type. `backend/calibration/box_labels.csv`: `file, box_id, true_count, countable, tags`. `true_count` blank when genuinely unknowable; `countable` ∈ yes/no (no = overlap, occlusion, cut-off, stacked/hidden layer, unusable image). `tags`: clean, dense, wires_tangled, overlap, occluded, partial_frame, stacked, glare, blur, low_light, empty, foreign_objects, extra, short.
2. **Cover**: exact-50 clean; 49/51 and other off-by-few counts (the hardest FAIL cases); empty; tangled wires; each unreliable condition; hidden/stacked cases (to measure R1). Guideline, not a requirement: ≥ 30 images that must **not** PASS, ≥ 30 that should; zero false PASS in N such images only bounds the rate to ≈ 3/N at 95% (30 → ≤ 10%).
3. **Split by `box_id`** into train (detector), tune, held-out — disjoint, seeded, stratified by tag; images in the train split never appear in tune/held-out. Instance masks are needed only for the train split (and a small subset for wire-filter statistics).
4. **Derive wire-filter limits** from labelled body-mask statistics (observed aspect ratio / solidity range × safety margin), not by guess.
5. **Run** `backend/calibration/calibrate_box.py` with loosest settings, storing raw per-image outputs; sweep the primary thresholds (`instance_accept_min_score`, `instance_ambiguous_floor`, `overlap_max_ratio`, `area_*_factor`) on the tune split.
6. **Select** settings with **zero false PASS** on tune (false PASS = PASS where truth ≠ expected **or** `countable = no`), then maximise PASS recall on countable exact-expected boxes. Quality limits are set from the blur/saturation distributions of images labelled blur/glare vs clean.
7. **Verify** on held-out: false PASS must be 0; also report false FAIL, UNCERTAIN rate per tag, count MAE on reliable images, wire-tag accuracy, and the 95% bound.
8. **Write** `box_count.thresholds.json` with `calibrated: true` + metadata (date, counts, split hash, expected quantity, camera/box description, model/library versions). Any held-out false PASS ⇒ stays `calibrated: false`.
9. **Re-calibrate** on change of camera, lighting, box type, expected quantity, or detector weights.

Residual risk R1 (fully hidden capacitors) is *measured and reported* by the hidden/stacked samples; calibration cannot remove it.

## Project Structure

### Documentation (this feature)

```text
specs/002-box-quantity-detection/
├── spec.md
├── plan.md              # this file
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── box-count-inspection.openapi.yaml
├── checklists/requirements.md
└── tasks.md             # created later by /speckit-tasks
```

### Source Code (additions only; shared modules are those in Spec 001's plan)

```text
backend/
├── config/
│   └── box_count.thresholds.json         # provisional, calibrated:false
├── app/
│   ├── api/
│   │   └── box_count.py                  # POST /inspection/box-count, GET .../config
│   └── inspections/box_count/
│       ├── engine.py                     # BoxCountEngine (orchestrates stages)
│       ├── segmenter.py                  # BodySegmenter port, YoloSegmenter
│       ├── bodies.py                     # box filter, dedupe, wire exclusion, scoring split
│       ├── reliability.py                # flags: overlap, cut-off, size, ambiguity, quality
│       └── decision.py                   # decide_count(): pure rules
├── calibration/
│   ├── calibrate_box.py
│   ├── box_labels.csv                    # user-supplied
│   └── box_samples/                      # user-supplied images
└── tests/
    ├── unit/box_count/                   # decision, bodies, reliability (synthetic masks)
    ├── contract/test_box_count_api.py
    └── integration/test_box_count_models.py   # marker `model`
frontend/src/
├── features/box-count/BoxCountCard.tsx   # thin card on shared InspectionCard
├── features/box-count/DetectionsOverlay.tsx  # P2 optional
└── __tests__/box-count/ , card-isolation.test.tsx
```

`main.py` change: register the router and load this pipeline's models in the lifespan under its own try/except so absence yields "pending", not a crash. `Dashboard.tsx`: replace Spec 001's "pending" placeholder slot with `BoxCountCard`.

**Structure Decision**: Extend the existing web-app layout; new feature code is isolated in `inspections/box_count/` and `features/box-count/`. No Spec 001 inspection code is edited; the only touched shared points are `main.py` router registration, `Dashboard.tsx` slot, and the `core/` generalisation noted above.

## Error Handling

| Situation | HTTP | `error_code` / outcome |
|---|---|---|
| Not an image / corrupt | 400 | `INVALID_IMAGE` |
| Type not JPEG/PNG/WebP | 415 | `UNSUPPORTED_TYPE` |
| > size limit | 413 | `FILE_TOO_LARGE` |
| Missing `image` field | 422 | `INVALID_REQUEST` |
| Weights/models not available | 503 | `PIPELINE_PENDING` |
| Unexpected inference exception | 500 | `INFERENCE_FAILED` (logged, not returned) |
| Valid image, unreliable count | 200 | UNCERTAIN + reason code + flags |

Errors carry `status: "ERROR"`, a message, no `motor_command`; the other card and the page remain usable; retry always possible.

## Frontend behaviour (Box card)

States identical to Spec 001's machine: `idle → selected → analysing → result | error → selected`; Analyse disabled while analysing; superseded request aborted; stale response discarded; new file clears the old result. Shows image, `Expected: 50 capacitors`, detected count or "not available", confidence ("model score"), status badge, explanation, `Simulated command`, and the note "Counts capacitors visible in this image." Optional overlay marks counted / ambiguous / excluded bodies from `detections`. Card has no reference to the Capacitor card's state.

## Testing Strategy

| Layer | What | Models |
|---|---|---|
| Unit — `decision` | All 12 rows; precedence; count 0, 49, 50, 51; configurable expected (e.g. 10) | No |
| Unit — `bodies`/`reliability` | Synthetic masks: mask dedupe; wire-like thin/elongated shape rejected, body kept; box-outside body ignored; pairwise overlap just under/over limit; border touch; area outlier with/without enough bodies; boxes overlapping while masks don't (must NOT flag) | No |
| Unit — thresholds | Loader rejects inconsistent sets; `calibrated` rules; quantity-mismatch → not calibrated | No |
| Contract/API | Outcome per rule via test-only fake segmenter; invalid/oversized/unsupported/corrupt; no command on error; response matches OpenAPI; `PIPELINE_PENDING`; capacitor endpoint unaffected when box models absent and vice versa | No |
| Integration (`model`) | Real detector on real samples; skipped and reported skipped when absent | Yes |
| Calibration | `calibrate_box.py` report = evidence for thresholds and accuracy claims | Yes |
| Frontend | Card states; new file clears result; stale-response guard; card isolation with both cards live | No |
| Manual | [quickstart.md](quickstart.md) | Yes |

Passing unit/contract tests prove rules and wiring, **not** counting accuracy; accuracy claims (SC-002, SC-003) come only from the calibration report.

## Unresolved Dependencies

| ID | Dependency | Status | Blocks |
|---|---|---|---|
| U1 | Segmentation weights for `capacitor_body` + `packing_box`. None known to exist; needs annotated images (body-footprint masks, wires not carved out or labelled) + fine-tune from COCO-pretrained weights (download unverified offline) | **Open** | Everything beyond rules/wiring |
| U2 | Labelled box images from the real camera, lighting, box type, incl. 49/51, tangled wires, overlap, hidden/stacked | **Open** (none in repo) | Calibration; SC-002/SC-003 evidence |
| U3 | Ultralytics/torch actually running on this Windows + Python 3.12 venv; CPU latency vs 15 s budget | Unverified (dry-run only) | Performance goal; model-size choice |
| U4 | Operating envelope (single layer, open top, fixed overhead camera) | **Confirmed 2026-12-22** by the user for the camera ("one camera on top, box top view always"). Single layer / open top are not stated but are what the user's sample shows; the plan assumes them. If a two-layer or lidded box is ever used, R1 grows and PASS can't be trusted | — |
| U5 | Box/tray type and capacitor body type(s) | **Partly known** from one sample: open cardboard carton, upright white cylinders in a ~5-wide grid, yellow/black leads spread over neighbours. Not enough to set any limit | Wire-filter limits, `imgsz` |
| U6 | Ultralytics AGPL-3.0 licensing for production | To verify | Production only |
| U7 | `core/` generalisation across Specs 001/002 (see Architecture) | Planned task | Implementation order |
| U8 | Constitution unratified | Open | Formal gate |

**Residual risk R1**: fully hidden capacitors (second layer, under lid) are undetectable from one image. Not mitigated by software; stated in UI, quantified in calibration, bounded by the operating envelope (U4).

## Complexity Tracking

No constitution violations. New abstraction: `BodySegmenter` only (swappable detector, test seam); all others reuse Spec 001 ports.
