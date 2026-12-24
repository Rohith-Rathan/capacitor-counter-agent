"""Input layer: ImageSource port, upload source, decode-based validation.

Generic on purpose: the working long-edge size is a parameter so other inspections can reuse it.
Images are held in memory only; nothing is written to disk and no image bytes are logged.
"""
from __future__ import annotations

import io
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import BinaryIO, Protocol

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.schemas import ErrorCode

_FORMAT_NAMES = {"JPEG": "jpeg", "PNG": "png", "WEBP": "webp"}


class ImageValidationError(Exception):
    def __init__(self, code: ErrorCode, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ImageLimits:
    max_upload_bytes: int
    max_pixels: int
    min_short_side_px: int
    allowed_formats: tuple[str, ...]


@dataclass(frozen=True)
class ImageFrame:
    """Raw input as delivered by an ImageSource (upload now, camera later)."""

    data: bytes
    source_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    received_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class ValidatedImage:
    rgb: np.ndarray  # H x W x 3, uint8
    width: int
    height: int
    format: str
    full_rgb: np.ndarray | None = None  # higher-resolution copy for zoomed re-reads (None = same as rgb)
    scale: float = 1.0  # working size / full size

    @property
    def full(self) -> np.ndarray:
        return self.rgb if self.full_rgb is None else self.full_rgb


class ImageSource(Protocol):
    def get_frame(self) -> ImageFrame: ...


class UploadSource:
    """POC input adapter: one uploaded file. Replace with a camera source later."""

    def __init__(self, stream: BinaryIO, limits: ImageLimits):
        self._stream = stream
        self._limits = limits

    def get_frame(self) -> ImageFrame:
        data = self._stream.read(self._limits.max_upload_bytes + 1)
        if len(data) > self._limits.max_upload_bytes:
            raise ImageValidationError(
                ErrorCode.FILE_TOO_LARGE,
                f"File is larger than the {self._limits.max_upload_bytes // (1024 * 1024)} MB limit.",
            )
        if not data:
            raise ImageValidationError(ErrorCode.INVALID_IMAGE, "The uploaded file is empty.")
        return ImageFrame(data=data)


def _resize_long_edge(img: Image.Image, long_edge: int) -> Image.Image:
    if max(img.size) <= long_edge:
        return img
    scale = long_edge / max(img.size)
    return img.resize(
        (max(1, round(img.width * scale)), max(1, round(img.height * scale))),
        Image.Resampling.LANCZOS,
    )


def validate_image(
    data: bytes,
    limits: ImageLimits,
    *,
    max_long_edge: int = 1600,
    max_full_edge: int | None = None,
) -> ValidatedImage:
    if len(data) > limits.max_upload_bytes:
        raise ImageValidationError(ErrorCode.FILE_TOO_LARGE, "File is larger than the allowed size.")
    try:
        img = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise ImageValidationError(
            ErrorCode.INVALID_IMAGE, "The file is not a readable image."
        ) from exc

    fmt = _FORMAT_NAMES.get(img.format or "")
    if fmt is None or fmt not in limits.allowed_formats:
        allowed = ", ".join(f.upper() for f in limits.allowed_formats)
        raise ImageValidationError(
            ErrorCode.UNSUPPORTED_TYPE, f"Unsupported image type. Use one of: {allowed}."
        )

    width, height = img.size
    if width * height > limits.max_pixels:
        raise ImageValidationError(ErrorCode.INVALID_IMAGE, "The image has too many pixels.")
    if min(width, height) < limits.min_short_side_px:
        raise ImageValidationError(
            ErrorCode.INVALID_IMAGE,
            f"The image is too small (shorter side under {limits.min_short_side_px} px).",
        )

    try:
        img.load()
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            img = Image.alpha_composite(background, rgba).convert("RGB")
        else:
            img = img.convert("RGB")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise ImageValidationError(
            ErrorCode.INVALID_IMAGE, "The image data is corrupt or truncated."
        ) from exc

    full_img = _resize_long_edge(img, max_full_edge) if max_full_edge else None
    work_img = _resize_long_edge(full_img or img, max_long_edge)
    rgb = np.asarray(work_img, dtype=np.uint8)
    if full_img is None or full_img.size == work_img.size:
        return ValidatedImage(rgb=rgb, width=rgb.shape[1], height=rgb.shape[0], format=fmt)
    full_rgb = np.asarray(full_img, dtype=np.uint8)
    return ValidatedImage(
        rgb=rgb, width=rgb.shape[1], height=rgb.shape[0], format=fmt,
        full_rgb=full_rgb, scale=work_img.width / full_img.width,
    )
