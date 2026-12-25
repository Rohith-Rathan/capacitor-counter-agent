# YOLO training flow: from a photo to new weights in the app

One page, end to end. Command details are in [README.md](README.md). All commands run from `backend/`.

> **Important:** the web app does **not** save uploaded photos. A photo only reaches training if you copy it into the
> `raw` folder yourself (step 1). Nothing is trained automatically.

## The flow

```mermaid
flowchart TD
    A["1. Collect photos<br/>real camera, real boxes<br/>(phone, WhatsApp, or the app's test shots)"] --> B{"Keep some boxes<br/>for the final test?"}
    B -- "most photos" --> C["training/box_seg/raw/<br/>name: BOXID__01.jpg"]
    B -- "a few whole boxes<br/>(different BOXID)" --> H["calibration/box_samples/<br/>NEVER trained on"]
    C --> D["2. Annotate with labelme<br/>training\annotate.cmd<br/>outline every capacitor_body<br/>+ one packing_box"]
    D --> E["raw/BOXID__01.json<br/>(saved next to each photo)"]
    E --> F["3. Build dataset<br/>python -m training.prepare_dataset"]
    F --> G["training/box_seg/dataset/<br/>train + val split by BOXID<br/>manifest.json"]
    G --> I["4. Train<br/>python -m training.train_box_seg<br/>--name box_seg_v3 --device 0"]
    I --> J["runs/box_seg_v3/weights/best.pt<br/>+ charts (mask P / R / mAP)"]
    J --> K{"5. Better than v2<br/>on photos it never saw?"}
    H --> K
    K -- "no" --> L["Add more photos of what failed<br/>(covered capacitors, glare, tilt)<br/>back to step 1"]
    L --> A
    K -- "yes" --> M["6. Install<br/>back up models/box_segmenter_v2.pt<br/>then --install --force"]
    M --> N["models/box_segmenter_v2.pt<br/>(the file the app loads)"]
    N --> O["7. Restart backend<br/>the Box card uses the new model"]
```

## What happens at each step

| # | Step | You do | Produces | Rule that matters |
|---|---|---|---|---|
| 1 | Collect | Copy photos into `training/box_seg/raw/` as `<box_id>__<n>.jpg` | the raw photos | Photos of one physical box share a `box_id`, so they stay in one split. Include tangled wires, glare, tilt, partly covered capacitors. |
| 2 | Annotate | Run `training\annotate.cmd`; outline each capacitor top and the inner box | one `.json` per photo | Label **every** visible capacitor. A missed one teaches the model to ignore capacitors. Outline the body, never the wires. |
| 3 | Build dataset | `python -m training.prepare_dataset` | `training/box_seg/dataset/` | Splits by `box_id`; stops with the file name on a bad label or polygon. |
| 4 | Train | `python -m training.train_box_seg --epochs 100 --name box_seg_v3 --device 0` (add `--model models/box_segmenter_v2.pt` to continue from the current model) | `runs/box_seg_v3/weights/best.pt` | Use a new `--name` so older runs are kept. `--imgsz` must stay 1280. |
| 5 | Check | Run the photos you never trained on through the engine and compare with v2 | per-cell results | Validation mAP is not counting accuracy. Look for: no missing cells, sizes about 26–31 mm, no new review cells. |
| 6 | Install | Copy `models/box_segmenter_v2.pt` aside, then `--install --force` | the new file in `models/` | `--install` refuses to overwrite without `--force`. |
| 7 | Restart | Restart the backend | the app serves the new model | Re-test a few photos in the UI. |

## Folders at a glance

```
backend/
├── training/
│   ├── box_seg/raw/          <- photos + labelme .json (step 1-2)
│   ├── box_seg/dataset/      <- built train/val data (step 3)
│   └── box_seg/runs/<name>/  <- training output, best.pt (step 4)
├── calibration/box_samples/  <- held-out photos, never trained on
└── models/box_segmenter_v2.pt  <- what the app loads (step 6)
```

## Current state (as of this document)

- Labelled data is tiny: 8 images (7 train, 1 validation), and 6 of them are synthetic. More real photos are the biggest
  gain.
- The validation image is `realboxA`. The WhatsApp photo used in testing is that same image, so it cannot show real
  improvement after retraining. Use new photos.
- `calibration/box_samples/` is empty, so there is no held-out test set yet.
- After retraining, re-check the confidence cut-off (0.6) and the diameter review margin (1.0 mm); both were set for the
  old model.
