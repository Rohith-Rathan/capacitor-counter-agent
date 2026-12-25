# Conveyor Intelligence

Two independent camera inspections for a capacitor production line, served by one FastAPI backend and a React dashboard. **Simulation mode**: results are shown and logged; no motor or PLC is driven.

| Inspection | What it checks | Endpoint |
|---|---|---|
| Capacitor spec | Reads the MFD rating on a capacitor (PaddleOCR) and compares it with the expected value (default 2.25 MFD) | `POST /api/inspection/capacitor` |
| Box count (v2) | Counts the capacitors in a packing box and compares the count with the expected quantity (default 50): YOLO finds each capacitor, OpenCV removes the wires and checks for a white round cap | `POST /api/inspection/box-count` |

**Box count v2.** Pipeline: YOLO finds capacitor circles → wires (yellow, black) are masked out → each circle must show a white, round, filled cap (`whitecap.py`) → the white-cap count is compared with the expected quantity. No fixed grid, so the box can hold any number. Exactly equal = PASS; fewer = FAIL (`CELL_MISSING`); more = FAIL (`COUNT_EXCESS`); an unreliable image = UNCERTAIN. The earlier fixed 5 × 10 grid check (v1, `engine_v1.py`) is kept and runs with `BOX_DETECTOR=opencv`.

Each pipeline loads on its own. If one has missing models or bad config, it reports `pending` and the other keeps working.

```
backend/   FastAPI app (app/), thresholds (config/), weights (models/), calibration/, training/, scripts/, tests/
frontend/  React 19 + Vite + Tailwind dashboard
specs/     Spec-driven design docs (001 capacitor, 002 box count, 003 live conveyor)
```

## Requirements
- Python 3.12 (the pinned packages were verified on 3.12, CPU, Windows)
- Node.js 20+ and npm

## Setup

**Backend** (PowerShell, from the repo root):
```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install --no-deps -r requirements.txt
```
`requirements.txt` is one fully pinned file (PaddleOCR, torch and ultralytics included), so install it with `--no-deps`. A plain `pip install -r` would let ultralytics add `opencv-python` on top of the OpenCV build already there; `pip check` still reports that one as missing, which is expected. PaddleOCR downloads its models on first use. Ultralytics is AGPL-3.0, so commercial use needs a paid licence.

**Frontend:**
```powershell
cd frontend
npm install
```

## Run

Two terminals.

```powershell
# 1. Backend on http://127.0.0.1:8000   (from backend/)
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2. Frontend on http://localhost:5173  (from frontend/; proxies /api to the backend)
npm run dev
```
Open http://localhost:5173. Health check: http://127.0.0.1:8000/api/health. API docs: http://127.0.0.1:8000/docs.

The box count runs v2 (YOLO + white-cap check) by default. To run the v1 OpenCV 5 × 10 grid check instead:
```powershell
$env:BOX_DETECTOR = "opencv"
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Try the API without the UI:
```powershell
curl.exe -F "image=@path\to\box.jpg" http://127.0.0.1:8000/api/inspection/box-count
curl.exe http://127.0.0.1:8000/api/inspection/box-count/config
```

## Configuration (environment variables)

Capacitor spec:

| Variable | Default | Meaning |
|---|---|---|
| `CAP_EXPECTED_MFD` | `2.25` | Rating a capacitor must show |
| `CAP_LOCATOR_MODE` | `ocr_only` | `yolo` also needs `models/capacitor_detector.pt` (not in the repo) |
| `CAP_YOLO_WEIGHTS`, `CAP_THRESHOLDS_PATH` | `models/…`, `config/…` | File locations |
| `CAP_TIME_BUDGET_S` | `30` | Time limit per image |
| `CAP_MAX_UPLOAD_BYTES`, `CAP_MAX_PIXELS`, `CAP_MIN_SHORT_SIDE_PX` | 10 MB, 40 MP, 64 | Upload limits |
| `CAP_OCR_DET_MODEL`, `CAP_OCR_REC_MODEL` | `PP-OCRv6_small_*` | PaddleOCR models |

Box count:

| Variable | Default | Meaning |
|---|---|---|
| `BOX_DETECTOR` | `yolo` | `yolo` = v2: YOLO finds the capacitors, OpenCV checks the white caps and counts them; the pipeline stays `pending` if the weights do not load. `opencv` = v1 fixed 5 × 10 grid, no YOLO |
| `BOX_SEGMENTER_WEIGHTS` | `models/box_segmenter.pt` | YOLO segmentation weights |
| `BOX_EXPECTED_QUANTITY` | `50` | Count a box must reach (v1: must equal the 5 × 10 grid) |
| `BOX_IMGSZ` | `1280` | YOLO input size (must match training) |
| `BOX_THRESHOLDS_PATH` | `config/box_count.thresholds.json` | Tolerances in mm |
| `BOX_MAX_UPLOAD_BYTES`, `BOX_MAX_PIXELS`, `BOX_MIN_SHORT_SIDE_PX` | 10 MB, 40 MP, 64 | Upload limits |

## Tests

From `backend/`:
```powershell
.venv\Scripts\python -m pytest                          # everything
.venv\Scripts\python -m pytest tests/unit/box_count -q  # box count only
.venv\Scripts\python -m pytest -m "not model"           # skip tests that run real PaddleOCR / YOLO
```
From `frontend/`: `npm test` (Vitest) and `npm run build` (type check + production build).

## Other tools (run from `backend/`)

| Command | Purpose |
|---|---|
| `python -m scripts.bench_box_count` | Compare circle detectors on synthetic boxes |
| `python -m scripts.bench_live` | Live conveyor pipeline on synthetic video |
| `python scripts\check_yolo_runtime.py [--weights W.pt --image I.png]` | Check that torch and ultralytics run here |
| `python scripts\smoke_capacitor.py` | End-to-end capacitor check against a running backend |
| `python -m calibration.calibrate [--write]` | Calibrate capacitor confidence thresholds from `calibration/labels.csv` |

Train the box segmenter (label, build dataset, train, install `models/box_segmenter.pt`): see [backend/training/README.md](backend/training/README.md).

## Status and limits
- The live-conveyor module (`app/inspections/box_count/live.py`) is a library tested on synthetic video only. It has no API endpoint or UI yet.
- Box-count tolerances, the v2 white-cap limits (`whitecap.py`) and the YOLO detector have not been validated on real production footage; the white-cap limits are tuned on a few hand-held photos. The training folder is the only source of real photos.
- v1 only: the grid is axis-aligned; a box tilted by more than a few degrees in a still image can show false misalignments. The live path rectifies the box first.

## Deploy

Backend on Render (web service, root `backend`), frontend on Vercel (root `frontend`).

**Backend (Render).** Needs a plan with at least 2 GB RAM: torch, PaddleOCR and YOLO do not fit in the free 512 MB.
- Build: `pip install --no-deps --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt` (the CPU torch build; the default Linux wheel needs CUDA libraries that `--no-deps` does not install)
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Environment: `PYTHON_VERSION=3.12.x`; the other variables above are optional. Health check path: `/api/health`.
- `models/box_segmenter.pt` is in the repo. PaddleOCR downloads its models on first start, so the first boot is slow.

**Frontend (Vercel).** Build `npm run build`, output `dist`. The app calls `/api/...` on its own origin, so add `frontend/vercel.json` to forward those calls to Render (no CORS change needed):
```json
{ "rewrites": [{ "source": "/api/:path*", "destination": "https://YOUR-SERVICE.onrender.com/api/:path*" }] }
```
