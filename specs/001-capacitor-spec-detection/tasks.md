---
description: "Task list for Spec 001: Capacitor Specification Detection"
---

> **Status 2026-12-22:** all 51 tasks implemented and each checked against an executed test/script (see quickstart.md *Validation results*). Not verified: visual browser pass, live `yolo` mode (U1), any accuracy claim beyond the single sample (U2).

# Tasks: Capacitor Specification Detection

**Input**: Design documents from `/specs/001-capacitor-spec-detection/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/capacitor-inspection.openapi.yaml](contracts/capacitor-inspection.openapi.yaml), [quickstart.md](quickstart.md)

**Tests**: Included — [plan.md](plan.md) §Testing Strategy defines them. Per CLAUDE.md §6 run only the focused test commands named in each task; never the whole suite automatically.

**Verification policy (user instruction: models, not eye checks)**: Behaviour is proven by automated checks that run the **real OCR model** — `model`-marked tests and `backend/scripts/smoke_capacitor.py` — never by looking at a screenshot. Test doubles (fake locator/OCR) are allowed only under `backend/tests/` to test rules and wiring; they never ship in runtime code and passing them is not an accuracy claim. A scenario that genuinely needs a browser is labelled **MANUAL** and reported as unverified until run.

**Cost / licence policy**: Only free, locally-run open-source components. No paid API, no cloud service, no API key. Default install excludes Ultralytics (AGPL-3.0) — it is in an optional requirements file used only by `yolo` mode.

**Organization**: Grouped by user story. Paths follow plan.md §Project Structure. `core/` modules are written **generically** (Spec 002 reuses them: plan 002 §Architecture, U7).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: parallelisable (different files, no dependency on an incomplete task)
- **[Story]**: US1 / US2 / US3 per spec.md
- `data-model.md` citations are written `data-model.md Entity.field`; canonical constraints live there and are not restated.

---

## Phase 1: Setup

**Purpose**: Project skeleton, runtime proof, and the first real sample.

- [x] T001 Create the directory skeleton from plan.md §Source Code: `backend/{app/{core,api,inspections/capacitor},config,calibration/{samples,reports},scripts,tests/{unit,contract,integration}}` with `__init__.py` files, and `frontend/`.
- [x] T002 Create the Python 3.12 venv (`py -3.12 -m venv backend/.venv`), write `backend/requirements.txt` (fastapi, uvicorn, python-multipart, pydantic, pillow, numpy, opencv-python-headless, paddlepaddle CPU, paddleocr, pytest, httpx) and a separate optional `backend/requirements-yolo.txt` (ultralytics, torch, torchvision). Install `requirements.txt` only; after it imports cleanly, pin the exact installed versions.
- [x] T003 [P] Scaffold the frontend in `frontend/` (Vite + React + TypeScript + Tailwind + Vitest + Testing Library); dev server proxies `/api` to the backend port.
- [x] T004 [P] Add `backend/pytest.ini` registering the `model` marker (skipped with an explicit reason when models/samples are absent) and `testpaths`.
- [x] T005 Copy the user's capacitor sample (`C:\Users\Rohit\AppData\Local\Temp\claude\16b2df88bfa182ef\9f6da225-d5ff-47e6-a3d6-08ad4415bb66\images\2.png`) to `backend/calibration/samples/amcap_2p25_mfd.png` and create `backend/calibration/labels.csv` (`file,truth,tags`) with its row: truth `2.25`, tags `clean`. Do not add invented rows.
- [x] T006 Runtime gate (plan U3): write `backend/scripts/check_ocr_runtime.py` that loads PaddleOCR on CPU, runs it on the T005 sample and prints versions, load time, inference time and every recognised line with its score. Run it. **If PaddleOCR cannot initialise or run on this machine, stop** and switch the `OcrEngine` implementation to RapidOCR (same port, research D4), recording the decision and reason in research.md, before continuing. Record the observed lines/timings in research.md ("Verified environment facts").

**Checkpoint**: A real OCR model runs on this machine against the real sample.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared infrastructure every story needs. **No user-story work before this completes.**

- [x] T007 [P] Create `backend/config/capacitor.thresholds.json` with `locator_min_confidence` 0.50, `ocr_min_confidence` 0.90, `near_miss_min_confidence` 0.95, `calibrated: false`, `calibration: null`, and a `note` field stating these are provisional development placeholders with no validation (plan §Confidence and thresholds).
- [x] T008 Implement `backend/app/core/config.py`: settings from env/defaults (data-model.md InspectionConfig.expected_mfd, InspectionConfig.locator_mode — default `ocr_only` until detector weights exist, InspectionConfig.max_upload_bytes, InspectionConfig.max_pixels, InspectionConfig.min_short_side_px, InspectionConfig.allowed_formats, InspectionConfig.time_budget_s) and a thresholds loader enforcing every rule in data-model.md Thresholds.calibrated / Thresholds.calibration / Thresholds.ocr_min_confidence / Thresholds.near_miss_min_confidence / Thresholds.locator_min_confidence; violations raise a clear startup error for this pipeline.
- [x] T009 [P] Unit tests for T008 in `backend/tests/unit/test_config.py`: defaults, env override, each threshold rule rejected, `calibrated=true` without metadata rejected, `calibrated=true` with `false_pass_heldout != 0` rejected.
- [x] T010 [P] Implement `backend/app/core/schemas.py`: a generic result base (common PRD §6 fields, `inspection_type` as a value), `CapacitorInspectionResult` (data-model.md InspectionResult.status, InspectionResult.motor_command, InspectionResult.confidence, InspectionResult.reason_code, InspectionResult.capacitor_verified, InspectionResult.thresholds_calibrated, InspectionResult.processing_ms, InspectionResult.confidence_detail), `InspectionError` (data-model.md InspectionError.error_code; **no** `motor_command` field) and `CapacitorConfigView` (data-model.md CapacitorConfigView.pending). Enforce invariants 1–4 from data-model.md in a validator.
- [x] T011 [P] Implement `backend/app/core/image_input.py`: `ImageSource` protocol, `UploadSource`, and `validate_image(data, *, max_long_edge)` — read at most `max_upload_bytes + 1`, decode with Pillow by content (JPEG/PNG/WebP), pixel cap, minimum short side, EXIF orientation, RGB, downscale to `max_long_edge` (parameter, default 1600). No temp files; no bytes logged. Failures raise typed errors mapping to `INVALID_IMAGE` / `UNSUPPORTED_TYPE` / `FILE_TOO_LARGE`.
- [x] T012 [P] Unit tests for T011 in `backend/tests/unit/test_image_input.py` with fixtures generated in-test via Pillow: text renamed `.jpg`, truncated JPEG, GIF, oversize payload, over-pixel-cap image, tiny-but-valid image (accepted), EXIF-rotated image, valid PNG/WebP/JPEG.
- [x] T013 [P] Implement `backend/app/core/output_adapter.py`: `OutputAdapter` protocol and `SimulatedOutputAdapter` (maps `PASS→PROCEED`, anything else→`STOP`, `control_mode=SIMULATED`, performs **no** I/O) with unit tests in `backend/tests/unit/test_output_adapter.py`.
- [x] T014 Implement `backend/app/main.py` and `backend/app/api/health.py`: app factory; lifespan that loads each pipeline in its own try/except into a readiness registry (one pipeline failing must not stop startup); exception handlers producing the `InspectionError` envelope with codes/HTTP statuses from plan.md §Error Handling (incl. FastAPI validation errors → 422 `INVALID_REQUEST`); `GET /api/health`.
- [x] T015 [P] Frontend shared components in `frontend/src/components/`: `SimulationBanner`, `StatusBadge` (icon + text + colour, never colour alone), `ImageUpload`, `CommandPanel` (shows "Simulated command", never claims real motor action), `InspectionCard` (title, upload/preview, Analyse, loading, error slot, result slot); and typed `frontend/src/api/client.ts` matching [the OpenAPI contract](contracts/capacitor-inspection.openapi.yaml).

**Checkpoint**: `pytest backend/tests/unit/test_config.py backend/tests/unit/test_image_input.py backend/tests/unit/test_output_adapter.py` passes (run once, focused). Foundation ready.

---

## Phase 3: User Story 1 — Verify a capacitor's MFD rating (Priority: P1) 🎯 MVP

**Goal**: Upload a capacitor image → PASS / FAIL / UNCERTAIN with detected value, confidence, explanation and simulated command, using real OCR.

**Independent Test**: With the backend running, `backend/scripts/smoke_capacitor.py` (T032) posts the real AMCAP sample and gets `PASS` / `PROCEED` / `2.25 MFD`; model-marked tests give FAIL for "3 MFD" and UNCERTAIN for no-rating images.

### Tests for User Story 1 (write first; they must fail before implementation) ⚠️

- [x] T016 [P] [US1] Parser unit tests in `backend/tests/unit/test_parser.py` (plan §Testing Strategy rows): `2.25 MFD`, `2.25uF`, `2.25 µF`, `2.25MFD ±5%`, `2.25 MFD` followed by `+/- 5%` (must not be compound), unit on a separate line/box, `O`/`l` confusions, `30+5` and `30/5` compound, `225`, no unit, empty text, `440 VAC` ignored, and the user's sample label lines (`IS: 2993`, `50 Hz`, `-25/85/21`, `01.2027`, `CML :6300102616`) each yielding no value.
- [x] T017 [P] [US1] Decision unit tests in `backend/tests/unit/test_decision.py`: every row of the plan.md §Decision logic table, precedence between rows, exact-`Decimal` equality (`2.250 == 2.25`), values exactly at and either side of each threshold, near-miss (2.5, 2.35) vs plain mismatch (3), decimal-shift (225, 22.5, 0.225), `ocr_only` skipping row 2, and the `PASS ⇒ PROCEED only` invariant.
- [x] T018 [P] [US1] Contract tests in `backend/tests/contract/test_capacitor_outcomes.py` using test-only doubles in `backend/tests/fakes.py`: one request per outcome (PASS, FAIL, each UNCERTAIN reason), response keys/types validated against [the OpenAPI schema](contracts/capacitor-inspection.openapi.yaml), `motor_command` mapping, `control_mode == SIMULATED`, `capacitor_verified=false` in `ocr_only`, `thresholds_calibrated=false` with the shipped thresholds file.
- [x] T019 [P] [US1] **Real-model** tests in `backend/tests/integration/test_capacitor_models.py` (`model` marker) running the real engine: (a) the AMCAP sample → `PASS`, detected `2.25`; (b) images rendered in-test with Pillow containing "3 MFD" → `FAIL`, "2.25 MFD" → `PASS`, "2.5 MFD" → not `PASS`, "50 Hz 440 VAC" only → `UNCERTAIN`, blank image → `UNCERTAIN`; (c) the AMCAP sample rotated 90/180/270° and with moderate Gaussian blur → result recorded (PASS expected for rotation; blur may legitimately be UNCERTAIN) and **never** a wrong value reported as PASS. Skip with a clear reason if the OCR model is unavailable.

### Implementation for User Story 1

- [x] T020 [US1] Implement `backend/app/inspections/capacitor/parser.py` per research D5: normalisation, numeric-context confusion mapping, number-adjacent-to-unit matching across same-line/adjacent boxes, ignore-list (`V`, `VAC`, `VDC`, `HZ`, `%`, `±`, `+/-`, `°C`, bare numbers), `Decimal` values, `COMPOUND` detection; returns `MfdReading` list (data-model.md MfdReading.value, MfdReading.kind).
- [x] T021 [US1] Implement `backend/app/inspections/capacitor/decision.py`: pure `decide()` implementing plan.md §Decision logic rows 2–10 in order, `confidence = min(...)` per research D7 (data-model.md Decision.confidence, Decision.reason_code), and plain-language explanation text per reason code (naming detected vs expected for FAIL; "printed MFD not visible or readable from this camera view" for `SPEC_NOT_FOUND`).
- [x] T022 [P] [US1] Implement `backend/app/inspections/capacitor/locator.py`: `Locator` port, `FullFrameLocator` (`ocr_only`, `capacitor_verified=false`) and `YoloLocator` (single class; imports ultralytics **lazily**; missing weights or package → raises the pending error → 503). Weights path from settings.
- [x] T023 [P] [US1] Implement `backend/app/inspections/capacitor/ocr.py`: `OcrEngine` port, `PaddleOcrEngine` (CPU, model loaded once, text-line orientation on, document orientation/unwarp off; verify the PaddleOCR 3.x call signature and result fields against T006 output), plus ROI helpers (padded crop, upscale to short side ≥ 640 px, CLAHE on luminance, 90° rotations). Returns `OcrLine` (data-model.md OcrLine.score, OcrLine.rotation).
- [x] T024 [US1] Implement `backend/app/inspections/capacitor/engine.py`: `CapacitorEngine.inspect(ValidatedImage) -> Decision + Evidence` — locate → preprocess → OCR at 0° then 90/180/270° only if no sufficient parse, max 4 passes per candidate, soft time budget (`InspectionConfig.time_budget_s`), collect all readings across passes/candidates for conflict detection, call `decide()`. Must import nothing from FastAPI, upload handling or output adapters.
- [x] T025 [US1] Implement `backend/app/api/capacitor.py`: `POST /api/inspection/capacitor` as a sync handler (threadpool) under a per-pipeline lock — `UploadSource → validate_image(max_long_edge=1600) → engine → SimulatedOutputAdapter`, builds `CapacitorInspectionResult` (`INS-<UTC yyyymmddThhmmss>-<4 hex>` id, `processing_ms`, `thresholds_calibrated`, `capacitor_verified`); `GET /api/inspection/capacitor/config` returning `CapacitorConfigView`. Register in `main.py`; load thresholds + OCR engine in the lifespan with readiness/pending reporting.
- [x] T026 [P] [US1] Implement `frontend/src/hooks/useInspection.ts` (per-card state machine `idle → selected → analysing → result | error`; endpoint passed in; no shared/global store).
- [x] T027 [P] [US1] Implement `frontend/src/features/capacitor/CapacitorCard.tsx` on `InspectionCard`: expected MFD from the config endpoint, preview, Analyse, detected MFD or "not detected", confidence labelled "model score", status badge, explanation, "Simulated command: PROCEED/STOP", plus visible notices "Capacitor presence not verified" when `capacitor_verified=false` and "Thresholds not yet calibrated" when `thresholds_calibrated=false`.
- [x] T028 [US1] Implement `frontend/src/pages/Dashboard.tsx` and wire `App`: page-level `SimulationBanner`, responsive two-slot grid with `CapacitorCard` and a clearly labelled non-interactive "Packing box inspection — pending (Spec 002)" placeholder (never a mock result).
- [x] T029 [P] [US1] Frontend test `frontend/src/__tests__/CapacitorCard.test.tsx`: renders PASS/FAIL/UNCERTAIN with typed fixtures matching the contract, both notices, command text, and that no command is shown before a result (fixtures are test-only).
- [x] T030 [US1] Run the focused checks and fix until green: `pytest backend/tests/unit/test_parser.py backend/tests/unit/test_decision.py backend/tests/contract/test_capacitor_outcomes.py`, then `pytest -m model backend/tests/integration/test_capacitor_models.py`, then `npx vitest run src/__tests__/CapacitorCard.test.tsx` in `frontend/`. Record exact pass/fail/skip counts in the report; do not claim a skipped model test as passed.
- [x] T031 [US1] If T030(c)/(b) reveal parser or preprocessing misses on the real sample (e.g. the `2.25` and `MFD` split across boxes), fix them in `parser.py`/`ocr.py` and add a regression case to T016 or T019.
- [x] T032 [US1] Implement `backend/scripts/smoke_capacitor.py`: against a **running** backend, POST the AMCAP sample to `/api/inspection/capacitor`, assert HTTP 200, schema keys, `status == PASS`, `motor_command == PROCEED`, `detected_value == "2.25 MFD"`, `capacitor_verified == false`, and print `processing_ms`. Exit non-zero on any mismatch. This is the end-to-end, model-driven replacement for eyeballing the UI.

**Checkpoint**: US1 works end-to-end with real OCR; `smoke_capacitor.py` exits 0.

---

## Phase 4: User Story 2 — Re-run inspections independently (Priority: P2)

**Goal**: New image → new inspection, no refresh, no stale results, no cross-card effects.

**Independent Test**: Frontend tests below pass; backend double-submit test passes.

### Tests for User Story 2 ⚠️

- [x] T033 [P] [US2] Frontend tests in `frontend/src/__tests__/useInspection.test.tsx`: choosing a new file clears the previous result; Analyse is disabled while `analysing`; a second submission aborts the first; a stale response (older request id) is ignored; two `useInspection` instances (a test-only second card) never share state.
- [x] T034 [P] [US2] Backend test `backend/tests/contract/test_capacitor_concurrency.py`: two simultaneous POSTs with a slow test-double OCR both return valid, independent results (serialised by the lock) and the app stays responsive; `/api/health` answers during an inspection.

### Implementation for User Story 2

- [x] T035 [US2] Extend `frontend/src/hooks/useInspection.ts`: clear result on new file selection, `AbortController` for the in-flight request, request-id stale-response guard, revoke preview object URLs on replace/unmount.
- [x] T036 [US2] Update `frontend/src/features/capacitor/CapacitorCard.tsx` to disable Analyse while in flight, show the loading indicator, and offer "choose another image" at any state without a page refresh.
- [x] T037 [US2] Run focused: `npx vitest run src/__tests__/useInspection.test.tsx` and `pytest backend/tests/contract/test_capacitor_concurrency.py`; report counts honestly. Real cross-card isolation (with a live second card) is verified after Spec 002 exists — note as pending, not passed.

**Checkpoint**: US1 + US2 both hold.

---

## Phase 5: User Story 3 — Handle invalid input and failures clearly (Priority: P2)

**Goal**: Bad files or failures produce a clear in-card error, no motor command, and a usable page.

**Independent Test**: Error contract tests pass; the frontend shows the message and no command panel.

### Tests for User Story 3 ⚠️

- [x] T038 [P] [US3] Contract tests `backend/tests/contract/test_capacitor_errors.py`: text-as-`.jpg` → 400 `INVALID_IMAGE`; GIF → 415 `UNSUPPORTED_TYPE`; oversize → 413 `FILE_TOO_LARGE`; missing `image` field → 422 `INVALID_REQUEST`; engine raising an unexpected exception → 500 `INFERENCE_FAILED` with no stack trace in the body; `yolo` mode without weights → 503 `PIPELINE_PENDING` and `GET …/config` shows `pipeline_ready=false`, `pending=["capacitor_detector_weights"]`; **every** error body has `status == "ERROR"`, `control_mode == "SIMULATED"` and **no** `motor_command` key; a valid request immediately afterwards still succeeds.
- [x] T039 [P] [US3] Frontend tests `frontend/src/__tests__/CapacitorCardErrors.test.tsx`: `InspectionError` shows its message and **no** command panel; network failure shows a generic retryable message; client-side type/size pre-check blocks an obviously bad file with a message; "pending" state disables Analyse.

### Implementation for User Story 3

- [x] T040 [US3] Complete capacitor-specific error mapping in `backend/app/api/capacitor.py` and `main.py` handlers: pending → 503, validation errors → 400/413/415, unexpected exceptions → 500 `INFERENCE_FAILED` (details logged with inspection id, **not** returned, no image bytes logged).
- [x] T041 [US3] Implement client-side pre-check (allowed formats and max size from `GET …/config`), in-card error rendering, retry, and the pending-integration message in `CapacitorCard.tsx` / `client.ts`.
- [x] T042 [US3] Run focused: `pytest backend/tests/contract/test_capacitor_errors.py` and `npx vitest run src/__tests__/CapacitorCardErrors.test.tsx`; report counts honestly. Scenario 8 of quickstart (stop backend mid-use, restart, retry) is **MANUAL**.

**Checkpoint**: All three stories functional.

---

## Phase 6: Calibration (cross-cutting; evidence for SC-002 / SC-003, plan §Calibration)

**Purpose**: Make thresholds *measurable* from labelled samples. With one sample the correct result is "not calibrated".

- [x] T043 [P] Implement `backend/calibration/calibrate.py`: labels loader (`file,truth,tags`), seeded stratified tuning/held-out split, run the real pipeline at loosest thresholds recording raw scores and parsed values, threshold sweep selecting **zero false PASS** on tuning then maximum PASS recall, held-out verification, rule-of-three 95% bound, report written to `backend/calibration/reports/`. It may write `calibrated: true` (with all of data-model.md Thresholds.calibration fields) **only if** held-out false PASS is 0 **and** the sample counts meet a configurable minimum (default: 30 negatives, 30 true-2.25, per plan guideline); otherwise it writes the report and leaves `calibrated: false`.
- [x] T044 [P] Unit tests `backend/tests/unit/test_calibrate.py` on synthetic score tables (test inputs): picks thresholds with zero false PASS; refuses `calibrated: true` below the minimum counts; refuses when a held-out false PASS exists; split is reproducible with a seed and keeps tags balanced.
- [x] T045 Run `calibrate.py` on the current sample set (the single AMCAP image). Expected and acceptable outcome: report states insufficient samples and `calibrated` stays `false`. Do **not** edit thresholds by hand to look validated.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [x] T046 [P] Architecture-boundary test `backend/tests/unit/test_architecture.py`: importing `app.inspections.capacitor.engine` pulls in no `fastapi`, upload-handling or output-adapter modules (FR-014).
- [x] T047 [P] Logging test (`caplog`) in `backend/tests/unit/test_logging.py`: an inspection logs id, status, reason code and timings only — never image bytes or filenames' contents.
- [x] T048 (verified by 413 + envelope for Content-Length and chunked bodies; a direct 'bytes buffered' assertion was not written) [P] Upload-limit test in `backend/tests/contract/test_capacitor_errors.py` (extend T038): a body larger than the limit is rejected without being fully buffered/decoded.
- [x] T049 Measure latency on this machine: run `smoke_capacitor.py` repeatedly (cold start + at least 10 warm runs), record min/median/max `processing_ms`, and replace "Unmeasured" in plan.md §Technical Context (Performance Goals) with the measured numbers; state whether SC-001 (≤ 10 s) is met.
- [x] T050 Finalise [quickstart.md](quickstart.md): replace indicative commands with the real ones, and append a "Validation results" table listing each scenario 1–15 as **automated pass / automated fail / MANUAL not run / not applicable**, with dates. Scenarios that need a real detector (1 in `yolo` mode, 5, 6 in `yolo` mode) are marked pending U1; nothing is marked passed without an executed check.
- [x] T051 Update plan.md Unresolved Dependencies: U3 → resolved/failed with evidence from T006; leave U1/U2 open; add the measured latency; correct any plan statement the implementation disproved.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (1)** → **Foundational (2)** → user stories → **Calibration (6)** and **Polish (7)**.
- T006 (runtime gate) blocks T023 and everything that needs OCR; if it forces RapidOCR, only T002/T023 change.
- Phase 6 needs US1 complete (real pipeline) and T005's sample.
- Polish T049–T051 need US1–US3 and a running backend.

### User Story Dependencies

- **US1 (P1)**: starts after Phase 2; no dependency on other stories.
- **US2 (P2)**: starts after Phase 2; extends files created in US1 (`useInspection.ts`, `CapacitorCard.tsx`) — do after US1 to avoid same-file conflicts.
- **US3 (P2)**: starts after Phase 2; extends `api/capacitor.py` and `CapacitorCard.tsx` — do after US1.

### Within Each Story

- Tests first and failing → parser/decision (pure) → locator/OCR (ports) → engine → API → frontend → focused run.
- Same-file tasks are sequential: `api/capacitor.py` (T025 → T040), `CapacitorCard.tsx` (T027 → T036 → T041), `useInspection.ts` (T026 → T035), `main.py` (T014 → T025 → T040).

### Parallel Opportunities

- Setup: T003, T004 together.
- Foundational: T007, T009, T010, T011, T012, T013, T015 touch different files.
- US1 tests T016–T019 together; then T020/T021 (pure) in parallel with T022/T023 (ports); frontend T026/T027/T029 parallel to backend work after T010.
- US2: T033 ‖ T034. US3: T038 ‖ T039.
- Phase 6: T043 ‖ T044. Polish: T046 ‖ T047 ‖ T048.

```bash
# Example: US1 tests together
Task: "Parser unit tests in backend/tests/unit/test_parser.py"
Task: "Decision unit tests in backend/tests/unit/test_decision.py"
Task: "Contract tests in backend/tests/contract/test_capacitor_outcomes.py"
Task: "Real-model tests in backend/tests/integration/test_capacitor_models.py"
```

---

## Implementation Strategy

### MVP First (User Story 1)

1. Phase 1 (incl. the T006 runtime gate) → Phase 2.
2. Phase 3 (US1). **Stop and validate** with `smoke_capacitor.py` and the `model` tests — not by eye.
3. Demo-able: card reads the real AMCAP capacitor and returns PASS/PROCEED with the "capacitor presence not verified" and "thresholds not yet calibrated" notices.

### Incremental Delivery

US1 → US2 (repeat use) → US3 (robust errors) → Calibration report → Polish/measurements.

### Honest status rules

- "Tests pass" is stated only with the executed command and counts; `skipped` is reported as skipped.
- Accuracy claims (SC-002/SC-003) are made only from a calibration report with enough samples; until then thresholds remain `calibrated: false`.
- Open: **U1** capacitor-detector weights (`yolo` mode), **U2** a real labelled sample set, **U5** AGPL review before any production use of YOLO.

## Notes

- [P] = different files, no dependency on an incomplete task.
- No commits, pushes or deployments without authorisation (CLAUDE.md §7); the project is not a git repository.
- Spec 002 is not touched; `core/` is written generically so it can reuse it.
