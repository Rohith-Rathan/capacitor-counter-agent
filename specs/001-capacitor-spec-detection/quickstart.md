# Quickstart / Validation Guide: Capacitor Specification Detection

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Contract**: [openapi](contracts/capacitor-inspection.openapi.yaml)

Nothing here exists yet; this is the validation guide to follow once implementation is done. Commands are indicative and are finalised in `tasks.md`.

## Prerequisites

- Python 3.12 venv (`py -3.12 -m venv backend\.venv`); **not** the default 3.14.
- Install backend requirements; confirm PaddleOCR initialises on this machine (**U3**).
- Node + frontend deps installed.
- POC default `ocr_only` needs no detector weights. For `yolo` mode: capacitor detector weights present (**U1**); without them the API must answer `503 PIPELINE_PENDING` and the card must say the integration is pending — this is itself a validation scenario.
- Sample images (**U2**) for scenarios 2–6 and calibration. Do not substitute internet images of unrelated parts as evidence of line accuracy.

## Run

From `backend/` (venv active or call `.venv\Scripts\python`):

1. Backend: `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` (first start downloads the free PaddleOCR models to `~/.paddlex`; set `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` to skip the connectivity check).
2. Frontend: from `frontend/`, `npm run dev` (Vite proxies `/api` to port 8000; it listens on `localhost`, which can be IPv6-only — use `http://localhost:5173`).
3. Confirm the **POC / Simulation Mode** banner is visible and the Capacitor card shows `Expected: 2.25 MFD`.
4. Model-driven smoke check against the running backend: `python scripts/smoke_capacitor.py --runs 3`.

## Scenarios

| # | Action | Expected | Spec ref |
|---|---|---|---|
| 1 | Run with mode `yolo` and weights absent | `503 PIPELINE_PENDING`; card shows "pending", no result, no command | FR-011 |
| 2 | Upload a clear 2.25 MFD capacitor | PASS, PROCEED, detected `2.25 MFD`, confidence + explanation shown | US1-1 |
| 3 | Upload a clear 3 MFD (or other) capacitor | FAIL, STOP, explanation names detected and expected | US1-2 |
| 4 | Upload capacitor with print facing away / blurred / glare | UNCERTAIN, STOP, "printed MFD not visible or readable" | US1-3 |
| 5 | Upload an image with no capacitor | UNCERTAIN, STOP, `NO_CAPACITOR` | US1-4 |
| 6 | Upload a datasheet/screen showing "2.25 MFD" text, no capacitor | `yolo` mode: not PASS (UNCERTAIN). `ocr_only` mode: **can PASS** — known limitation, flagged `capacitor_verified=false` | FR-003, D3 |
| 7 | Upload a text file renamed `.jpg`; an unsupported format; an oversized file | Error message in card, **no** command, page usable | US3-1 |
| 8 | Stop the backend mid-use, click Analyse | Error shown in card; restart → retry works | US3-2 |
| 9 | Inspect, then pick another image | Previous result cleared, new preview shown | US2-1 |
| 10 | Double-click Analyse | One request in flight; one result | Edge case |
| 11 | Inspect/fail here while the second slot shows its "pending" placeholder | Placeholder unchanged; full cross-card isolation with a real result is verified by the frontend isolation test now and manually once Spec 002 exists | US2-2, FR-013 |
| 12 | Capacitor with `30+5 MFD` or two different ratings visible | UNCERTAIN (`CONFLICTING_READINGS`) | Edge case |
| 13 | While `thresholds.calibrated=false` | UI shows "Thresholds not yet calibrated"; `thresholds_calibrated=false` in responses | Plan D8 |
| 14 | Default POC mode (`ocr_only`) | Every result carries `capacitor_verified=false`; UI notice always visible | U4 |
| 15 | Run the user's sample image (AMCAP 2.25 MFD, print on the visible side) | Expected PASS/PROCEED reading `2.25 MFD`; `440 VAC`, `+/- 5%`, `50 Hz`, `01.2027` not mistaken for the rating. A single image is a smoke check, **not** evidence of accuracy | Sample |

## Focused test commands (run only when needed — CLAUDE.md §6)

From `backend/`:
- Rules, parser, config, calibration logic, architecture, logging: `python -m pytest tests/unit`
- API contract, errors, concurrency (test doubles, no models): `python -m pytest tests/contract`
- Real OCR models (≈ 2 min): `python -m pytest tests/integration -m model` (skips with a reason if models/sample are unavailable)
- End-to-end against a running backend: `python scripts/smoke_capacitor.py`
- Runtime gate: `python scripts/check_ocr_runtime.py`

From `frontend/`: `npx vitest run`, `npx tsc --noEmit`, `npm run build`.

## Calibration run

1. Place labelled images in `backend/calibration/samples/` and `labels.csv` (format in plan.md §Calibration).
2. From `backend/`: `python -m calibration.calibrate [--write]` → report with false PASS, false FAIL, PASS recall, UNCERTAIN rate by tag, and the 95% bound.
3. Accept thresholds only if held-out false PASS = 0; otherwise `calibrated` stays `false`.

## Exit criteria for Spec 001

- Scenarios 1–14 behave as listed on real samples.
- Calibration report exists, or the UI still shows "not yet calibrated".
- Accuracy statements (SC-002, SC-003) are made only from the calibration report.

## Validation results (2026-12-22)

"Automated" = executed test. Test doubles prove rules/wiring only; accuracy statements come from real-model runs and, for the wider population, from the calibration report (not yet possible: 1 labelled image).

| # | Result | Evidence / gap |
|---|---|---|
| 1 | Automated pass (API contract, double) — live `yolo` start **not run** | `tests/contract` 503 `PIPELINE_PENDING`; `CapacitorCardErrors` pending test. Pending U1 for a real `yolo` run |
| 2 | Automated pass, real model | `tests/integration` + `smoke_capacitor.py` 12/12 PASS/PROCEED `2.25 MFD` on the user's AMCAP sample (1 image) |
| 3 | Automated pass on **rendered text only** | Real-model test with "3 MFD"/"10 MFD"/"2.5 MFD" rendered images → FAIL/STOP or UNCERTAIN; no real photo of another capacitor (U2) |
| 4 | Automated pass on **synthetic degradations only** | Blur, blank, noise, no-rating → UNCERTAIN/STOP. Real glare / print-away photos not available (U2) |
| 5 | **Pending U1** | Needs the `yolo` detector |
| 6 | **Pending U1** | `ocr_only` limitation documented; `capacitor_verified=false` asserted |
| 7 | Automated pass | `tests/contract/test_capacitor_errors.py` (400/413/415/422/500/503, no `motor_command`); frontend pre-check tests |
| 8 | **MANUAL, not run** | Network-failure + retry covered by a frontend test; stopping a real backend mid-use not done |
| 9 | Automated pass | `useInspection.test.tsx` |
| 10 | Automated pass | Hook ignores second submit (1 fetch); backend serialises concurrent POSTs |
| 11 | Partial | Hook isolation test passes; live cross-card check **pending Spec 002** |
| 12 | Automated pass (rules + parser) | Compound/dual ratings → `CONFLICTING_READINGS`; no real dual-rating photo |
| 13 | Automated pass | Card notice + `thresholds_calibrated=false` in responses |
| 14 | Automated pass | `capacitor_verified=false` on every result; UI notice test |
| 15 | Automated pass, real model | As scenario 2; other print (440 VAC, ±5 %, 50 Hz, 01.2027) not mistaken for the rating. **One image: smoke check, not accuracy** |

Other executed checks: `calibrate.py` on the single sample → "NOT CALIBRATED" (needs ≥ 30 negatives / ≥ 30 positives), thresholds file unchanged; real API reached through the Vite proxy (config, PASS result, 400 on a bad file); `npm run build` succeeds. **Not done:** viewing the page in a browser (no visual/manual UI pass), live `yolo` mode, any wider-population accuracy claim.
