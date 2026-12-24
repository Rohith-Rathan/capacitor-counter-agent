# Data Model: Capacitor Specification Detection

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

All entities are in-memory and per-request; nothing is persisted (images included).

## Pipeline entities

| Entity | Fields | Notes |
|---|---|---|
| **ImageFrame** | `data: bytes`, `source_id: str`, `received_at: datetime` | Output of an `ImageSource`. Today: upload. Future: camera frame. |
| **ValidatedImage** | `rgb: ndarray`, `width`, `height`, `format: jpeg\|png\|webp` | After decode, EXIF orientation, ≤1600 px long edge. |
| **CapacitorCandidate** | `box: (x1,y1,x2,y2)`, `score: float 0–1` | From the locator. In `ocr_only` mode a single full-frame candidate with `score=None`. |
| **OcrLine** | `text`, `score: float 0–1`, `polygon`, `rotation: 0\|90\|180\|270` | Raw OCR output for one candidate pass. |
| **MfdReading** | `value: Decimal`, `kind: SIMPLE\|COMPOUND`, `raw_text`, `score`, `candidate_index`, `rotation` | Parsed from `OcrLine`s; `COMPOUND` for `30+5`-style ratings. |
| **Evidence** | `candidates[]`, `readings[]`, `ocr_passes: int`, `elapsed_ms`, `time_budget_hit: bool`, `capacitor_verified: bool` | Everything `decide()` needs; no I/O handles. |
| **Decision** | `status`, `reason_code`, `detected_value: Decimal\|None`, `confidence: float\|None`, `confidence_detail` | Produced by pure `decide(evidence, expected, thresholds)`. |

## Configuration entities

| Entity | Fields | Rules |
|---|---|---|
| **InspectionConfig** | `expected_mfd: Decimal` (2.25), `locator_mode: yolo\|ocr_only` (`ocr_only` until detector weights exist, then `yolo`), `max_upload_bytes` (10 MB), `max_pixels` (40 MP), `min_short_side_px` (64), `allowed_formats`, `time_budget_s` (8) | Defaults are provisional, all overridable by config/env. |
| **Thresholds** | `locator_min_confidence`, `ocr_min_confidence`, `near_miss_min_confidence`, `calibrated: bool`, `calibration: {date, n_tuning, n_heldout, false_pass_heldout, sample_set_sha, versions, locator_mode} \| null` | `0 < locator_min ≤ 1`; `ocr_min ≤ near_miss_min ≤ 1`; `calibrated=true` requires `calibration` non-null and `false_pass_heldout == 0`. Loader rejects violations at startup. |

## API entities (see [contract](contracts/capacitor-inspection.openapi.yaml))

**InspectionResult** (HTTP 200)

| Field | Type | Notes |
|---|---|---|
| `inspection_id` | string | `INS-<UTC yyyymmddThhmmss>-<4 hex>` |
| `inspection_type` | `"capacitor"` | |
| `status` | `PASS\|FAIL\|UNCERTAIN` | |
| `expected_value` | string | e.g. `"2.25 MFD"` |
| `detected_value` | string\|null | e.g. `"3 MFD"`; null if none reliably read |
| `confidence` | number\|null | raw model score, not a probability |
| `reason` | string | plain-language explanation |
| `motor_command` | `PROCEED\|STOP` | `PROCEED` iff `PASS` |
| `control_mode` | `"SIMULATED"` | constant in this POC |
| *additive:* `reason_code` | enum | `MATCH, MISMATCH, NO_CAPACITOR, SPEC_NOT_FOUND, CONFLICTING_READINGS, LOW_CONFIDENCE, AMBIGUOUS_READING, TIME_BUDGET_EXCEEDED` |
| *additive:* `confidence_detail` | `{locator, ocr}` nullable numbers | |
| *additive:* `capacitor_verified` | bool | false in `ocr_only` mode |
| *additive:* `thresholds_calibrated` | bool | false until calibration passes |
| *additive:* `processing_ms` | int | |

**InspectionError** (HTTP 4xx/5xx): `status: "ERROR"`, `inspection_type`, `error_code`, `message`, `control_mode: "SIMULATED"`; **no** `motor_command`.

**CapacitorConfigView** (`GET …/config`): `expected_value`, `locator_mode`, `pipeline_ready: bool`, `pending: string[]` (e.g. `["capacitor_detector_weights"]`), `thresholds_calibrated`, `max_upload_bytes`, `allowed_formats`.

## Invariants

1. `motor_command == PROCEED` ⇔ `status == PASS`; `InspectionError` never carries a command.
2. `PASS` ⇒ `detected_value == expected` (exact Decimal equality) ∧ `confidence ≥ ocr_min_confidence` ∧ no conflicting readings.
3. `UNCERTAIN` never maps to PASS or PROCEED.
4. `status ∈ {FAIL, PASS}` ⇒ `detected_value` non-null; `UNCERTAIN` may have it null.
5. `capacitor_verified=false` is always surfaced to the UI.

## Card state machine (frontend, per card instance)

`idle → selected(file) → analysing → result(InspectionResult) | error(InspectionError|network)`; from `result`/`error`, choosing a new file → `selected` and the previous result is cleared; Analyse in `analysing` is disabled; responses for superseded requests are discarded.
