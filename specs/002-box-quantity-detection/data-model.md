# Data Model: Packing Box Quantity Detection

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

All entities are in-memory and per-request; nothing is persisted (images included). Shared concepts (`ImageFrame`, error envelope, card state machine) follow [Spec 001's data model](../001-capacitor-spec-detection/data-model.md).

## Pipeline entities

| Entity | Fields | Notes |
|---|---|---|
| **ValidatedImage** | `rgb: ndarray`, `width`, `height`, `format` | EXIF-oriented, long edge ≤ `imgsz`. |
| **Instance** | `cls: capacitor_body\|packing_box`, `score: 0–1`, `mask: bool[H,W]`, `box: (x1,y1,x2,y2)` | Raw segmenter output. |
| **BoxRegion** | `mask`, `score`, `touches_border: bool` | Best `packing_box` ≥ `box_min_score`; null if none. |
| **Body** | `instance`, `area_px`, `aspect_ratio`, `solidity`, `touches_border`, `status: counted\|ambiguous\|excluded`, `exclude_reason: outside_box\|duplicate\|too_small\|wire_like\|null` | Result of filtering. Only `counted` bodies contribute to the count. |
| **ReliabilityReport** | `flags: set<Flag>`, `overlapping_pairs: [(i,j,ratio)]`, `median_area`, `blur_score`, `saturated_fraction`, `median_body_px` | `Flag` ∈ `IMAGE_QUALITY, LOW_RESOLUTION, BOX_NOT_FOUND, BOX_NOT_FULLY_VISIBLE, BODY_CUT_OFF, AMBIGUOUS_DETECTIONS, OVERLAP_OCCLUSION, INCONSISTENT_BODY_SIZE` |
| **Evidence** | `box: BoxRegion\|null`, `bodies[]`, `reliability`, `elapsed_ms` | Everything `decide_count()` needs. |
| **Decision** | `status`, `reason_code`, `detected_count: int\|None`, `confidence: float\|None`, `confidence_detail` | From pure `decide_count(evidence, expected, thresholds)`. |

`detected_count` = number of `Body` with `status == counted`; it is `None` only when no box region is found (bodies cannot be assigned to a box). For every other UNCERTAIN reason it is still reported as the *visible* count, with the flags explaining why it is not trustworthy.

## Configuration entities

| Entity | Fields | Rules |
|---|---|---|
| **BoxCountConfig** | `expected_quantity: int` (50), `imgsz` (1280), `max_upload_bytes` (10 MB), `max_pixels` (40 MP), `min_short_side_px` (64), `allowed_formats` | Defaults provisional; `expected_quantity` positive integer ≤ sanity bound (1000). |
| **BoxThresholds** | groups `detection`, `wire_filter`, `reliability`, `quality`; `calibrated: bool`; `calibration: {date, n_tuning, n_heldout, false_pass_heldout, split_hash, expected_quantity, setup_description, versions} \| null` | `0 < instance_ambiguous_floor < instance_accept_min_score ≤ 1`; `box_min_score` in (0,1]; factors/ratios positive; `area_low_factor < 1 < area_high_factor`; `calibrated=true` requires `calibration` non-null and `false_pass_heldout == 0`; reported `thresholds_calibrated` = `calibrated` ∧ `calibration.expected_quantity == config.expected_quantity`. Violations fail startup of **this pipeline only** (→ pending). |

## API entities (see [contract](contracts/box-count-inspection.openapi.yaml))

**InspectionResult** (HTTP 200) — PRD §6 envelope + additive fields

| Field | Type | Notes |
|---|---|---|
| `inspection_id` | string | `INS-<UTC yyyymmddThhmmss>-<4 hex>` |
| `inspection_type` | `"box_count"` | |
| `status` | `PASS\|FAIL\|UNCERTAIN` | |
| `expected_value` | string | e.g. `"50 capacitors"` |
| `detected_value` | string\|null | e.g. `"48 capacitors"` |
| `confidence` | number\|null | raw model score |
| `reason` | string | plain-language explanation |
| `motor_command` | `PROCEED\|STOP` | `PROCEED` iff `PASS` |
| `control_mode` | `"SIMULATED"` | |
| *additive:* `expected_count`, `detected_count` | int, int\|null | numeric forms |
| *additive:* `reason_code` | enum | `COUNT_MATCH, COUNT_BELOW, COUNT_ABOVE, IMAGE_QUALITY, LOW_RESOLUTION, BOX_NOT_FOUND, BOX_NOT_FULLY_VISIBLE, BODY_CUT_OFF, AMBIGUOUS_DETECTIONS, OVERLAP_OCCLUSION, INCONSISTENT_BODY_SIZE` |
| *additive:* `reliable` | bool | false iff any flag |
| *additive:* `reliability_flags` | `Flag[]` | all raised flags |
| *additive:* `confidence_detail` | `{box, instance_min, instance_mean}` | nullable numbers |
| *additive:* `detections` | `Detection[]` | `{box: [x1,y1,x2,y2] normalised 0–1, score, status: counted\|ambiguous\|excluded, exclude_reason}` — coordinates relative to the EXIF-oriented image |
| *additive:* `thresholds_calibrated`, `processing_ms` | bool, int | |

**InspectionError** (HTTP 4xx/5xx): `status: "ERROR"`, `inspection_type: "box_count"`, `error_code`, `message`, `control_mode: "SIMULATED"`; no `motor_command`.

**BoxCountConfigView** (`GET …/config`): `expected_value`, `expected_count`, `pipeline_ready`, `pending: string[]` (e.g. `["box_segmentation_weights"]`), `thresholds_calibrated`, `max_upload_bytes`, `allowed_formats`.

## Invariants

1. `motor_command == PROCEED` ⇔ `status == PASS`; errors never carry a command.
2. `PASS` ⇒ `reliable` ∧ `detected_count == expected_count`.
3. `FAIL` ⇒ `reliable` ∧ `detected_count != expected_count` (0 allowed).
4. Any raised flag ⇒ `status == UNCERTAIN`; UNCERTAIN never maps to PASS/PROCEED.
5. `detected_count` counts only `counted` bodies inside the box; wires, duplicates, out-of-box objects and ambiguous detections are never counted.
6. Hidden, out-of-frame or fully occluded capacitors are never added to any count.
7. `reliable == false` ⇒ `reason_code` is the first raised flag in decision order.

## Card state machine

Identical to Spec 001's: `idle → selected(file) → analysing → result | error`; new file clears the previous result; stale responses discarded; the state is local to the card instance.
