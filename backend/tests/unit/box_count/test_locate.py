"""Finding the box in a frame and rectifying it, on SYNTHETIC belt scenes (rotation, scale, position)."""
import cv2
import numpy as np
import pytest

from app.core.image_input import ValidatedImage
from app.inspections.box_count.config import BoxCountSettings, load_box_thresholds
from app.inspections.box_count.engine_v1 import BoxCountEngine
from app.inspections.box_count.grid_segmenter import Grid
from app.inspections.box_count.live import live_layout
from app.inspections.box_count.locate import locate_boxes, rectify
from tests.fakes import box_scene, on_belt

TH = load_box_thresholds(BoxCountSettings().thresholds_path)
LAYOUT = live_layout(TH)
FRAME = (720, 1280)
D_OVER_CELL = TH.cell.diameter_mm / TH.cell.cell_mm
# the capacitor tops are centred in box_scene: (70 + 4*49/2 + 24.5, 70 + 9*49/2 + 24.5) from its corner
TOPS_CENTRE = (70 + 98 + 0.5, 70 + 220.5 + 0.5)


def place(scale, angle, tops_centre, **scene):
    """A box on the belt whose capacitor tops are centred at `tops_centre` (on_belt itself anchors the whole image)."""
    m = cv2.getRotationMatrix2D((300, 500), angle, scale)[:, :2]
    return on_belt(box_scene(**scene), FRAME, tuple(np.array(tops_centre) - m @ (np.array(TOPS_CENTRE) - (300, 500))), scale, angle)


def expected_centre(scale, angle, centre):
    return np.array(centre, float)


@pytest.mark.parametrize("scale, angle, centre", [(1.0, 0, (640, 360)), (1.0, 8, (500, 360)), (0.9, -12, (800, 360)), (1.1, 15, (640, 360))])
def test_box_is_found_at_any_position_scale_and_rotation(scale, angle, centre):
    finds = locate_boxes(place(scale, angle, centre), LAYOUT, TH.live, 4)
    assert len(finds) == 1 and finds[0].complete
    assert np.hypot(*(np.array(finds[0].centre) - expected_centre(scale, angle, centre))) < 4
    assert finds[0].long_px / finds[0].short_px == pytest.approx(2.0, rel=0.06)
    m = cv2.getRotationMatrix2D((0, 0), angle, 1.0)[:, :2]
    assert np.dot(finds[0].axis, m @ [0, 1.0]) > np.cos(np.deg2rad(2))  # row axis follows the box's rotation


@pytest.mark.parametrize("scale, angle", [(0.9, -10), (1.0, 0), (1.1, 12)])
def test_rectified_box_measures_the_same_millimetres_whatever_its_size_and_angle(scale, angle):
    frame = place(scale, angle, (640, 360))
    crop = rectify(frame, locate_boxes(frame, LAYOUT, TH.live, 4)[0], LAYOUT, D_OVER_CELL, TH.live.canonical_pitch_px)
    p = TH.live.canonical_pitch_px
    out = BoxCountEngine(BoxCountSettings(), TH, layout=LAYOUT).inspect(
        ValidatedImage(rgb=crop, width=crop.shape[1], height=crop.shape[0], format="png"),
        Grid(p + p * D_OVER_CELL / 2, p + p * D_OVER_CELL / 2, p, p))
    assert out.decision.status == "PASS"
    assert all(abs(c.diameter_mm - 27.7) < 0.8 for c in out.cells)  # the rendered capacitor is 27.7 mm wide


def test_a_box_cut_by_the_frame_edge_is_found_but_not_complete():
    finds = locate_boxes(place(1.0, 0, (1230, 360)), LAYOUT, TH.live, 4)
    assert len(finds) == 1 and not finds[0].complete


def test_empty_belt_has_no_box_and_two_boxes_are_two_finds():
    assert locate_boxes(on_belt(np.zeros((2, 2, 3), np.uint8), FRAME, (-9999, -9999)), LAYOUT, TH.live, 4) == []
    both = on_belt(box_scene(), FRAME, (1000, 360), 0.9, 0, base=on_belt(box_scene(), FRAME, (300, 360), 0.9, 0))
    assert len(locate_boxes(both, LAYOUT, TH.live, 4)) == 2


def test_a_missing_corner_capacitor_does_not_change_the_rectangle():
    full = locate_boxes(place(1.0, 5, (640, 360)), LAYOUT, TH.live, 4)[0]
    gap = locate_boxes(place(1.0, 5, (640, 360), missing={(0, 0)}), LAYOUT, TH.live, 4)[0]
    assert abs(full.long_px - gap.long_px) < 3 and abs(full.short_px - gap.short_px) < 3
