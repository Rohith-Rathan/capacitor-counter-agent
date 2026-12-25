"""TEST-ONLY doubles. They never ship in runtime code and passing tests that use them proves
rules and wiring, NOT recognition accuracy (that comes from the real-model tests)."""
from __future__ import annotations

import io
import time

import cv2
import numpy as np
from PIL import Image

from app.core.config import CapacitorSettings, Thresholds
from app.core.errors import PipelinePending
from app.core.registry import PipelineState
from app.inspections.capacitor.engine import CapacitorEngine
from app.inspections.capacitor.locator import FullFrameLocator
from app.inspections.capacitor.models import CapacitorCandidate, OcrLine
from app.inspections.box_count.config import BoxCountSettings, load_box_thresholds
from app.inspections.box_count.engine_v1 import BoxCountEngine


def line(text: str, score: float = 0.97, x: int = 10, y: int = 10, w: int = 120, h: int = 24) -> OcrLine:
    return OcrLine(text=text, score=score, polygon=((x, y), (x + w, y), (x + w, y + h), (x, y + h)))


class FakeOcr:
    """Returns the same configured lines for every read (optionally slowly or raising)."""

    def __init__(self, lines=(), delay: float = 0.0, error: Exception | None = None):
        self.lines = list(lines)
        self.delay = delay
        self.error = error
        self.calls = 0

    def read(self, rgb: np.ndarray) -> list[OcrLine]:
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.error:
            raise self.error
        return list(self.lines)


class FakeDetector:
    locator_required = True

    def __init__(self, candidates):
        self._candidates = candidates

    def locate(self, rgb):
        return list(self._candidates)


def ready_state(ocr: FakeOcr, settings: CapacitorSettings, thresholds: Thresholds, locator=None) -> PipelineState:
    state = PipelineState(name="capacitor")
    state.engine = CapacitorEngine(locator or FullFrameLocator(), ocr, settings, thresholds)
    state.meta["thresholds"] = thresholds
    state.ready = True
    return state


def pending_state(thresholds: Thresholds, pending=("capacitor_detector_weights",)) -> PipelineState:
    state = PipelineState(name="capacitor", pending=list(pending), detail="Integration pending")
    state.meta["thresholds"] = thresholds
    return state


# --------------------------------------------------------------------------- box-count test helpers
# TEST-ONLY. The box-count engine is real OpenCV, so tests feed it SYNTHETIC top views (white discs on cardboard,
# 5 x 10, with a yellow and a black wire across each top). That proves rules and wiring on clean geometry; it says
# nothing about accuracy on real camera frames (those need calibration on the production camera).
BOX_H, BOX_W, BOX_PITCH = 1000, 600, 49  # 49 px = 28.4 mm, so 1 mm ~ 1.73 px
BOX_R = 24  # px: 27.8 mm diameter, the 28 mm capacitor
_CARDBOARD, _TOP = (150, 112, 72), (205, 208, 214)  # RGB: warm brown, neutral white


def box_scene(missing=(), over=None, x0: int = 70, y0: int = 70, wire_seed: int | None = None) -> np.ndarray:
    """over: {(row, col): (dx_px, dy_px, radius_px)} moves/resizes single capacitors (0-based row/col).
    wire_seed: None keeps the fixed wire directions; an int draws a different deterministic tangle of wires."""
    over = over or {}
    wire = np.random.default_rng(wire_seed).uniform(0, 6.3, (50, 2)) if wire_seed is not None else None
    img = np.zeros((BOX_H, BOX_W, 3), np.uint8)
    img[:] = _CARDBOARD
    for r in range(10):
        for c in range(5):
            if (r, c) in missing:
                continue
            dx, dy, rad = over.get((r, c), (0, 0, BOX_R))
            cx, cy = x0 + c * BOX_PITCH + dx, y0 + r * BOX_PITCH + dy
            cv2.circle(img, (cx, cy), rad, _TOP, -1)
            a, b = ((r * 5 + c) * 0.9, (r * 5 + c) * 0.9 + 2) if wire is None else wire[r * 5 + c]  # wire directions
            cv2.line(img, (cx, cy), (int(cx + 30 * np.cos(a)), int(cy + 30 * np.sin(a))), (230, 200, 20), 4)
            cv2.line(img, (cx, cy), (int(cx + 20 * np.cos(b)), int(cy + 20 * np.sin(b))), (20, 20, 20), 4)
    return img


def box_scene_centred(**scene) -> np.ndarray:
    """box_scene cropped so the middle of the image is the middle of the capacitor tops (for on_belt / belt_video)."""
    return box_scene(**scene)[:583, :337]


def degrade(img: np.ndarray, gain: float = 0.75, shadow: float = 0.25, noise_sd: float = 4.0, seed: int = 0) -> np.ndarray:
    """Dimmer light, a top-to-bottom shadow gradient and sensor noise (lighting variation for synthetic tests)."""
    ramp = 1.0 - shadow * np.linspace(0, 1, img.shape[0])[:, None, None]
    noise = np.random.default_rng(seed).normal(0, noise_sd, img.shape)
    return np.clip(img * gain * ramp + noise, 0, 255).astype(np.uint8)


BELT = (58, 62, 66)  # RGB: dark conveyor belt


def on_belt(box: np.ndarray, frame_hw=(720, 1280), centre=(640.0, 360.0), scale: float = 0.8, angle_deg: float = 0.0,
            seed: int = 0, base: np.ndarray | None = None) -> np.ndarray:
    """A box_scene placed on a belt frame (rotated, scaled, translated, partly outside is allowed). `base` composites
    onto an existing frame so several boxes can share one. Belt texture is noise, so blur checks see real content."""
    h, w = frame_hw
    if base is None:
        base = np.clip(np.array(BELT) + np.random.default_rng(seed).normal(0, 6, (h, w, 3)), 0, 255).astype(np.uint8)
    bh, bw = box.shape[:2]
    m = cv2.getRotationMatrix2D((bw / 2, bh / 2), angle_deg, scale)
    m[:, 2] += np.array(centre) - np.array([bw / 2, bh / 2])
    warped = cv2.warpAffine(box, m, (w, h), flags=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR, borderValue=(0, 0, 0))
    inside = cv2.warpAffine(np.full((bh, bw), 255, np.uint8), m, (w, h), flags=cv2.INTER_NEAREST) > 0
    out = base.copy()
    out[inside] = warped[inside]
    return out


def belt_video(boxes, n_frames: int, fps: float = 15.0, frame_hw=(1080, 1920), noise_sd: float = 2.0, skip=()):  # noise_sd only switches the noise on or off
    """Synthetic conveyor video: yields (frame, timestamp_s). boxes: dicts with `img` (a box_scene), `x0` (centre x at
    t=0, px), `y` (centre y), `speed` (px/s, signed), and optionally `scale` and `angle`. Frame numbers in `skip` are
    dropped (the timestamps keep running, as with a camera that lost frames). Belt and sensor noise are deterministic."""
    belt = on_belt(np.zeros((2, 2, 3), np.uint8), frame_hw, (-99999, -99999))
    for i in range(n_frames):
        if i in skip:
            continue
        t = i / fps
        frame = belt
        for b in boxes:
            frame = on_belt(b["img"], frame_hw, (b["x0"] + b["speed"] * t, b["y"]), b.get("scale", 0.9), b.get("angle", 0.0), base=frame)
        grain = np.random.default_rng(i).integers(-3, 4, frame.shape, dtype=np.int16) if noise_sd else 0  # cheap +-3 level sensor noise
        yield np.clip(frame + grain, 0, 255).astype(np.uint8), t


def box_png(**scene) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(box_scene(**scene)).save(buf, "PNG")
    return buf.getvalue()


def box_ready_state(settings: BoxCountSettings | None = None, engine=None) -> PipelineState:
    """Real BoxCountEngine by default; pass `engine` to inject a failing one."""
    settings = settings or BoxCountSettings(detector="opencv")
    thresholds = load_box_thresholds(settings.thresholds_path)
    state = PipelineState(name="box_count")
    state.engine = engine or BoxCountEngine(settings, thresholds)
    state.meta["thresholds"] = thresholds
    state.ready = True
    return state


class FailingBoxEngine:
    def __init__(self, error: Exception):
        self.error = error

    def inspect(self, image):
        raise self.error


def box_pending_state(pending=("box_count_config",)) -> PipelineState:
    return PipelineState(name="box_count", pending=list(pending), detail="Integration pending")


def png_bytes(size=(320, 240), color=(180, 180, 180), noise: bool = False) -> bytes:
    buf = io.BytesIO()
    if noise:  # incompressible content so the file is genuinely large
        arr = np.random.default_rng(0).integers(0, 256, (size[1], size[0], 3), dtype=np.uint8)
        Image.fromarray(arr).save(buf, "PNG")
    else:
        Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


__all__ = ["FakeOcr", "FakeDetector", "ready_state", "pending_state", "png_bytes", "line",
           "box_scene", "box_scene_centred", "degrade", "on_belt", "belt_video", "box_png", "box_ready_state", "box_pending_state", "FailingBoxEngine", "BOX_PITCH",
           "CapacitorCandidate", "PipelinePending"]
