# Research: Capacitor Specification Detection

**Date**: 2026-12-22 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

All Technical Context unknowns are resolved below. Items that cannot be resolved without external input are listed in plan.md → *Unresolved Dependencies*; none are hidden behind a made-up value.

## Verified environment facts (checked 2026-12-22)

| Fact | Evidence | Consequence |
|---|---|---|
| Default `python` is 3.14.3; 3.12 and 3.13 are also installed (`py -0p`) | shell | ML stack uses a dedicated 3.12 venv |
| `paddlepaddle` has **no matching distribution on 3.14**; resolves on 3.12 and 3.13 (3.3.1) | `pip install --dry-run` | Python 3.14 is unusable for the PRD's OCR choice |
| `paddleocr` 3.8.0, `ultralytics` 8.4.253, `onnxruntime` 1.32.0 resolve on 3.12 | `pip install --dry-run` | Installable; **runtime on this Windows machine is unverified** (dry-run only) |
| GPU: GTX 1650, 4 GB, driver reports CUDA 12.0 | `nvidia-smi` | Plan assumes CPU inference; GPU is an optional later optimisation |
| Installed globally: fastapi 0.163, pydantic 2.14, uvicorn 0.54 | `pip list` | Reused via the venv requirements |
| No sample images, no model weights, no `backend/` or `frontend/` exist yet | file inventory | Calibration and the capacitor detector depend on user-supplied data |

## Decisions

### D1 — Stack: FastAPI backend + React/TypeScript/Tailwind frontend
- **Decision**: As in PRD §5. Backend in a Python 3.12 venv; frontend built with Vite.
- **Rationale**: Approved PRD decision; no conflict found. Python 3.12 is forced by the PaddlePaddle wheel gap.
- **Alternatives**: Python 3.14 global env (rejected: no Paddle wheel). RapidOCR/ONNX instead of Paddle (viable fallback if Paddle fails to run on this Windows machine, see D4; not the default because the PRD names PaddleOCR).

### D2 — Three-layer separation (PRD §7)
- **Decision**: `ImageSource` (upload now) → `CapacitorEngine` (pure: bytes in, `InspectionOutcome` out) → `OutputAdapter` (`SimulatedOutputAdapter` now). The engine imports nothing from FastAPI, uploads or output code. Business rules live in a pure `decide()` function.
- **Rationale**: Satisfies FR-008, FR-014 and PRD §7; makes the rules unit-testable with no models loaded.
- **Alternatives**: Logic inside route handlers (rejected: violates FR-014).

### D3 — Capacitor localisation: YOLO detector with custom weights, gated
- **Decision**: A `CapacitorLocator` port with two implementations:
  - `yolo`: a YOLO detector with a single class `capacitor`. **No pretrained capacitor weights are known to exist**; stock COCO YOLO has no capacitor class and must not be used as a stand-in. Weights must be trained or supplied (dependency U1). **Becomes the default once weights exist.**
  - `ocr_only` (**POC default until weights exist — user decision 2026-12-22, "no need to worry about weights"**): skips localisation, runs real OCR on the full frame. Responses always carry `capacitor_verified: false` and the UI always shows a visible notice. This is a documented waiver of the spec's locating step (spec Assumptions), not a silent one. Known consequence: an image of a datasheet/screen that prints "2.25 MFD" can PASS in this mode; the flag and notice are the mitigation.
  - If mode is `yolo` and weights are missing, the API returns `503 PIPELINE_PENDING` — the integration is reported as pending, never faked (FR-011).
- **Rationale**: Without localisation, any image containing the text "2.25 MFD" (a datasheet, a screen) could PASS. Localisation also supplies the crop that makes OCR more accurate and supplies the "no capacitor" signal.
- **Alternatives**: OCR-only as the long-term default (originally rejected: unverifiable PASS; **accepted for the POC only** by user decision, with the flag/notice mitigation above). Classical contour/colour heuristics for localisation (rejected: brittle across capacitor colours/backgrounds, and would be an unvalidated invented detector). **Licensing note**: Ultralytics YOLO is understood to be AGPL-3.0 (commercial licence otherwise); fine for the POC, needs legal review before production. An Apache/MIT-licensed detector can replace it behind the same port.

### D4 — OCR: PaddleOCR (detection + recognition, text-line orientation on)
- **Decision**: PaddleOCR 3.x, CPU, models loaded once at startup. Document-level orientation/unwarping disabled (irrelevant to cylindrical bodies). Initialised through an `OcrEngine` port; the same port allows swapping to RapidOCR without touching parsing or decision code.
- **Rationale**: PRD-mandated; returns per-line text and recognition score, which feed confidence. Text on cylindrical bodies is curved and arbitrarily rotated, so the pipeline retries at 0/90/180/270° (D6).
- **Caveat**: The PaddleOCR 3.x call signature and result fields (`rec_texts`, `rec_scores`, `rec_polys`) are recalled from its docs, not exercised here; verify at implementation.
- **Alternatives**: Tesseract (not installed, weaker on curved/low-contrast print), EasyOCR (heavier, no advantage).

### D5 — Deterministic parsing of the MFD value
- **Decision**: Pure code, no LLM. Steps: Unicode-normalise (`µ`, `μ`), uppercase, map numeric-context confusions (`O→0`, `I/l→1`, `,→.`), then match a number adjacent to a capacitance unit (`MFD`, `MF`, `UF`, `µF`). Number and unit may be in the same line or adjacent boxes. Values are `Decimal`. Numbers tied to `V`, `VAC`, `VDC`, `HZ`, `%`, `±`, `+/-`, `°C` are ignored, as are numbers with no adjacent capacitance unit (on the user's sample: `IS: 2993`, `-25/85/21`, the `01.2027` date, the long reference number). `+/- 5%` must never be read as a compound rating. A compound rating (`30+5`, `30/5`) is a `COMPOUND` reading.
- **Rationale**: Spec edge cases; PRD §4 and CLAUDE.md §4 (deterministic code for business rules).
- **Alternatives**: Ask a VLM to read the label (rejected: non-deterministic, harder to calibrate, contradicts the OCR/YOLO architecture).

### D6 — Single-camera, single-view policy
- **Decision**: One frame in, one decision out. No attempt to rotate the physical part or combine views. The pipeline may rotate the *image* (0/90/180/270°) because the capacitor can lie at any angle in the frame. If no MFD is parsed in any pass → `UNCERTAIN / SPEC_NOT_FOUND` with the explanation "printed MFD not visible or readable from this camera view".
- **Rationale**: User constraint; spec FR-007.
- **Bounded cost**: max 4 OCR passes per candidate and a soft time budget (provisional 8 s; ties to SC-001's 10 s). Rotation retries stop once a parse with sufficient confidence is found, or the budget is exhausted (→ `TIME_BUDGET_EXCEEDED`, UNCERTAIN).

### D7 — Confidence definition
- **Decision**: `confidence = min(locator_score, ocr_score_of_the_matched_value_and_unit_lines)`; in `ocr_only` mode just the OCR score. It is a **raw model score, not a calibrated probability**, and the API/UI label it so. Per-component scores are returned in `confidence_detail`.
- **Rationale**: min() is conservative: any weak stage lowers the whole. PaddleOCR exposes only a line-level score, so per-character confidence is not available.
- **Alternatives**: Product or mean of scores (rejected: hides one weak stage).

### D8 — Decision rules and thresholds
- **Decision**: Ordered rule table in plan.md §Decision Logic. Three configurable thresholds, none validated:
  - `locator_min_confidence`
  - `ocr_min_confidence`
  - `near_miss_min_confidence` (stricter; applied before returning FAIL on a value one edit away from the expected one, e.g. 2.5 or 2.35 vs 2.25)
  - A reading with the same digits as the expected value but a different decimal position (225, 22.5, 0.225) is always UNCERTAIN (`AMBIGUOUS_READING`), because a dropped or shifted decimal point is a likely OCR error.
- **Provisional defaults**: shipped in `backend/config/capacitor.thresholds.json` with `"calibrated": false`. They are conservative development placeholders, **not validated**. While uncalibrated, every response carries `thresholds_calibrated: false` and the UI shows "Thresholds not yet calibrated".
- **Rationale**: Spec FR-005–007, SC-003; user instruction not to invent validated thresholds.

### D9 — Calibration with sample images
- **Decision**: Offline script `backend/calibration/calibrate.py` (see plan.md §Calibration). Safety-critical metric is **false PASS count** (a non-2.25 or unreadable sample reported PASS), which must be 0 on the held-out set.
- **Statistical honesty**: with N held-out negatives and zero false passes, the 95% upper bound on false-pass rate is about 3/N (rule of three). 30 negatives → ≤10%. The spec's SC-003 target of 0% can be *measured* but never *proven* with a sample; the report states the bound.
- **Leakage rule**: images used to train the detector (U1) must not be in the calibration/held-out sets.

### D10 — API shape
- **Decision**: `POST /api/inspection/capacitor` (multipart `image`) returning the PRD §6 contract plus additive fields; `GET /api/inspection/capacitor/config`; `GET /api/health`. FAIL and UNCERTAIN are `200` (valid inspection outcomes). Errors use 4xx/5xx with a distinct `ERROR` envelope and **no** `motor_command` (PRD §3 "Image invalid → Inspection Error, no command"). `GET /api/inspection/history` is not part of this feature (spec assumption).
- **Rationale**: Frontend distinguishes outcome from failure by status class; contract extends, never breaks, PRD §6.

### D11 — Upload validation
- **Decision**: Accept JPEG, PNG, WebP. Verify by decoding (magic bytes + Pillow), not by filename or declared content type. Default limits (configurable, provisional): 10 MB, 40 megapixels (decompression-bomb guard), minimum 64 px on the short side. Apply EXIF orientation. Downscale the long edge to 1600 px before inference (original aspect ratio kept). The image is processed in memory and never written to disk.
- **Rationale**: Spec FR-002; security rules in CLAUDE.md §7. Tiny-but-valid images are not errors: low resolution leads to low confidence → UNCERTAIN.

### D12 — Concurrency and duplicate submissions
- **Decision**: Models load once in app lifespan. Inference runs in the threadpool under a single lock (Paddle/YOLO thread-safety not assumed). The frontend disables Analyse while in flight, aborts a superseded request, and ignores any response whose request id is stale.
- **Rationale**: Spec edge case "double-clicking Analyse".

### D13 — Persistence and privacy
- **Decision**: No database, no image retention, no logging of image bytes. Logs contain inspection id, status, reason code, timings only. Inspection ids are `INS-<UTC timestamp>-<4 random hex>`; sequential ids would need storage and are not required (history is out of scope).

### D14 — Frontend structure for two independent cards
- **Decision**: Generic `InspectionCard` shell (title, image upload/preview, Analyse button, status badge, explanation, command panel, loading, error) driven by a per-card `useInspection(endpoint)` hook. State is held per card instance; no shared store. Spec 001 delivers the page shell, the shared components and the Capacitor card; the second slot shows a labelled "Pending — Spec 002" placeholder, not a mock result.
- **Rationale**: Spec FR-013 and PRD "keep results independent"; lets Spec 002 add a card without editing the Capacitor card.
- **Accessibility**: Status is conveyed by icon + text + colour, never colour alone.

### D15 — Testing strategy
- **Decision**: Pytest layers. (1) Unit: parser and `decide()` table-driven from the spec's rules and edge cases — no models. (2) Contract/API: FastAPI TestClient with *test-only* fake `Locator`/`OcrEngine` implementations, to exercise validation, error envelope, command mapping and contract shape; fakes live under `tests/` and are never wired into the runtime. (3) Model integration on real sample images, marked `model`, skipped (and reported as skipped, not passed) when weights/samples are absent. Frontend: Vitest + Testing Library for states, per-card isolation, stale-response handling. Per CLAUDE.md §6, no suite is run automatically.

### D16 — Cost and licensing: free, local, open-source only (user requirement, 2026-12-22)
- **Decision**: No paid API, cloud service or API key anywhere. All inference runs locally on CPU. Default install = PaddleOCR + PaddlePaddle + OpenCV + Pillow + FastAPI + React/Vite/Tailwind. Ultralytics/torch live in an **optional** `requirements-yolo.txt` used only by `yolo` mode, so the default POC install carries no AGPL component.
- **Licences (from my knowledge of the projects; confirm against the installed packages' metadata before production)**: PaddleOCR and PaddlePaddle — Apache-2.0; OpenCV — Apache-2.0; FastAPI, React, Vite, Tailwind — MIT; PyTorch — BSD-style; **Ultralytics YOLO — AGPL-3.0** (free for open-source use, commercial/closed use needs a paid Enterprise licence). The released PP-OCR model files are distributed by the PaddleOCR project under the same Apache-2.0 licence.
- **Network**: PaddleOCR downloads its model files on first run (free, from the project's official hosting); afterwards it works offline. Not yet exercised on this machine — covered by task T006.
- **Rationale**: Matches the user's "free only" requirement and keeps the one copyleft/commercial-licence risk out of the default path.

### D17 — OCR runtime profile (measured on this machine, 2026-12-22; closes plan U3)
- **Result**: PaddlePaddle 3.3.1 + PaddleOCR 3.8.0 install and run on Windows / Python 3.12 / CPU (8 cores). Model files download free on first run (~minutes) to `~/.paddlex` and are cached afterwards.
- **Problem found and fixed**: with defaults, inference crashes (`ConvertPirAttribute2RuntimeAttribute not support ... onednn_instruction.cc`, a PaddlePaddle 3.x oneDNN/PIR bug on Windows CPU). **Fix: `enable_mkldnn=False`.**
- **Speed on the real sample (1200×1600 original)** — one pass, warm:

  | Models | Input long edge | Time | Read the rating? |
  |---|---|---|---|
  | PP-OCRv6 medium (default) | 1600 | 30–35 s | yes (score 1.00) — **far over the 10 s goal** |
  | PP-OCRv6 medium | 800 | 10–12 s | yes (1.00) |
  | PP-OCRv5 mobile | 1280 | 7–8 s | yes, but misreads brand text (0.95) |
  | PP-OCRv6 tiny | 1280 | 2.1–2.4 s | yes (0.96); 0.90 at 1000 px — too close to the provisional 0.90 threshold |
  | PP-OCRv6 small | 1000 | 3–4 s | **missed the MFD line** (input too small) |
  | **PP-OCRv6 small** | **1280** | **4–6 s** | **yes (0.986–0.99)** |
- **Decision**: default profile = `PP-OCRv6_small_det` + `PP-OCRv6_small_rec`, working long edge **1280 px**, text-line orientation **on**, oneDNN **off**, `cpu_threads = min(8, cores)`. Configurable (`CAP_OCR_DET_MODEL`, `CAP_OCR_REC_MODEL`). This replaces the plan's 1600 px working size.
- **Rotation**: with orientation on, a **single pass read the rating at 0°, 90°, 180° and 270°** (scores 0.97–0.99, 4.5–6.4 s). The 90/180/270° retries from D6 therefore only run when the first pass parsed nothing **and** time remains in the budget.
- **Caveats (unverified)**: this is one sample image, so speed/accuracy trends are indicative only; the tiny/small models may be weaker on harder images and the profile must be re-checked in calibration. Cold model load is ~6–60 s (once, at startup).
