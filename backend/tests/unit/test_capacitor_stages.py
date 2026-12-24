import numpy as np

from app.core.image_input import ValidatedImage
from app.inspections.capacitor.engine import CapacitorEngine
from app.inspections.capacitor.locator import FullFrameLocator
from tests.fakes import FakeOcr, line


def _engine(ocr, settings, thresholds):
    return CapacitorEngine(FullFrameLocator(), ocr, settings, thresholds)


def _image():
    rgb = np.full((300, 400, 3), 200, np.uint8)
    return ValidatedImage(rgb=rgb, width=400, height=300, format="png")


def test_trace_gives_steps_4_to_9_with_times(settings, thresholds):
    engine = _engine(FakeOcr([line("2.25 MFD")]), settings, thresholds)
    out = engine.inspect(_image(), trace=True)
    assert [s.step for s in out.stages] == [4, 5, 6, 7, 8, 9]
    by = {s.step: s for s in out.stages}
    assert by[7].headline == "MFD found: 2.25 MFD" and by[7].image is not None
    assert by[8].headline == "Confirmed" and by[9].headline.startswith("PASS")
    assert all(s.ms >= 0 for s in out.stages)


def test_nothing_readable_explains_and_skips_confirmation(settings, thresholds):
    out = _engine(FakeOcr([line("hello")]), settings, thresholds).inspect(_image(), trace=True)
    by = {s.step: s for s in out.stages}
    assert by[7].headline == "No MFD value found" and by[8].headline == "Skipped"
    assert by[9].headline == "REVIEW"


def test_no_trace_records_nothing(settings, thresholds):
    assert _engine(FakeOcr([line("2.25 MFD")]), settings, thresholds).inspect(_image()).stages == ()
