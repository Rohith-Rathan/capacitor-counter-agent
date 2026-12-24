---
description: "Task list for Spec 002: Packing Box Quantity Detection"
---

> **Status 2026-12-22 (update):** T021–T030 and T032–T037 now done: box API, dashboard card, `FakeSegmenter` wiring tests (backend `tests/contract/test_box_count_*.py`, `test_pipeline_independence.py`; frontend `__tests__/box-count/`) — 342 backend contract+unit tests and 41 frontend tests pass. These prove rules, wiring, error states and simulated commands **only**; counting accuracy is unverified (no weights, no calibration). Still open: T031 (real model), T038–T042.
>
> **Prototype weights 2026-12-22 (T040 stays open):** `backend/models/box_segmenter.pt` was fine-tuned from `yolo11n-seg.pt` on only 3 annotated images (train: realboxB + synth__001, val: realboxA; 103 bodies, 3 boxes; 150 epochs CPU). Held-out mask P 0.95 / R 0.44 / mAP50 0.46 (one image, not counting accuracy). The `packing_box` class is not learned (best score 0.33 < `box_min_score` 0.5), so every real image returns UNCERTAIN/BOX_NOT_FOUND. Thresholds untouched and uncalibrated; no calibration images exist (T038–T041 open). More annotated boxes are required.
>
> **Earlier status:** T001–T020 done. T001–T008 each checked by an executed command (T002 import-only: inference not measured, no weights). T009–T012 now pass (`pytest tests/unit/box_count`, 140 tests, synthetic masks only) together with `tests/unit/test_architecture.py` (capacitor engine only; box engine import isolation checked once in a scratch script, T025 will make it a test). T016 `YoloSegmenter` is **unverified against a real model** (no weights): its mask conversion was exercised only with a stand-in result object. T021, T022, T027, T028 done (app runs on localhost; box endpoint answers 503 PIPELINE_PENDING until weights exist). T040 tooling is in place (`backend/training/`: labelme annotation, `prepare_dataset`, `train_box_seg`, README) but the annotations, weights and labelled calibration images are still missing, so T040 stays open. Remaining tasks not started.

# Tasks: Packing Box Quantity Detection

**Input**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/box-count-inspection.openapi.yaml](contracts/box-count-inspection.openapi.yaml), [quickstart.md](quickstart.md)

**Tests**: Included — plan.md §Testing Strategy defines them. Per CLAUDE.md §6 run only the focused commands named in each task, never the whole suite automatically. Test doubles (fake segmenter) live only under `backend/tests/`; passing them proves rules and wiring, **not** counting accuracy (accuracy comes only from the calibration report, T040/T041).

**Reuse policy (user instruction)**: Spec 001 built the pipeline skeleton (input → engine → output, error envelope, per-pipeline state/lock, card shell, calibration harness). Spec 002 **adds only what is box-specific** — the segmenter, body/wire filtering, reliability flags, count decision, thresholds. It does **not** create a second copy of the skeleton. Where 001 code is capacitor-shaped but the logic is generic, a task *extracts* it into a shared module and 001 calls it (behaviour unchanged, 001's focused tests re-run). 001's OCR engine, MFD parser, locator and decision are domain-specific and are **not** reused.

## Reuse map

| Concern | Source | How Spec 002 uses it |
|---|---|---|
| Upload read + decode validation, EXIF, size caps | `core/image_input.py` (`UploadSource`, `ImageLimits`, `validate_image`) | **As is**; `max_long_edge=imgsz` |
| Result base, invariants, `Status`, `MotorCommand`, `ErrorCode`, `InspectionError` | `core/schemas.py` | **As is**; add-only box subclasses (T003) |
| PASS→PROCEED / else STOP, no I/O | `core/output_adapter.py` `SimulatedOutputAdapter` | **As is**; single `app.state.output` instance |
| Errors → envelope (no command), `PipelinePending`, `InferenceError` | `core/errors.py`, `core/http_errors.py`, `core/limits.py` | **As is** (`box-count` path already maps to `box_count`) |
| Per-pipeline state + inference lock | `core/registry.py` `PipelineState` | **As is** |
| Inspection id, limits-from-settings, locked inference + error mapping | duplicated inline in `api/capacitor.py` | **Extracted** to `core/inspection_flow.py` (T004–T005) |
| YOLO weights/package guard → `PipelinePending` | inline in `capacitor/locator.py` | **Extracted** to `core/yolo.py` (T006) |
| Calibration `Gates`, 95% bound, seeded stratified split, versions | inline in `calibration/calibrate.py` | **Extracted** to `calibration/common.py` (T007) |
| Card shell, upload, badge, command, state machine, config hook, API client | `frontend/src/components/*`, `hooks/*`, `api/client.ts` | **As is**; precheck helpers extracted (T008) |
| `ConfigError`, `calibrated` rule pattern | `core/config.py` | `ConfigError` reused; box settings/thresholds in own module (different fields) |
| `requirements-yolo.txt` (ultralytics, torch) | exists | **As is**; pins updated after install (T002) |
| Segmenter, bodies, reliability, `decide_count`, box thresholds, box card | — | **New** (box-specific, no equivalent in 001) |

## Format: `[ID] [P?] [Story] Description`

- **[P]**: parallelisable (different files, no dependency on an incomplete task)
- **[Story]**: US1 / US2 / US3 per spec.md
- **[BLOCKED-U1/U2]**: cannot be completed until detector weights (U1) / labelled box images (U2) exist; everything else is buildable now.
- Constraints are cited as `data-model.md Entity.field`; canonical rules live there and are not restated.

---

## Phase 1: Setup

- [x] T001 Create empty packages with `__init__.py`: `backend/app/inspections/box_count/`, `backend/tests/unit/box_count/`; create folders `backend/calibration/box_samples/`, `frontend/src/features/box-count/`, `frontend/src/__tests__/box-count/`.
- [x] T002 [P] Runtime gate (plan U3): `pip install -r backend/requirements-yolo.txt` into the existing venv, then write `backend/scripts/check_yolo_runtime.py` that imports ultralytics/torch, prints versions, and — if `--weights` and `--image` are given — loads the weights, runs one prediction and prints load/inference time and instance count. Run the import-only mode now; record versions and outcome in research.md ("Verified environment facts") and pin exact versions in `backend/requirements-yolo.txt`. If torch/ultralytics cannot run on this Windows/Python 3.12 setup, stop and record the failure in research.md instead of substituting a fake detector. CPU latency vs the 15 s budget stays **unmeasured** until weights exist.

**Checkpoint**: YOLO runtime verified or the failure recorded.

---

## Phase 2: Foundational — extract shared logic so Spec 002 does not duplicate it

**Purpose**: Behaviour-preserving extractions from Spec 001. After each, re-run only the named 001 tests.

- [x] T003 [P] Add-only box schemas to `backend/app/core/schemas.py`: `BoxReasonCode` (values per `data-model.md InspectionResult.reason_code`) with a status map like `STATUS_FOR_REASON`; `BoxDetection` (`data-model.md InspectionResult.detections`: normalised box, score, status, exclude_reason); `BoxConfidenceDetail` (`data-model.md InspectionResult.confidence_detail`); `BoxCountInspectionResult(BaseInspectionResult)` with `inspection_type: Literal["box_count"]`, `expected_count`, `detected_count`, `reason_code`, `reliable`, `reliability_flags`, `thresholds_calibrated`, `processing_ms`, and a validator enforcing `data-model.md` Invariants 2–4 and 7 (reason/status consistency; any flag ⇒ UNCERTAIN); `BoxCountConfigView` (`data-model.md BoxCountConfigView`). Do not touch existing capacitor classes.
- [x] T004 [P] Create `backend/app/core/inspection_flow.py` with the logic currently inline in `api/capacitor.py`: `new_inspection_id()` (`INS-<UTC>-<4 hex>`), `image_limits(settings) -> ImageLimits` (duck-typed on `max_upload_bytes/max_pixels/min_short_side_px/allowed_formats`), and `run_locked(state, fn, log, inspection_id)` (acquire `state.lock`, re-raise `PipelinePending`, wrap any other exception as `InferenceError` after logging type only).
- [x] T005 Refactor `backend/app/api/capacitor.py` to call the T004 helpers instead of its private copies; no behaviour or response change. Verify: `pytest backend/tests/contract/test_capacitor_outcomes.py backend/tests/contract/test_capacitor_errors.py backend/tests/contract/test_capacitor_concurrency.py` (from `backend/`).
- [x] T006 [P] Create `backend/app/core/yolo.py` with `load_yolo(weights, pending_name, label)`: missing weights file or missing `ultralytics` import → `PipelinePending([pending_name], ...)` exactly as `YoloLocator` does today; returns the loaded model. Change `YoloLocator.__init__` in `backend/app/inspections/capacitor/locator.py` to use it (same pending names/messages). Verify: `pytest backend/tests/unit/test_config.py backend/tests/unit/test_architecture.py`.
- [x] T007 [P] Create `backend/calibration/common.py` holding the generic pieces of `calibrate.py`: `Gates`, `rule_of_three_upper_bound`, a seeded stratified split helper (group-aware: optional `group_of` so Spec 002 can split by `box_id`), `runtime_versions(packages)`, and a file-set SHA helper. Make `backend/calibration/calibrate.py` import them (keep `Gates`, `rule_of_three_upper_bound`, `split` importable from `calibration.calibrate` so existing tests are unchanged). Verify: `pytest backend/tests/unit/test_calibrate.py`.
- [x] T008 [P] Frontend: create `frontend/src/lib/upload.ts` exporting `MIME`, `acceptFor(allowed_formats)` and `precheckFile(file, {allowed_formats, max_upload_bytes})` moved verbatim from `features/capacitor/CapacitorCard.tsx`; make `CapacitorCard.tsx` import them. In `frontend/src/api/client.ts` add `BoxDetection`, `BoxCountResult extends BaseInspectionResult`, `BoxCountConfigView` types matching T003. Verify: `npx vitest run src/__tests__/CapacitorCard.test.tsx src/__tests__/CapacitorCardErrors.test.tsx` in `frontend/`.

**Checkpoint**: Shared modules exist, Spec 001 focused tests still pass, nothing box-specific written yet.

---

## Phase 3: User Story 1 — Verify the quantity in a packing box (P1) 🎯 MVP

**Goal**: Upload one box image → PASS/FAIL/UNCERTAIN with count, confidence, explanation, simulated command; hidden capacitors never inferred.

**Independent Test**: With the test-only fake segmenter, exact-50 → PASS/PROCEED; 48 and 52 → FAIL/STOP; overlap/occlusion/cut-off/ambiguous → UNCERTAIN/STOP. With real weights (blocked) the same via `pytest -m model`.

### Tests first (write, see them fail)

- [x] T009 [P] [US1] `backend/tests/unit/box_count/test_decision.py`: every row of plan.md decision table incl. precedence (several flags → first in order, all flags still returned); counts 0, 49, 50, 51; configurable expected (e.g. 10); PASS only when no flag; explanation states shortfall/excess/visible-count and contains "Counts capacitors visible in this image."; `confidence = min(box_score, min counted score)`, null with no box.
- [x] T010 [P] [US1] `backend/tests/unit/box_count/test_bodies.py` (synthetic boolean masks built in the test): body outside box mask ignored (`outside_box`); duplicate masks merged (`duplicate`); thin/elongated and tiny shapes → `excluded` `wire_like`/`too_small` while a body-shaped mask is kept (`data-model.md Body.status`, `Body.exclude_reason`); score split into counted / ambiguous / dropped; boxes that overlap while masks do not must not matter.
- [x] T011 [P] [US1] `backend/tests/unit/box_count/test_reliability.py` (synthetic masks): pairwise overlap just under/over `overlap_max_ratio` (intersection ÷ smaller area); border-touch for box and body within `edge_margin_px`; area outlier flagged only when n ≥ `min_n_for_size_stats`; `LOW_RESOLUTION`; `IMAGE_QUALITY` from blur/saturation on a blurred vs sharp synthetic image; flags per `data-model.md ReliabilityReport.flags`.
- [x] T012 [P] [US1] `backend/tests/unit/box_count/test_config.py`: loader rejects each inconsistent set in `data-model.md BoxThresholds` (`instance_ambiguous_floor`/`instance_accept_min_score` ordering, `box_min_score` range, `area_low_factor`/`area_high_factor` ordering, non-positive factors/ratios, `calibrated` without `calibration`, `calibration.false_pass_heldout != 0`); `thresholds_calibrated` false when `calibration.expected_quantity` ≠ configured quantity; `BoxCountConfig.expected_quantity` and `BoxCountConfig.imgsz` validation (positive int, upper bound); shipped file loads with `calibrated=false`.

### Implementation — backend

- [x] T013 [P] [US1] `backend/app/inspections/box_count/models.py`: dataclasses `Instance(cls, score, mask, box)`, `BoxRegion(mask, score, touches_border)`, `Body(instance, area_px, aspect_ratio, solidity, touches_border, status, exclude_reason=None)`, `ReliabilityReport(flags: set[BoxReasonCode], overlapping_pairs, median_area, blur_score, saturated_fraction, median_body_px)`, `Evidence(box, bodies, reliability, elapsed_ms=0)`, `Decision(status, reason_code, detected_count, confidence, confidence_detail, reason)`, plus constants `CAPACITOR_BODY`, `PACKING_BOX` — per data-model.md "Pipeline entities"; reliability flags reuse `BoxReasonCode` from `core/schemas.py` (no second enum). Field names are fixed by `tests/unit/box_count/helpers.py`.
- [x] T014 [US1] `backend/app/inspections/box_count/config.py`: `BoxCountSettings` (`data-model.md BoxCountConfig.expected_quantity`, `.imgsz`, `.max_upload_bytes`, `.max_pixels`, `.min_short_side_px`, `.allowed_formats`; env `BOX_*`; weights path default `backend/models/box_segmenter.pt`) and `load_box_settings(env)`, `reported_calibrated(thresholds, expected_quantity)`, and `load_box_thresholds(path)` returning nested frozen dataclasses (`BoxThresholds(detection, wire_filter, reliability, quality, calibrated, calibration, note)` over `DetectionLimits` / `WireFilterLimits` / `ReliabilityLimits` / `QualityLimits`, plus `BoxCalibration`) enforcing every rule in `data-model.md BoxThresholds` (fields `box_min_score`, `instance_accept_min_score`, `instance_ambiguous_floor`, `area_low_factor`, `area_high_factor`, `calibrated`, `calibration`), raising the existing `ConfigError`; expose the `thresholds_calibrated` rule from `data-model.md BoxThresholds`. Satisfies T012.
- [x] T015 [P] [US1] `backend/config/box_count.thresholds.json`: grouped provisional values per plan.md §Confidence and thresholds, `"calibrated": false`, `"calibration": null`, note stating they are unvalidated placeholders. Must load under T014.
- [x] T016 [US1] `backend/app/inspections/box_count/segmenter.py`: `BodySegmenter` Protocol (`segment(rgb) -> list[Instance]`) and `YoloSegmenter` built on `core/yolo.load_yolo(weights, "box_segmentation_weights", ...)`; converts ultralytics masks to boolean arrays at working-image size; classes `capacitor_body` / `packing_box` only. No stand-in detector.
- [x] T017 [US1] `backend/app/inspections/box_count/bodies.py`: pure functions `select_box(instances, thresholds)` and `build_bodies(instances, box, thresholds)` (output keeps input order; below-floor instances are dropped first, then outside-box → excluded, then mask-IoU dedupe keeping the higher score, then shape; solidity = contour area ÷ convex-hull area, aspect = long ÷ short side of the min-area rectangle) — best box region ≥ `box_min_score`; centroid-in-box filter; mask-IoU de-dup (`dedupe_mask_iou`); wire/shape exclusion (`body_min_area_frac`, `wire_max_aspect_ratio`, `wire_min_solidity`); counted/ambiguous/dropped split. Satisfies T010.
- [x] T018 [US1] `backend/app/inspections/box_count/reliability.py`: pure functions producing the flags and `ReliabilityReport` (overlap on masks, border touch, size outlier, low resolution, blur via variance of Laplacian measured inside the box mask eroded by a few pixels so the box rim is ignored — whole frame when no box; saturated fraction = pixels with gray ≥ 250 or ≤ 5; `median_body_px` = median √area of counted bodies; overlap pairs index into the `bodies` list passed in). Signature `assess(rgb, box, bodies, thresholds)`. Satisfies T011.
- [x] T019 [US1] `backend/app/inspections/box_count/decision.py`: `decide_count(evidence, expected_quantity) -> Decision` (no thresholds argument: reliability flags are already in the evidence), the ordered rules of plan.md; plain-language reasons; confidence and `confidence_detail`. Imports nothing from web/upload/output layers. Satisfies T009.
- [x] T020 [US1] `backend/app/inspections/box_count/engine.py`: `BoxCountEngine.inspect(ValidatedImage) -> Outcome(evidence, decision)` orchestrating segment → box → bodies → reliability → `decide_count`. No FastAPI/upload/output imports (FR-014).
- [x] T021 [US1] `backend/app/api/box_count.py`: `build_box_count_state(settings)` (never raises; missing weights → pending `box_segmentation_weights`; config error → `box_count_config`; mirrors `build_capacitor_state`), `POST /api/inspection/box-count` and `GET /api/inspection/box-count/config` using `core/inspection_flow` helpers, `UploadSource`, `validate_image(max_long_edge=settings.imgsz)`, `app.state.output.send`, and `BoxCountInspectionResult`; detections normalised to 0–1 on the EXIF-oriented image; log metadata only.
- [x] T022 [US1] `backend/app/main.py`: add optional `box_count_state_factory` to `create_app` (existing signature and defaults unchanged), `app.state.box_count` default pending state, load it in the lifespan **after** and independently of capacitor (own try/except via `build_box_count_state`), `include_router(box_count.router)`.

### Tests — backend wiring

- [x] T023 [P] [US1] `backend/tests/fakes.py`: add test-only `FakeSegmenter` (returns configured synthetic instances/masks, optional delay/error) and `box_ready_state()` / `box_pending_state()` builders. `backend/tests/conftest.py`: extend `make_client` with optional `box_count_state_factory` (default keeps current behaviour).
- [x] T024 [US1] `backend/tests/contract/test_box_count_api.py`: via `FakeSegmenter` assert each outcome row (50 → PASS/PROCEED; 48, 52 → FAIL/STOP with shortfall/excess text; overlap, ambiguous, cut-off, box-not-found → UNCERTAIN/STOP; empty box → FAIL count 0); response validates against `BoxCountInspectionResult` and the `InspectionResult` schema in `contracts/box-count-inspection.openapi.yaml` (same approach as `test_capacitor_outcomes.py`); `thresholds_calibrated` false; `GET /config` with and without weights.
- [x] T025 [US1] Generalise `backend/tests/unit/test_architecture.py` to parametrize over both engine modules (`app.inspections.capacitor.engine`, `app.inspections.box_count.engine`) instead of copying the test.
- [x] T026 [US1] Run focused backend checks from `backend/`: `pytest tests/unit/box_count tests/contract/test_box_count_api.py tests/unit/test_architecture.py tests/contract/test_capacitor_outcomes.py`. Fix until green; report counts honestly.

### Frontend

- [x] T027 [P] [US1] `frontend/src/features/box-count/BoxCountCard.tsx`: thin card on the shared `InspectionCard`, `ImageUpload`, `StatusBadge`, `CommandPanel`, `useInspection<BoxCountResult>("/api/inspection/box-count")`, `useConfig`, and `lib/upload.ts`. Shows `Expected: N capacitors` from config, detected count or "Not available", confidence labelled "model score", reason, simulated command, the note "Counts capacitors visible in this image.", the "Thresholds not yet calibrated" line, and a pending banner when `pipeline_ready` is false. No reference to the Capacitor card.
- [x] T028 [US1] `frontend/src/pages/Dashboard.tsx`: replace the Spec 002 placeholder `<section>` with `<BoxCountCard />`.
- [x] T029 [P] [US1] `frontend/src/__tests__/box-count/BoxCountCard.test.tsx` (+ box fixtures added to `__tests__/helpers.tsx`): PASS / FAIL / UNCERTAIN rendering, expected quantity from config, "Not available" when null, command shown only on result, pending banner disables Analyse.
- [x] T030 [US1] Run `npx vitest run src/__tests__/box-count/BoxCountCard.test.tsx` in `frontend/`.

### Real-model verification — blocked

- [ ] T031 [US1] [BLOCKED-U1/U2] `backend/tests/integration/test_box_count_models.py` (`model` marker, skipped with reason when weights/sample absent): real `YoloSegmenter` on the user's confirmed 50-capacitor sample (quickstart "Known samples"; copy into `backend/calibration/box_samples/` and add its row to `box_labels.csv` only when the file is provided — never invent rows). Assert the pipeline runs and report the observed count/flags; do **not** assert PASS before calibration.

**Checkpoint**: US1 works end-to-end with the fake segmenter; real counting unverified until T031.

---

## Phase 4: User Story 2 — Re-run inspections independently (P2)

**Goal**: A second upload clears the first result; the two cards and two backend pipelines never affect each other.

**Independent Test**: Run → select new image → result cleared; actions in one card leave the other's image/result unchanged; one pipeline pending does not break the other.

- [x] T032 [P] [US2] `frontend/src/__tests__/box-count/card-isolation.test.tsx`: render `Dashboard` with both cards; run the Box card then the Capacitor card (and the reverse) and assert each card's preview/result is unchanged by the other; selecting a new file in the Box card clears its previous result; double-click on Analyse issues one request.
- [x] T033 [P] [US2] `backend/tests/contract/test_pipeline_independence.py`: box pipeline pending/failed → capacitor endpoint and `/api/health` still work; capacitor pipeline pending → box endpoint still works; box lock does not block a capacitor request (reuses `make_client`).
- [x] T034 [US2] Run `npx vitest run src/__tests__/box-count/card-isolation.test.tsx` (in `frontend/`) and `pytest tests/contract/test_pipeline_independence.py` (in `backend/`).

---

## Phase 5: User Story 3 — Invalid input and failures (P2)

**Goal**: Invalid files and failures show an Inspection Error, never a command; page stays usable.

**Independent Test**: text-as-`.jpg`, unsupported format, oversized, missing field, inference exception, pending weights → error envelope, no `motor_command`.

- [x] T035 [P] [US3] `backend/tests/contract/test_box_count_errors.py`: reuse `post`/`png_bytes` helpers; cover the plan.md Error Handling table (400 `INVALID_IMAGE`, 415 `UNSUPPORTED_TYPE`, 413 `FILE_TOO_LARGE` incl. body-size middleware, 422 `INVALID_REQUEST`, 503 `PIPELINE_PENDING`, 500 `INFERENCE_FAILED` with no exception text in the body); every error has `inspection_type == "box_count"` and **no** `motor_command`.
- [x] T036 [P] [US3] `frontend/src/__tests__/box-count/BoxCountCardErrors.test.tsx`: precheck rejection (type/size), server error and network error render "Inspection error" with no command, retry works, page still usable.
- [x] T037 [US3] Run `pytest tests/contract/test_box_count_errors.py` (in `backend/`) and `npx vitest run src/__tests__/box-count/BoxCountCardErrors.test.tsx` (in `frontend/`).

---

## Phase 6: Calibration tooling & polish

- [ ] T038 [P] `backend/calibration/calibrate_box.py` + `backend/tests/unit/box_count/test_calibrate_box.py`: reads `box_labels.csv` (`file, box_id, true_count, countable, tags`), splits **by `box_id`** via `calibration/common.py`, runs the real engine once per image storing raw outputs, sweeps the primary thresholds on the tune split, selects zero false PASS then max PASS recall, verifies on held-out (false PASS must be 0), writes the report and — only with `--write` and passing gates — `box_count.thresholds.json` with `calibrated: true` metadata (`data-model.md BoxThresholds.calibration`). Unit-test the selection/gating on **synthetic** score tables only (labelled as such), like Spec 001's `test_calibrate.py`.
- [ ] T039 [P] Optional (P2): `frontend/src/features/box-count/DetectionsOverlay.tsx` drawing counted / ambiguous / excluded boxes from `BoxCountResult.detections` over the preview; render it in `BoxCountCard.tsx`; test in `frontend/src/__tests__/box-count/DetectionsOverlay.test.tsx`. The card must work without it.
- [ ] T040 [BLOCKED-U1/U2] Obtain detector weights (annotate body-footprint masks + box; fine-tune; place at the configured weights path) and labelled box images covering plan.md §Calibration step 2. Then derive wire-filter limits from labelled body-mask statistics (plan step 4).
- [ ] T041 [BLOCKED-U1/U2] Run `python backend/calibration/calibrate_box.py` on the real samples; keep `calibrated: false` unless held-out false PASS = 0; commit the report under `backend/calibration/reports/`. SC-002/SC-003 may be claimed **only** from this report.
- [ ] T042 Update `quickstart.md` "Validation results" with what was actually executed (which scenarios, with fake vs real segmenter), mark unverified scenarios, and add a status line at the top of this file. Note open items U6 (AGPL licence) and U8 (unratified constitution) — recommend `/speckit-constitution` before production use.

---

## Dependencies & execution order

- Phase 1 → Phase 2 (T003–T008 mostly parallel; T005 needs T004). All US phases need Phase 2.
- US1 internal order: tests T009–T012 → T013 → T014/T015 → T016–T018 (parallel after T013/T014) → T019 → T020 → T021 → T022 → T023–T026; frontend T027–T030 can start once T003/T008 exist (needs only the contract types). T031 blocked.
- US2 and US3 depend on US1's endpoint and card; they are independent of each other.
- T038 depends on T020 and T007; T040–T041 depend on external inputs.

## Parallel examples

```text
Phase 2:  T003, T004, T006, T007, T008          (then T005 after T004)
US1 tests: T009, T010, T011, T012               (different files)
US1 impl:  T015 ‖ T013 → then T016, T017, T018  (different files)
Frontend:  T027 ‖ T029 ‖ backend T021           (after T003/T008)
US2/US3:   T032, T033, T035, T036               (all different files)
```

## Implementation strategy

1. **MVP = Phases 1–3 (T001–T030)**: complete backend + card with the fake segmenter. Rules, wiring and UI are verifiable now; real counting is not.
2. Add US2, US3 (small, mostly tests over shared code).
3. T038 now; T040/T041 when weights and labelled images exist. Until then the API answers `503 PIPELINE_PENDING` and the card says so — never a fabricated count.

## Notes

- Total 42 tasks: Setup 2, Foundational 6, US1 23, US2 3, US3 3, Polish 5 (T038–T042; T040/T041 blocked, T031 blocked).
- Not verified at the time of writing: any task. Update statuses only after the named command has actually been run.
