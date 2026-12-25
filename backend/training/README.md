# Box segmenter: annotate, train, install

Produces `backend/models/box_segmenter_v2.pt` (`DEFAULT_BOX_WEIGHTS`; `--install` writes there), the file the box-count API needs (until it exists the endpoint
answers `503 PIPELINE_PENDING`). All commands run from `backend/`.

## 1. Collect and name images
Put training photos in `training/box_seg/raw/`, named `<box_id>__<n>.jpg` (e.g. `boxA__01.jpg`, `boxA__02.jpg`).
Images of one physical box share a `box_id`, so they land in the same split.

- Use the real camera, lighting and box type. Include variety: full boxes, short/extra counts, empty, tangled
  wires, overlap, glare, a box partly out of frame.
- **Keep calibration images separate.** `calibration/box_samples/` (+ `box_labels.csv`) must use different
  `box_id`s. `prepare_dataset` refuses training images whose `box_id` is in `box_labels.csv`.

## 2. Annotate (labelme)
Run `training\annotate.cmd`. For every image draw polygons (Create Polygon, label from the list):

| Label | What to outline |
|---|---|
| `capacitor_body` | The visible **body footprint** of each capacitor. Never the wires/leads. Annotate every visible body; a missed one teaches the model to ignore capacitors. |
| `packing_box` | The inner box region that holds the capacitors (one per image). |

Do not annotate capacitors you cannot see. Autosave writes `<image>.json` next to each image.
Aim for roughly 50+ images of ~50 bodies each to start; more variety beats more of the same box.

## 3. Build the dataset
```
.venv\Scripts\python -m training.prepare_dataset
```
Converts to YOLO-seg, applies EXIF orientation and the inference resize, splits train/val **by box_id**
(`--val-fraction`, default 0.2), and writes `training/box_seg/dataset/` (+ `manifest.json` listing the training
`box_id`s). It stops with the file name on any unknown label, bad polygon, or size mismatch.

## 4. Train
```
.venv\Scripts\python -m training.train_box_seg --epochs 100
```
Defaults: `yolo11n-seg.pt` start, `--imgsz 1280` (must equal `BOX_IMGSZ`), batch 2, CPU. CPU at 1280 is slow
(expect hours); to use a GPU machine copy `training/` + `dataset/`, run with `--device 0`, and copy
`runs/.../weights/best.pt` back. Analytics upload is switched off. Ultralytics is AGPL-3.0 (open item U6).

## 5. Install and check
```
.venv\Scripts\python -m training.train_box_seg --epochs 100 --install      # or copy best.pt by hand
.venv\Scripts\python scripts\check_yolo_runtime.py --weights models\box_segmenter_v2.pt --image <photo>
```
`--install` checks the class names and never replaces existing weights without `--force`; the target already holds the
current model, so copy it aside first, then add `--force`. Restart the backend;
the Box card becomes active. The check script prints CPU latency against the 15 s budget (SC-001).

## What this does **not** establish
Validation mAP is not counting accuracy, and the shipped thresholds are uncalibrated placeholders. A box may
only be trusted to PASS after calibration on held-out boxes the detector never saw (T038/T041).
