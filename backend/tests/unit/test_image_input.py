import io

import numpy as np
import pytest
from PIL import Image

from app.core.image_input import (
    ImageLimits,
    ImageValidationError,
    UploadSource,
    validate_image,
)
from app.core.schemas import ErrorCode

LIMITS = ImageLimits(
    max_upload_bytes=2 * 1024 * 1024,
    max_pixels=4_000_000,
    min_short_side_px=64,
    allowed_formats=("jpeg", "png", "webp"),
)


def make(fmt, size=(200, 120), color=(200, 30, 30), mode="RGB", **save_kwargs):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, fmt, **save_kwargs)
    return buf.getvalue()


def noise_jpeg(size=(300, 300)):
    rng = np.random.default_rng(0)
    arr = rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "JPEG", quality=95)
    return buf.getvalue()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_valid_formats_accepted(fmt):
    out = validate_image(make(fmt), LIMITS)
    assert out.rgb.shape == (120, 200, 3)
    assert out.format == fmt.lower()


def test_text_renamed_jpg_is_invalid_image():
    with pytest.raises(ImageValidationError) as e:
        validate_image(b"this is definitely not an image", LIMITS)
    assert e.value.code == ErrorCode.INVALID_IMAGE


def test_empty_bytes_invalid():
    with pytest.raises(ImageValidationError) as e:
        validate_image(b"", LIMITS)
    assert e.value.code == ErrorCode.INVALID_IMAGE


def test_truncated_jpeg_is_invalid_image():
    data = noise_jpeg()
    with pytest.raises(ImageValidationError) as e:
        validate_image(data[: len(data) // 2], LIMITS)
    assert e.value.code == ErrorCode.INVALID_IMAGE


def test_gif_is_unsupported_type():
    with pytest.raises(ImageValidationError) as e:
        validate_image(make("GIF", color=(10, 10, 10)), LIMITS)
    assert e.value.code == ErrorCode.UNSUPPORTED_TYPE


def test_bmp_is_unsupported_type():
    with pytest.raises(ImageValidationError) as e:
        validate_image(make("BMP"), LIMITS)
    assert e.value.code == ErrorCode.UNSUPPORTED_TYPE


def test_oversize_payload_rejected():
    small = ImageLimits(1000, LIMITS.max_pixels, 64, LIMITS.allowed_formats)
    with pytest.raises(ImageValidationError) as e:
        validate_image(noise_jpeg(), small)
    assert e.value.code == ErrorCode.FILE_TOO_LARGE


def test_pixel_cap_rejected():
    limits = ImageLimits(LIMITS.max_upload_bytes, 10_000, 64, LIMITS.allowed_formats)
    with pytest.raises(ImageValidationError) as e:
        validate_image(make("PNG", size=(200, 200)), limits)
    assert e.value.code == ErrorCode.INVALID_IMAGE


def test_too_small_rejected_but_minimum_accepted():
    with pytest.raises(ImageValidationError) as e:
        validate_image(make("PNG", size=(63, 300)), LIMITS)
    assert e.value.code == ErrorCode.INVALID_IMAGE
    ok = validate_image(make("PNG", size=(64, 64)), LIMITS)
    assert ok.rgb.shape[:2] == (64, 64)


def test_exif_orientation_applied():
    img = Image.new("RGB", (200, 100), (255, 0, 0))
    exif = img.getexif()
    exif[0x0112] = 6  # rotate 90 CW when displayed
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    out = validate_image(buf.getvalue(), LIMITS)
    assert (out.width, out.height) == (100, 200)


def test_downscale_to_max_long_edge_keeps_aspect():
    out = validate_image(make("PNG", size=(2000, 1000)), LIMITS, max_long_edge=1000)
    assert (out.width, out.height) == (1000, 500)


def test_no_upscale_and_long_edge_is_a_parameter():
    out = validate_image(make("PNG", size=(300, 200)), LIMITS, max_long_edge=1280)
    assert (out.width, out.height) == (300, 200)


def test_transparent_png_composited_on_white():
    data = make("PNG", size=(100, 100), color=(0, 0, 0, 0), mode="RGBA")
    out = validate_image(data, LIMITS)
    assert out.rgb.min() == 255


def test_upload_source_reads_and_caps():
    source = UploadSource(io.BytesIO(make("PNG")), LIMITS)
    frame = source.get_frame()
    assert frame.data.startswith(b"\x89PNG")

    tiny = ImageLimits(10, 4_000_000, 64, LIMITS.allowed_formats)
    with pytest.raises(ImageValidationError) as e:
        UploadSource(io.BytesIO(b"x" * 100), tiny).get_frame()
    assert e.value.code == ErrorCode.FILE_TOO_LARGE

    with pytest.raises(ImageValidationError) as e:
        UploadSource(io.BytesIO(b""), LIMITS).get_frame()
    assert e.value.code == ErrorCode.INVALID_IMAGE


def test_full_resolution_copy_kept_for_zoomed_rereads():
    out = validate_image(make("PNG", size=(2400, 1200)), LIMITS, max_long_edge=1200, max_full_edge=2000)
    assert out.rgb.shape[:2] == (600, 1200)
    assert out.full.shape[:2] == (1000, 2000)
    assert out.scale == pytest.approx(0.6)


def test_full_copy_is_same_array_when_no_downscale_needed():
    out = validate_image(make("PNG", size=(300, 200)), LIMITS, max_long_edge=1000, max_full_edge=2000)
    assert out.full is out.rgb and out.scale == 1.0
