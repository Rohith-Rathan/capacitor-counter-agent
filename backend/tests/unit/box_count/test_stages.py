import numpy as np

from app.core.image_input import ValidatedImage
from app.inspections.box_count.config import BoxCountSettings, load_box_thresholds
from app.inspections.box_count.engine import BoxCountEngine
from tests.fakes import box_scene


def _engine():
    s = BoxCountSettings()
    return BoxCountEngine(s, load_box_thresholds(s.thresholds_path))


def _image(rgb):
    return ValidatedImage(rgb=rgb, width=rgb.shape[1], height=rgb.shape[0], format="png")


def test_trace_gives_steps_5_to_10_with_pictures_and_times():
    out = _engine().inspect(_image(box_scene()), trace=True)
    assert [s.step for s in out.stages] == [5, 6, 7, 8, 9, 10]
    assert all(s.ms >= 0 for s in out.stages)
    assert all(out.stages[i].image is not None for i in (0, 1, 2, 3))  # grid, circles, cells, reliability
    assert out.stages[4].image is None and out.stages[5].headline == "Off"  # verdict has no picture; no YOLO counter


def test_no_trace_records_nothing():
    assert _engine().inspect(_image(box_scene())).stages == ()


def test_no_grid_skips_measuring_but_still_explains():
    out = _engine().inspect(_image(np.zeros((400, 300, 3), np.uint8)), trace=True)
    by = {s.step: s for s in out.stages}
    assert by[5].headline == "No grid found" and by[5].image is not None
    assert by[6].headline == by[7].headline == "Skipped"
    assert by[9].headline.startswith("REVIEW")
