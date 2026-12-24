# Research: Packing Box Quantity Detection

**Date**: 2026-12-22 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Builds on the shared architecture in [Spec 001's plan](../001-capacitor-spec-detection/plan.md) (Input / Engine / Output separation, error envelope, calibrated-flag convention). Spec 001 files are not modified by this plan. Items that need external input are in plan.md → *Unresolved Dependencies*; none are hidden behind an invented value.

## Verified environment facts (checked 2026-12-22)

| Fact | Evidence | Consequence |
|---|---|---|
| Python 3.12 venv is the ML runtime (from Spec 001: PaddlePaddle has no 3.14 wheel) | earlier dry-run | Spec 002 shares the same venv |
| `ultralytics` 8.4.253, `torch` 2.16.0, `torchvision` 0.29.2, `opencv-python-headless` 5.1.0.95, `numpy` 2.5.5, `pillow` 13.0.0 resolve on 3.12 | `pip install --dry-run` | Installable; **runtime on this Windows machine unverified** |
| **T002 (2026-12-22)**: installed `torch` 2.16.0, `torchvision` 0.29.2, `ultralytics` 8.4.253 into the shared venv; `backend/scripts/check_yolo_runtime.py` imports them in 5.5 s, `cuda_available=False` | script output, exit 0 | **Import verified. Inference NOT measured** — no weights/image yet, so CPU latency vs the 15 s budget (SC-001) and model-size/`imgsz` choice remain open |
| ultralytics installed with `--no-deps` (it requires `opencv-python`; venv already has `opencv-python-headless`, and `cv2` imports as 4.10.0 because `opencv-contrib-python` from PaddleOCR also provides it) | `pip install --dry-run`, `pip check` | `pip check` reports "ultralytics requires opencv-python" — expected, harmless; `cv2` works. Segmenter must avoid cv2 features newer than 4.10 |
| GTX 1650, 4 GB, CUDA 12.0 driver | `nvidia-smi` | Plan assumes CPU inference (no GPU torch wheel verified) |
| No sample images, no model weights, no `backend/`, no `frontend/` yet | file inventory | Detector and calibration depend on user-supplied data; shared modules are specified by Spec 001's plan, not yet built |

## Decisions

### D1 — Same stack and layering as Spec 001
- **Decision**: FastAPI + React/TS/Tailwind (PRD §5). New code only under `inspections/box_count/`, `api/box_count.py`, `features/box-count/`. Pipeline = `ImageSource → BoxCountEngine (pure) → OutputAdapter`; the engine imports nothing from FastAPI, upload, or output code (FR-014).
- **Rationale**: PRD §7; Spec 001 plan; independence (FR-013).
- **Independence guarantees**: own thresholds file, own model weights, own inference lock, own router; a missing/failed box model yields `PIPELINE_PENDING` for this endpoint only and must not stop the app or the capacitor endpoint from starting.

### D2 — What "count" means: visible capacitor bodies, nothing else
- **Decision**: The system counts **capacitor bodies that are visible in one image**. It never infers, extrapolates or "fills in" hidden, stacked-underneath or out-of-frame capacitors (user constraint; spec edge cases). Every PASS means "exactly the expected number of bodies are visibly present *and* nothing in the image signals that the count is incomplete".
- **Honest limitation (R1)**: A capacitor **fully** hidden (e.g. a second layer fully covered by the first, or under a lid) leaves no signal in a single image and **cannot be detected**. It is not claimed to be. Mitigation is the operating envelope (single layer, open top, fixed overhead camera — spec assumption), a calibration set that includes such cases to measure the residual risk, and plain wording in the UI ("counts capacitors visible in this image"). Closing R1 needs a second sensor/view and is out of scope.
- **Alternatives**: Estimating hidden items from box fill area or layout regularity (rejected: not verifiable, would be an invented inference).

### D3 — Detector: YOLO instance segmentation, custom weights required
- **Decision**: One YOLO segmentation model with two classes: `capacitor_body` and `packing_box` (the inner opening/tray region). **No pretrained weights for these classes are known to exist**; COCO-pretrained YOLO-seg has neither. Start from COCO-pretrained backbone weights and fine-tune on annotated images (dependency U1). Missing weights → `503 PIPELINE_PENDING`; never a stand-in model, never a hardcoded count (FR-011).
- **Annotation policy (this is the primary wire-exclusion mechanism)**: one mask per capacitor body covering its **visible footprint** (top disc plus any visible side wall). Leads/wires are never labelled as an object and a mask never follows a wire away from the body. **Refinement from the user's sample box image**: wires frequently run *across* neighbouring bodies' tops (yellow/black leads fanned over the white discs). Such thin crossings are **not carved out** of the body mask (carving would split one body into fragments and break the size checks); the mask follows the body outline underneath. Wire colour varies between products (sample box: yellow/black; sample capacitor: white), so no rule may depend on wire colour.
- **`packing_box` definition**: the **inner opening** (the area bounded by the box walls), not the cardboard flaps. In the sample image the flaps reach the frame edge while the opening is fully inside the frame; using the flaps would raise `BOX_NOT_FULLY_VISIBLE` on a good image.
- **Why segmentation (PRD) and not boxes**: bodies with spread leads have overlapping *boxes* even when the bodies do not touch; overlap and merge checks must be done on body *masks*.
- **Why a `packing_box` class**: lets the pipeline count only bodies inside the box, and detect "box not found" and "box cut off by the frame". It does **not** detect hidden layers (D2).
- **Alternatives**: Plain detection boxes (rejected: wire-spread boxes cause false overlap and no area signal). Classical Hough-circle / blob counting (rejected: only works for one view/capacitor shape, would be an unvalidated invented detector). Tiled inference (SAHI-style) for dense images — deferred: higher input size is tried first; adopt only if calibration shows small-body misses. Auto-labelling aid (a promptable segmentation model to pre-draw masks, then human review) is allowed for *annotation* only, never at runtime. **Licensing**: Ultralytics YOLO is understood to be AGPL-3.0; fine for POC, needs review before production (same as Spec 001, U5 there).
- **Sharing with Spec 001**: separate weights and separate pipeline; only annotation tooling/practice may be reused.

### D4 — Wire exclusion (three layers, all deterministic after the model)
1. **Training policy**: body-footprint masks, wires never an object (D3).
2. **Class filter**: only `capacitor_body` instances can be counted; wires have no class.
3. **Shape filter on each instance mask**: reject instances that are too small (`body_min_area_frac`) or too elongated/thin (`wire_max_aspect_ratio`, `wire_min_solidity`) to be a body. Limits are **derived from the labelled body-mask statistics of the sample set** (e.g. observed max aspect ratio × a safety margin), not guessed. Rejected instances are returned as `excluded` in the detections list, so an operator can see what was ignored.
- **Rationale**: Spec FR-003 and the edge case "wires must never add to the count".

### D5 — Instance counting
- **Decision**: Run segmentation at a fixed `imgsz` (provisional 1280; chosen against speed on this CPU); keep `capacitor_body` instances whose centroid lies inside the `packing_box` mask; **mask-level de-duplication** (merge instances whose mask IoU > `dedupe_mask_iou`) to stop one body being counted twice; apply the shape filter (D4); then split by score:
  - `score ≥ instance_accept_min_score` → **counted**
  - `instance_ambiguous_floor ≤ score < accept` → **ambiguous** (not counted, but makes the count unreliable)
  - below floor → ignored
- `detected_count` = number of counted instances.
- **Rationale**: A count is only as trustworthy as its weakest decision; the ambiguous band exists so that borderline detections lead to UNCERTAIN rather than silently being dropped or included.

### D6 — Reliability signals (occlusion / overlap handling)
Computed deterministically from masks and image; **any** raised flag ⇒ the count is *unreliable* ⇒ UNCERTAIN/STOP (never PASS, never FAIL on that count):

| Flag | Meaning | Test |
|---|---|---|
| `IMAGE_QUALITY` | too blurry / over- or under-exposed / glare | blur metric and saturated-pixel fraction inside box region beyond limits |
| `LOW_RESOLUTION` | bodies too small to separate | median body size below `min_body_px` |
| `BOX_NOT_FOUND` | no box region with score ≥ `box_min_score` | |
| `BOX_NOT_FULLY_VISIBLE` | box mask touches the frame border | within `edge_margin_px` |
| `BODY_CUT_OFF` | a counted body touches the frame border | |
| `AMBIGUOUS_DETECTIONS` | ≥ 1 instance in the ambiguous band | |
| `OVERLAP_OCCLUSION` | any pair of counted masks overlaps more than `overlap_max_ratio` (intersection ÷ smaller area) | covers touching-stack, overlap, partial cover. **Calibration caution**: in a top view, tightly packed neighbouring bodies already touch or slightly overlap because of perspective and visible side walls (seen in the user's sample), so the limit must be set from labelled "normal packed" images; a limit tuned on spaced-out samples would raise UNCERTAIN on every good box |
| `INCONSISTENT_BODY_SIZE` | a counted mask area is far from the median (`area_low_factor`/`area_high_factor`) — merged bodies or partly hidden bodies | only when ≥ `min_n_for_size_stats` bodies |

- **Rationale**: Spec FR-007 and edge cases; user constraint not to count hidden bodies. These signals detect *partial* occlusion; full occlusion is R1 (D2).
- **Alternatives considered**: *Asymmetric rule* — since hidden bodies only add to the true count, a visible count above expected could be FAILed even under occlusion. **Not adopted**: an over-count can equally come from split/duplicate detections, so it is not safe without calibration evidence. Revisit after calibration data exist (would be a Spec 002 amendment, not a silent change).

### D7 — Confidence
- **Decision**: `confidence = min(box_score, min score over counted instances)`. Raw model score, **not a calibrated probability**; labelled so in the API/UI. Detail returned: `box`, `instance_min`, `instance_mean`. Because every counted instance is already ≥ `instance_accept_min_score`, confidence is a floor on the weakest decision; **reliability is decided by the flags in D6, not by confidence alone**.
- **Null**: when no box is found, or the count cannot be formed.

### D8 — Decision rules
Ordered table in plan.md §Decision logic; summary: quality/box/overlap/ambiguity/size flags → UNCERTAIN; otherwise `count == expected` → PASS, `count != expected` → FAIL (a reliable 0 is FAIL). Comparison is integer equality; expected quantity is a validated positive integer from config (default 50). `PASS → PROCEED`, everything else → `STOP`.

### D9 — Thresholds are configuration, none validated
- **Decision**: All numeric limits live in `backend/config/box_count.thresholds.json` with `"calibrated": false` and `calibration: null` until a calibration run passes. Shipped values are **provisional development placeholders chosen conservatively with no validation claim**; every response carries `thresholds_calibrated` and the UI shows "Thresholds not yet calibrated". Loader validates ranges (e.g. `0 < ambiguous_floor < accept_min ≤ 1`).
- **Quantity coupling**: calibration metadata records the `expected_quantity` and box/camera setup used. If the configured expected quantity differs from the calibrated one, the service reports `thresholds_calibrated: false` (density, body size and overlap behaviour change with quantity), without changing the PASS/FAIL rule itself.

### D10 — Calibration approach
See plan.md §Calibration. Essentials: separate **train / tune / held-out** splits made **by physical box** (`box_id`), not by image, so near-identical photos of one box cannot leak across splits; safety metric = **false PASS** (PASS where truth ≠ expected, or where the image is labelled not reliably countable); held-out false PASS must be 0 for `calibrated: true`; report the rule-of-three 95% bound (30 negatives → ≤ 10%); wire-exclusion verified with tangled-wire samples; hidden/stacked samples included to *measure* R1, not to hide it.

### D11 — API shape (extends Spec 001's conventions)
- **Decision**: `POST /api/inspection/box-count` (multipart `image`), `GET /api/inspection/box-count/config`. Response = PRD §6 envelope (`expected_value: "50 capacitors"`, `detected_value: "48 capacitors"`) plus additive numeric `expected_count` / `detected_count`, `reason_code`, `reliability` flags, `confidence_detail`, `thresholds_calibrated`, `processing_ms`, and `detections[]` (normalised boxes + score + status `counted|ambiguous|excluded`) so the UI can overlay what was counted. FAIL/UNCERTAIN are `200`; errors reuse Spec 001's error envelope (no `motor_command`).
- `GET /api/inspection/history` stays out of scope.
- **Overlay coordinates**: normalised 0–1 relative to the EXIF-oriented image, so they remain valid regardless of the server-side downscale.

### D12 — Upload validation and privacy
Same as Spec 001 D11/D13: decode-based validation, JPEG/PNG/WebP, provisional 10 MB / 40 MP / min short side, EXIF orientation, in-memory only, no image retention, no image bytes in logs. A larger inference size is used for counting, so the working long edge is the model `imgsz` (provisional 1280), not Spec 001's 1600 px display-oriented cap — the validation module takes it as a parameter.

### D13 — Concurrency
Models load once at startup in the app lifespan, **per pipeline**; each pipeline has its own lock (a slow count must not queue a capacitor inspection). Frontend disables Analyse while in flight, aborts a superseded request, ignores stale responses (same hook as Spec 001).

### D14 — Frontend
`BoxCountCard` is a thin card on the shared `InspectionCard` + `useInspection(endpoint)`; own state; no shared store. Shows expected quantity, detected count or "not available", confidence ("model score"), status badge (icon + text + colour), reason, simulated command, and a one-line note "Counts capacitors visible in this image". The detections overlay is a P2 enhancement on top of the contract (cheap on the backend; the card works without it).

### D15 — Testing strategy
(1) **Unit, no models**: `decide_count()` table; geometry helpers (pairwise mask overlap, border-touch, area-outlier, shape filter, mask dedupe) on small synthetic masks built in the test; threshold-file validation. (2) **Contract/API**: TestClient with *test-only* fake detector exercising each outcome, error envelope, no command on error, `PIPELINE_PENDING`, independence from the capacitor endpoint (one failing does not affect the other), OpenAPI shape. (3) **Model integration** (`model` marker): real detector on real samples; skipped — and reported as skipped — when weights/samples are absent. (4) **Calibration run** produces the accuracy evidence. (5) **Frontend**: card states, new-file clears result, stale-response guard, and — now that two cards exist — a test that actions in the Box card leave the Capacitor card unchanged and vice versa. Fakes never enter the runtime; passing contract/unit tests prove rules and wiring, **not** counting accuracy (CLAUDE.md §4, §6).
