# Quickstart / Validation Guide: Packing Box Quantity Detection

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Contract**: [openapi](contracts/box-count-inspection.openapi.yaml)

Nothing here exists yet; this is the validation guide to follow after implementation. Commands are indicative and finalised in `tasks.md`.

## Prerequisites

- Shared Python 3.12 venv and frontend deps from Spec 001's quickstart; ultralytics/torch installed and importing on this machine (**U3**).
- Segmentation weights for `capacitor_body` + `packing_box` (**U1**). Without them the API must answer `503 PIPELINE_PENDING` and the card must say so — itself a scenario.
- Real box sample images (**U2**), including 49/51 counts, tangled wires, overlap, partial frame. Do not use unrelated internet photos as evidence of line accuracy.
- Operating envelope (**U4**, confirmed): one fixed overhead camera, box always in top view; single layer and open top assumed from the user's sample.

## Run

1. Start backend and frontend; open the dashboard.
2. Confirm the **POC / Simulation Mode** banner and that the Box card shows `Expected: 50 capacitors` (value from config, not hard-coded).

## Scenarios

| # | Action | Expected | Spec ref |
|---|---|---|---|
| 1 | Weights absent | `503 PIPELINE_PENDING`; card shows "pending", no count, no command; capacitor card/endpoint still work | FR-011, FR-013 |
| 2 | Clear box, exactly 50 separable bodies | PASS, PROCEED, count 50, confidence + explanation | US1-1 |
| 3 | Clear box, 48 bodies | FAIL, STOP, "2 fewer than expected" | US1-2 |
| 4 | Clear box, 52 bodies | FAIL, STOP, "2 more than expected" | US1-3 |
| 5 | Box with overlapping/stacked bodies | UNCERTAIN, STOP, `OVERLAP_OCCLUSION`, "count could not be established reliably" | US1-4 |
| 6 | Box where one body is partly covered | UNCERTAIN (never PASS even if 50 visible) | FR-007 |
| 7 | Box with long tangled wires, 50 bodies | PASS; wires not counted | FR-003 |
| 8 | Box with wires but 49 bodies | FAIL (count 49), wires not counted as bodies | FR-003 |
| 9 | Empty box clearly visible | FAIL, STOP, count 0 | Edge case |
| 10 | Image without a recognisable box | UNCERTAIN, `BOX_NOT_FOUND` | Edge case |
| 11 | Box cut off by the frame / body at frame edge | UNCERTAIN (`BOX_NOT_FULLY_VISIBLE` / `BODY_CUT_OFF`) | Edge case |
| 12 | Blurred / glare / dark image | UNCERTAIN (`IMAGE_QUALITY`) | Edge case |
| 13 | Foreign objects (labels, dividers) in box | Not counted | Edge case |
| 14 | Text file renamed `.jpg`; unsupported format; oversized file | Error in card, **no** command, page usable | US3-1 |
| 15 | Stop backend, click Analyse; restart, retry | Error in card; retry works | US3-2 |
| 16 | Inspect, then choose another image | Previous result cleared | US2-1 |
| 17 | Double-click Analyse | One request, one result | Edge case |
| 18 | Inspect the Box card, then the Capacitor card (and vice versa) | Each card's image/result unchanged by the other | US2-2, FR-013 |
| 19 | Set expected quantity to another value in config | Card header and rule use it; `thresholds_calibrated` becomes false if it differs from the calibrated quantity | FR-004 |
| 20 | While `calibrated=false` | UI shows "Thresholds not yet calibrated"; responses carry `thresholds_calibrated=false` | Plan D9 |

## Known samples (ground truth confirmed by the user)

| Sample | True count | Confirmed | Expected system outcome | Notes |
|---|---|---|---|---|
| User's box image 1 (open carton, top view, 5 columns × 10 rows, yellow/black leads crossing many tops) | **50** | 2026-12-22 (visual count by Claude, confirmed by the user) | PASS / PROCEED, once weights and calibration exist | Hard case: wires over most body tops and touching rows. Covers scenario 7. One image is a smoke test only, never accuracy evidence. Train/tune/held-out assignment is decided at calibration; `box_id` to be assigned then |

**Known, undetectable case (R1)**: a box whose second layer is fully hidden under the first looks like a normal box in one image. It is **not** an acceptance scenario; it is measured via the hidden/stacked calibration samples and reported as residual risk.

## Focused test commands (run only when needed — CLAUDE.md §6)

- Rules/geometry/thresholds: `pytest backend/tests/unit/box_count`
- API contract (no models): `pytest backend/tests/contract/test_box_count_api.py`
- Real models: `pytest -m model` (reports *skipped* if weights/samples absent)
- Frontend: `npx vitest run` in `frontend/`

## Calibration run

1. Put images in `backend/calibration/box_samples/` and labels in `box_labels.csv` (format in plan.md §Calibration), including `box_id` so splits are by physical box.
2. `python backend/calibration/calibrate_box.py` → report: false PASS, false FAIL, PASS recall, UNCERTAIN rate per tag, count MAE on reliable images, wire-tag results, hidden/stacked results, 95% bound.
3. Accept thresholds only if held-out false PASS = 0; otherwise `calibrated` stays `false`.

## Exit criteria for Spec 002

- Scenarios 1–20 behave as listed on real samples.
- Calibration report exists, or the UI still shows "not yet calibrated".
- SC-002 / SC-003 are claimed only from the calibration report; R1 is stated alongside.
