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
