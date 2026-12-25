from app.inspections.box_count.crosscheck import yolo_circles, yolo_grid
from app.inspections.box_count.grid_segmenter import Grid, GridLayout

GRID, LAYOUT = Grid(50, 50, 100, 100), GridLayout()


def test_detection_fills_its_cell_and_empty_cells_are_none():
    out = yolo_circles([(50, 50, 20, 0.9), (150, 250, 15, 0.9)], GRID, LAYOUT)
    assert out[0] == (50, 50, 20) and out[1 + 2 * LAYOUT.cols] == (150, 250, 15)
    assert sum(c is not None for c in out) == 2


def test_duplicate_in_a_cell_keeps_the_better_score():
    out = yolo_circles([(155, 55, 20, 0.6), (160, 60, 18, 0.9)], GRID, LAYOUT)
    assert out[1] == (160, 60, 18)


def _lattice(skip=(), stray=()):
    return [(300 + 61.5 * c, 120 + 58 * r + (c % 2) * 3, 24, 0.9) for r in range(10) for c in range(5)
            if (r, c) not in skip] + [(x, y, 20, 0.9) for x, y in stray]


def test_grid_from_centres_survives_missing_corner_and_strays():
    g = yolo_grid(_lattice(skip={(0, 0), (9, 4), (4, 2)}, stray=[(60, 40), (700, 900), (330, 77)]), LAYOUT)
    assert g is not None
    assert abs(g.x0 - 300) < 3 and abs(g.y0 - 120) < 3 and abs(g.px - 61.5) < 1 and abs(g.py - 58) < 1


def test_grid_none_when_too_few_detections():
    assert yolo_grid(_lattice()[:6], LAYOUT) is None


def test_detection_size_comes_from_the_mask_not_the_box():
    import cv2
    import numpy as np
    from types import SimpleNamespace
    from app.inspections.box_count.crosscheck import yolo_detections

    mask = np.zeros((200, 200), np.uint8)
    cv2.ellipse(mask, (100, 100), (40, 36), 0, 0, 360, 1, -1)  # a tilted top: 80 wide, 72 tall
    inst = SimpleNamespace(score=0.9, mask=mask.astype(bool), box=(60, 64, 140, 136))
    counter = SimpleNamespace(min_score=0.5, detect=lambda rgb: [inst])
    (cx, cy, r, score), = yolo_detections(counter, None)
    assert (round(cx), round(cy)) == (100, 100) and r == __import__("pytest").approx((40 * 36) ** 0.5, rel=0.02)
    assert r > 36  # min(w, h) / 2 would give 36


def test_no_grid_still_reports_the_capacitors_yolo_counted():
    import numpy as np
    from types import SimpleNamespace
    from app.inspections.box_count.config import BoxCountSettings, load_box_thresholds
    from app.inspections.box_count.engine_v1 import BoxCountEngine

    def body(x):
        mask = np.zeros((480, 640), bool)
        mask[200:260, x:x + 60] = True
        return SimpleNamespace(score=0.9, mask=mask, box=(x, 200, x + 60, 260))

    counter = SimpleNamespace(min_score=0.6, device="CPU", detect=lambda rgb: [body(40 + 70 * i) for i in range(4)])
    s = BoxCountSettings()
    engine = BoxCountEngine(s, load_box_thresholds(s.thresholds_path), counter=counter, detector="yolo")
    out = engine.inspect(SimpleNamespace(rgb=np.full((480, 640, 3), 128, np.uint8)))
    assert out.decision.status.value == "UNCERTAIN" and out.decision.detected_count == 4  # grid not found, still not a PASS
    assert "YOLO counted 4 of 50 capacitors" in out.decision.reason
