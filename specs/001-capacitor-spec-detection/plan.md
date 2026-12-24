# Implementation Plan: Capacitor Specification Detection

**Branch**: `001-capacitor-spec-detection` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-capacitor-spec-detection/spec.md`

## Summary

Upload one capacitor image → validate → locate the capacitor (YOLO) → read printed text (PaddleOCR) → deterministically parse the MFD value → apply ordered rules against the expected 2.25 MFD → return PASS / FAIL / UNCERTAIN with a simulated PROCEED / STOP. Uses a single frame from a single camera view: if the MFD isn't visible and readable in that frame, the result is UNCERTAIN / STOP. Confidence thresholds are configuration, ship **uncalibrated and labelled as such**, and are set from labelled sample images by a calibration script. Rationale and alternatives: [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.12 (backend venv; PaddlePaddle has no 3.14 wheel — verified); TypeScript 5 / Node (frontend)

**Primary Dependencies**: Backend: FastAPI, uvicorn, python-multipart, pydantic v2, Pillow, NumPy, opencv-python-headless, paddlepaddle (CPU) + paddleocr 3.x, ultralytics (YOLO). Frontend: React, Vite, Tailwind CSS. Exact pins are fixed at implementation after a successful install.

**Storage**: None. Images are processed in memory and not retained. Config/threshold files only.

**Testing**: pytest (+ httpx TestClient); Vitest + Testing Library

**Target Platform**: Local Windows machine, CPU inference (GTX 1650 4 GB present but not relied on)

**Project Type**: web application (backend + frontend)

**Performance Goals**: Result visible ≤ 10 s after clicking Analyse (SC-001). **Measured 2026-12-22** (CPU-only Windows laptop, PP-OCRv6 small models, 1 sample image, backend already running): cold first request 7.1 s; 11 warm requests `processing_ms` min 6.2 s / median 7.6 s / max 8.6 s. **SC-001 (≤ 10 s) is met for the common case where the first OCR pass plus zoom confirmation succeeds.** Cases needing rotation retries use the extra budget and can exceed 10 s (up to the 30 s budget); that tail is not yet measured on varied images (U2).

**Constraints**: No camera, PLC or motor I/O. No fabricated results; missing models → `PIPELINE_PENDING`. Single frame, single view. Max 4 OCR passes per candidate, soft time budget (30 s default `time_budget_s`, so rotation retries can run; see research D17).

**Scale/Scope**: One user, one image at a time; one card of two on the shared page.

## Constitution Check

`.specify/memory/constitution.md` is still the **unfilled template**, so there are no ratified principles to gate against. Nothing is silently waived. Checked instead against the governing documents named in CLAUDE.md §1:

| Source | Check | Result |
|---|---|---|
| CLAUDE.md §4 | Deterministic code for business rules; no unnecessary LLM calls | Pass — parser + `decide()` are pure code |
| CLAUDE.md §4 | No mocked functionality presented as real | Pass — fakes exist only under `tests/`; missing models → `PIPELINE_PENDING` |
| CLAUDE.md §4 | Simple, no unnecessary abstractions | Pass with note — 3 ports (`Locator`, `OcrEngine`, `OutputAdapter`) each map to a PRD §7 requirement or a verified risk (Paddle wheel gap) |
| CLAUDE.md §7 | No secrets; validate input; no commit/push/deploy | Pass — none needed; decode-based upload validation |
| PRD §7 / §8 | Input / Engine / Output separation; uncertain never PASS | Pass — see Architecture |
| PRD §10 | No camera/PLC/motor | Pass |
| Spec FR-011 | Pending integration reported, not faked | Pass — `503 PIPELINE_PENDING` |

Post-design re-check: unchanged. **Recommendation**: ratify the constitution (`/speckit-constitution`) before Spec 002 planning.

## Architecture

```text
 ImageSource (port)          CapacitorEngine (pure)                      OutputAdapter (port)
 ┌────────────────┐   ┌────────────────────────────────────────┐   ┌──────────────────────────┐
 │ UploadSource   │──▶│ validate → locate → preprocess → OCR   │──▶│ SimulatedOutputAdapter   │
 │ (POC)          │   │ → parse → decide()                      │   │ (POC: returns command,   │
 │ CameraSource   │   │ returns InspectionOutcome (no command   │   │  no I/O)                 │
 │ (future)       │   │ delivery, no HTTP, no UI)               │   │ PlcOutputAdapter(future) │
 └────────────────┘   └────────────────────────────────────────┘   └──────────────────────────┘
```

- `CapacitorEngine` depends only on `ImageFrame` bytes + config. It imports nothing from FastAPI, upload handling or output adapters (FR-014).
- The API layer wires `UploadSource → engine → OutputAdapter` and serialises the result. Swapping to live camera/PLC means adding a new `ImageSource`/`OutputAdapter`; engine and rules are untouched.
- `core/` holds only generic pieces (result envelope, config loader, image validation, output adapter protocol) so a second inspection package can reuse them. Capacitor logic lives under `inspections/capacitor/` and nothing in it is shared with any other inspection.

### Pipeline and data flow

1. **Validate** (`core/image_input.py`): size ≤ limit; decode with Pillow (format ∈ JPEG/PNG/WebP by content, not name); pixel cap; min short side; apply EXIF orientation; convert to RGB; downscale long edge to 1280 px for the first OCR pass; an original-resolution copy (long edge ≤ 3200 px) is kept for the zoom re-read. Failure → `InspectionError` (no command).
2. **Locate** (`Locator`): `ocr_only` (POC default until weights exist) → one full-frame candidate, `capacitor_verified=false`. `yolo` (default once weights exist) → list of `CapacitorCandidate(box, score)` above `locator_min_confidence`; none → `NO_CAPACITOR`. Mode `yolo` with weights missing → `PIPELINE_PENDING`.
3. **Preprocess ROI**: crop with padding; upscale so the crop's short side ≥ 640 px; CLAHE on luminance; no binarisation by default (hurts curved print).
4. **OCR** (`OcrEngine`): PaddleOCR det+rec with text-line orientation. Pass at 0°; if no MFD parsed, 90°, 180°, 270° (stop at first sufficient parse or at the time budget). Returns lines `(text, score, polygon)`. **Zoom re-read** (implemented, not in the original plan): the first-pass text region is re-cropped from the original-resolution image, scaled to ≈ 64 px text height, and read again in the crop orientations; a reading counts as *verified* only if the zoom read confirms the same value. Unverified → `UNCERTAIN`/`LOW_CONFIDENCE`; a different value → `CONFLICTING_READINGS`. Reason: raw OCR line scores were unstable across resampling (0.90–1.00 on one image).
5. **Parse** (`parser.py`): per [research D5](research.md) → `MfdReading(value: Decimal, kind, score, raw_text)`; also emits conflicts (multiple distinct values / `COMPOUND`).
6. **Decide** (`decision.py`, pure): rules below → `Decision(status, reason_code, detected_value, confidence)`.
7. **Command** (`OutputAdapter`): `PASS → PROCEED`; everything else → `STOP`; `control_mode = SIMULATED`. Errors produce no command.

### Decision logic (ordered; first match wins)

| # | Condition | Status | `reason_code` |
|---|---|---|---|
| 1 | Pipeline unavailable / invalid file | *Error (no command)* | `PIPELINE_PENDING` / `INVALID_IMAGE` … |
| 2 | Mode `yolo` and no candidate ≥ `locator_min_confidence` | UNCERTAIN | `NO_CAPACITOR` |
| 3 | Time budget exhausted before any sufficient parse | UNCERTAIN | `TIME_BUDGET_EXCEEDED` |
| 4 | No MFD value parsed in any pass/candidate | UNCERTAIN | `SPEC_NOT_FOUND` |
| 5 | More than one distinct value, or a compound rating | UNCERTAIN | `CONFLICTING_READINGS` |
| 6 | `confidence` < `ocr_min_confidence` | UNCERTAIN | `LOW_CONFIDENCE` |
| 7 | Same digits as expected but different decimal position (225, 22.5, 0.225) | UNCERTAIN | `AMBIGUOUS_READING` |
| 8 | Value ≠ expected, one edit from expected (e.g. 2.5, 2.35) and `confidence` < `near_miss_min_confidence` | UNCERTAIN | `AMBIGUOUS_READING` |
| 9 | Value ≠ expected | FAIL | `MISMATCH` |
| 10 | Value == expected (exact `Decimal` equality) | PASS | `MATCH` |

Voltage (440 VAC) and tolerance are parsed only to be ignored (FR-015). In `ocr_only` mode row 2 is skipped, and every result carries `capacitor_verified=false`.

### Confidence and thresholds

- `confidence = min(locator_score, OCR score of matched value/unit lines)` — a raw model score, **not a calibrated probability** (research D7).
- Config file `backend/config/capacitor.thresholds.json`: `locator_min_confidence`, `ocr_min_confidence`, `near_miss_min_confidence`, plus `calibrated` (bool) and `calibration` metadata. Overridable by environment variable for experiments.
- Shipped values are **provisional development placeholders chosen to be conservative; they carry no validation claim.** The file ships with `"calibrated": false`; every API response includes `thresholds_calibrated` and the UI shows "Thresholds not yet calibrated" until the file says otherwise.
- Expected value (`2.25`) lives in the same config area (FR-004).

### Calibration (sample-image procedure)

Prerequisite: a labelled sample set that does not exist yet (U2).

1. **Collect** real images from the intended camera/lighting. Label in `backend/calibration/labels.csv`: `file, truth, tags` where `truth` ∈ `2.25` | other value (e.g. `3`) | `unreadable` | `no_capacitor`; `tags` ∈ clean, glare, blur, rotated, low-res, occluded, dual-rating, other.
2. **Cover**: for each of the four truth groups, include the difficult tags, not only clean shots. Guideline (not a requirement): ≥ 30 non-2.25 / unreadable / no-capacitor images and ≥ 30 true 2.25 images; zero false passes in N negatives only bounds the false-pass rate to ≈ 3/N at 95% (30 → ≤ 10%).
3. **Split** deterministically (seeded, stratified): ~70% tuning, ~30% held-out. Images used to train the YOLO detector (U1) are excluded from both.
4. **Run** `calibrate.py`: executes the pipeline with thresholds at their loosest, records raw scores and parsed values per image, then sweeps thresholds on the tuning split.
5. **Select** the thresholds that give **zero false PASS** on the tuning split, then maximise PASS recall among those. `near_miss_min_confidence` ≥ `ocr_min_confidence`.
6. **Verify** on the held-out split; report false PASS (must be 0), false FAIL, PASS recall, UNCERTAIN rate by tag, and the 95% bound on false-pass rate.
7. **Write** `capacitor.thresholds.json` with `calibrated: true` and metadata (date, sample counts, sample-set hash, library/model versions, mode). If held-out has any false PASS, thresholds stay `calibrated: false`.
8. **Re-calibrate** whenever the camera, lighting, OCR/detector model or capacitor print changes.

## Project Structure

### Documentation (this feature)

```text
specs/001-capacitor-spec-detection/
├── spec.md
├── plan.md              # this file
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── capacitor-inspection.openapi.yaml
├── checklists/requirements.md
└── tasks.md             # created later by /speckit-tasks
```

### Source Code (repository root)

```text
backend/
├── requirements.txt
├── config/
│   └── capacitor.thresholds.json        # provisional, calibrated:false
├── app/
│   ├── main.py                          # app, lifespan model load, router wiring
│   ├── core/
│   │   ├── config.py                    # settings + thresholds loader
│   │   ├── schemas.py                   # InspectionResult / InspectionError envelopes
│   │   ├── image_input.py               # ImageSource port, UploadSource, validation
│   │   └── output_adapter.py            # OutputAdapter port, SimulatedOutputAdapter
│   ├── api/
│   │   ├── capacitor.py                 # POST /inspection/capacitor, GET .../config
│   │   └── health.py
│   └── inspections/capacitor/
│       ├── engine.py                    # CapacitorEngine (orchestrates stages)
│       ├── locator.py                   # Locator port, YoloLocator, FullFrameLocator
│       ├── ocr.py                       # OcrEngine port, PaddleOcrEngine
│       ├── parser.py                    # text → MfdReading(s)
│       └── decision.py                  # decide(): pure rules
├── calibration/
│   ├── calibrate.py
│   ├── labels.csv                       # user-supplied
│   └── samples/                         # user-supplied images
└── tests/
    ├── unit/                            # parser, decision
    ├── contract/                        # API with test-only fakes
    └── integration/                     # real models, marker `model`
frontend/
├── package.json
└── src/
    ├── pages/Dashboard.tsx              # banner + card grid
    ├── components/                      # SimulationBanner, InspectionCard, ImageUpload,
    │                                    # StatusBadge, CommandPanel
    ├── features/capacitor/CapacitorCard.tsx
    ├── hooks/useInspection.ts           # per-card state machine, abort/stale guard
    ├── api/client.ts
    └── __tests__/
```

**Structure Decision**: Web application (`backend/` + `frontend/`) per PRD §5. Source changes are limited to what Spec 001 needs; generic modules sit in `core/` and `components/` so Spec 002 can add `inspections/box_count/` and a second card without editing Spec 001 files. The unused second-card slot renders a labelled "pending" placeholder, never a result.

## Error Handling

| Situation | HTTP | `error_code` / outcome |
|---|---|---|
| Not an image / corrupt / undecodable | 400 | `INVALID_IMAGE` |
| Type not JPEG/PNG/WebP | 415 | `UNSUPPORTED_TYPE` |
| > size limit | 413 | `FILE_TOO_LARGE` |
| Missing `image` field | 422 | `INVALID_REQUEST` |
| Models/weights not available | 503 | `PIPELINE_PENDING` |
| Unexpected inference exception | 500 | `INFERENCE_FAILED` (details logged, not returned) |
| Valid image, nothing readable / no capacitor | 200 | UNCERTAIN + reason code |

Errors carry `status: "ERROR"`, a human message, and **no** `motor_command`. The UI shows the message in the card only; the other card is unaffected and the page stays usable; a retry is always possible.

## Frontend behaviour (Capacitor card)

States: `idle → selected → analysing → result | error → selected`. Selecting a new file clears the previous result (US2). Analyse is disabled while `analysing`; a new request aborts the previous one and stale responses are ignored. Client-side type/size check is convenience only; the backend is authoritative. Card shows image, expected MFD, detected MFD or "not detected", confidence (labelled "model score"), explanation, status badge (icon + text + colour), and "Simulated command: PROCEED/STOP". POC / Simulation Mode banner is page-level and repeated in each command panel.

## Testing Strategy

| Layer | What | Models needed |
|---|---|---|
| Unit — `decision` | Every row of the decision table; boundary values at each threshold; Decimal equality; ordering/precedence | No |
| Unit — `parser` | `2.25 MFD`, `2.25uF`, `2.25 µF`, `2.25MFD ±5%`, `2.25 MFD` followed by `+/- 5%` (not compound), `440 VAC` ignored, the user's sample label lines (`IS: 2993`, `50 Hz`, `-25/85/21`, `01.2027`, `CML :6300102616` — none may yield a value), unit on separate line, `O`/`l` confusions, `30+5` compound, `225`, no unit, empty text | No |
| Contract/API | Valid upload per outcome (using test-only fake locator/OCR), invalid/oversized/unsupported/corrupt files, error envelope has no command, response shape vs OpenAPI, `PIPELINE_PENDING` when weights absent, concurrent double-submit | No |
| Integration (`model` marker) | Real PaddleOCR on sample images; real YOLO once weights exist; skipped and reported as skipped otherwise | Yes |
| Calibration | `calibrate.py` on sample set; output report is the evidence for thresholds | Yes |
| Frontend | Card states, new-file clears result, stale response ignored, error shown without crash, card isolation (action in one card leaves the other unchanged) | No |
| Manual | [quickstart.md](quickstart.md) scenarios against the spec's acceptance scenarios | Yes |

Fakes are test doubles only; passing contract tests prove wiring and rules, **not** recognition accuracy. Accuracy claims require the calibration report.

## Unresolved Dependencies

| ID | Dependency | Status | Blocks |
|---|---|---|---|
| U1 | Capacitor detector weights (single-class YOLO). None known to exist; needs annotated images + fine-tune or a supplied model | **Open** (no longer blocks the POC — see U4) | `yolo` mode; capacitor-presence verification; `NO_CAPACITOR` detection |
| U2 | Labelled sample images from the real camera/lighting | **Open** (none in repo) | Calibration, accuracy claims, SC-002/003 |
| U3 | PaddlePaddle/PaddleOCR actually running on this Windows + Python 3.12 venv | **Resolved 2026-12-22**: runs on CPU after `enable_mkldnn=False` (PaddlePaddle 3.3.1 oneDNN/PIR bug otherwise). `scripts/check_ocr_runtime.py` PASS; real model tests 13/13 pass; backend smoke 12/12. Medium models were 30–35 s/pass, so `PP-OCRv6_small_*` is the default (research D17) | — |
| U4 | Allow `ocr_only` mode (PASS flagged `capacitor_verified=false`) before U1 is closed | **Resolved 2026-12-22**: user said not to block on weights. `ocr_only` is the POC default; `yolo` becomes default when weights exist. Spec waiver recorded in spec.md Assumptions. (This plan reads "weight" as detector model weights.) | — |
| U5 | Ultralytics AGPL-3.0 licensing for production | To verify before production | Production only |
| U6 | Real print conventions on the target capacitor | **Partly known**: one user sample, `2.25 MFD` / `+/- 5%` / `440 VAC` on the curved side, grey print on white. More samples still needed | Parser tuning |
| U7 | Constitution unratified | Open | Formal gate for Spec 002 |

## Complexity Tracking

No constitution violations. The three ports (`Locator`, `OcrEngine`, `OutputAdapter`) are the only abstractions added; each is justified in the Constitution Check.
