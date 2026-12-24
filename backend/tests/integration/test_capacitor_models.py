"""Real-model tests: these run PaddleOCR. They replace eyeballing results.

Marked `model`; skipped (with a reason) when the OCR model or sample is unavailable.
Images other than the user's sample are rendered here from text with Pillow and then read by the
real OCR - the OCR output is never faked.
"""
import io
import os
from decimal import Decimal

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.core.config import format_decimal
from app.core.image_input import ImageLimits, validate_image
from app.core.schemas import ReasonCode, Status

pytestmark = pytest.mark.model


def limits(settings):
    return ImageLimits(settings.max_upload_bytes, settings.max_pixels, settings.min_short_side_px,
                       settings.allowed_formats)


def inspect(engine, settings, data: bytes):
    image = validate_image(data, limits(settings), max_long_edge=settings.max_long_edge,
                           max_full_edge=settings.max_full_edge)
    return engine.inspect(image)


def font(size):
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def render(lines, size=(1100, 700), text_px=70):
    img = Image.new("RGB", size, (235, 235, 235))
    draw = ImageDraw.Draw(img)
    y = 80
    for line in lines:
        draw.text((90, y), line, fill=(40, 40, 40), font=font(text_px))
        y += int(text_px * 1.6)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ---- the user's real sample ------------------------------------------------------------------
def test_user_sample_is_read_as_pass(real_engine, settings, amcap_bytes):
    out = inspect(real_engine, settings, amcap_bytes)
    d = out.decision
    assert d.status == Status.PASS, (d.reason_code, d.reason, out.evidence.readings)
    assert d.detected_value == Decimal("2.25")
    assert d.confidence is not None and d.confidence >= 0.9
    assert all(r.verified for r in out.evidence.readings)
    assert not out.evidence.capacitor_verified  # ocr_only mode


@pytest.mark.parametrize("degrees", [90, 180, 270])
def test_user_sample_rotated_is_still_read(real_engine, settings, amcap_bytes, degrees):
    rotated = Image.open(io.BytesIO(amcap_bytes)).convert("RGB").rotate(degrees, expand=True)
    d = inspect(real_engine, settings, png(rotated)).decision
    assert d.status == Status.PASS, (degrees, d.reason_code, d.reason)


def test_blurred_sample_never_yields_a_wrong_pass(real_engine, settings, amcap_bytes):
    for radius in (3, 8, 20):
        blurred = Image.open(io.BytesIO(amcap_bytes)).convert("RGB").filter(ImageFilter.GaussianBlur(radius))
        d = inspect(real_engine, settings, png(blurred)).decision
        # heavy blur may legitimately be UNCERTAIN; what must never happen is PASS on a wrong value
        if d.status == Status.PASS:
            assert d.detected_value == Decimal("2.25")
        print(f"blur radius {radius}: {d.status.value} {d.reason_code.value} conf={d.confidence}")


# ---- rendered text read by the real OCR -----------------------------------------------------
def test_rendered_2_25_mfd_passes(real_engine, settings):
    d = inspect(real_engine, settings, render(["2.25 MFD", "440 VAC"])).decision
    assert (d.status, d.detected_value) == (Status.PASS, Decimal("2.25")), (d.reason_code, d.reason)


def test_rendered_3_mfd_fails(real_engine, settings):
    d = inspect(real_engine, settings, render(["3 MFD", "440 VAC"])).decision
    assert (d.status, d.reason_code) == (Status.FAIL, ReasonCode.MISMATCH), (d.reason_code, d.reason)
    assert d.detected_value == Decimal("3")


def test_rendered_other_value_fails(real_engine, settings):
    d = inspect(real_engine, settings, render(["10 MFD", "440 VAC"])).decision
    assert d.status == Status.FAIL and d.detected_value == Decimal("10"), (d.reason_code, d.reason)


def test_rendered_near_miss_is_never_pass(real_engine, settings):
    d = inspect(real_engine, settings, render(["2.5 MFD", "440 VAC"])).decision
    assert d.status != Status.PASS
    assert d.status in (Status.FAIL, Status.UNCERTAIN)


def test_text_without_a_rating_is_uncertain(real_engine, settings):
    d = inspect(real_engine, settings, render(["50 Hz", "440 VAC", "IS 2993"])).decision
    assert (d.status, d.reason_code) == (Status.UNCERTAIN, ReasonCode.SPEC_NOT_FOUND)


def test_blank_image_is_uncertain(real_engine, settings):
    blank = png(Image.new("RGB", (800, 600), (240, 240, 240)))
    d = inspect(real_engine, settings, blank).decision
    assert d.status == Status.UNCERTAIN and d.reason_code in (
        ReasonCode.SPEC_NOT_FOUND, ReasonCode.TIME_BUDGET_EXCEEDED)


def test_random_noise_is_never_pass(real_engine, settings):
    rng = np.random.default_rng(1)
    noise = png(Image.fromarray(rng.integers(0, 255, (600, 800, 3), dtype=np.uint8)))
    assert inspect(real_engine, settings, noise).decision.status != Status.PASS


def test_expected_value_is_configurable_end_to_end(settings, thresholds, real_ocr):
    from dataclasses import replace

    from app.inspections.capacitor.engine import CapacitorEngine
    from app.inspections.capacitor.locator import FullFrameLocator

    three = replace(settings, expected_mfd=Decimal("3"))
    engine = CapacitorEngine(FullFrameLocator(), real_ocr, three, thresholds)
    d = inspect(engine, three, render(["3 MFD", "440 VAC"])).decision
    assert d.status == Status.PASS and format_decimal(d.detected_value) == "3"
