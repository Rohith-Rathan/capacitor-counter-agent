"""Box-count inspection endpoints. Wires UploadSource -> BoxCountEngine (v2: YOLO + OpenCV white-cap count) -> SimulatedOutputAdapter."""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, File, Request, UploadFile

from app.core.config import ConfigError
from app.core.errors import PipelinePending
from app.core.image_input import UploadSource, validate_image
from app.core.inspection_flow import image_limits, new_inspection_id, run_locked
from app.core.registry import PipelineState
from app.core.schemas import BOX_FLAG_ORDER, BoxCell, BoxCountConfigView, BoxCountInspectionResult, StageCard
from app.inspections.box_count.config import (
    BoxCountSettings,
    load_box_thresholds,
    reported_calibrated,
)
from app.inspections.box_count.crosscheck import load_counter
from app.inspections.box_count.engine import BoxCountEngine
from app.inspections.box_count.engine_v1 import BoxCountEngine as BoxCountEngineV1
from app.core.stage_images import thumb, to_data_url
from app.inspections.box_count.stages import STEP_INFO

log = logging.getLogger("inspection.box_count")
router = APIRouter(prefix="/api/inspection/box-count", tags=["box-count"])


def build_box_count_state(settings: BoxCountSettings) -> PipelineState:
    """Load thresholds once. Failure leaves the pipeline 'pending'; it never raises."""
    state = PipelineState(name="box_count")
    try:
        thresholds = load_box_thresholds(settings.thresholds_path)
        state.meta["thresholds"] = thresholds
        counter = None  # the YOLO count cross-check stays hidden; YOLO is loaded only as the primary detector
        if settings.detector == "yolo":
            counter = load_counter(settings.weights_path, settings.imgsz, thresholds)
            if counter is None:
                raise PipelinePending(["box_segmenter_weights"], "BOX_DETECTOR=yolo but the YOLO weights did not load")
        state.meta["yolo_crosscheck"] = False
        state.engine = (BoxCountEngine(settings, thresholds, counter=counter) if settings.detector == "yolo"
                        else BoxCountEngineV1(settings, thresholds))  # v2 (YOLO + white-cap check); v1 = OpenCV 5 x 10 grid
        state.ready = True
    except PipelinePending as exc:
        state.pending, state.detail = list(exc.pending), str(exc)
        log.warning("box_count pipeline pending: %s", exc)
    except ConfigError as exc:
        state.pending, state.detail = ["box_count_config"], str(exc)
        log.error("box_count configuration invalid: %s", exc)
    except Exception as exc:  # never let one pipeline stop the app from starting
        state.pending, state.detail = ["box_count_pipeline_error"], type(exc).__name__
        log.exception("box_count pipeline failed to start")
    return state


def _stage_cards(validated, validate_ms: float, stages) -> list[StageCard]:
    """Cards numbered 1..N in the order they ran, whatever the engine's own step keys. validate_image runs here, before the engine."""
    title, detail = STEP_INFO[4]
    first = StageCard(
        step=1, title=title, detail=detail, time_ms=round(validate_ms, 1),
        headline=f"{validated.rgb.shape[1]} × {validated.rgb.shape[0]} px, {validated.format}",
        observation=f"Working image is {validated.scale:.0%} of the original size. Every later step runs on this picture.",
        image=to_data_url(thumb(validated.rgb)[0]))
    return [first] + [StageCard(step=n, title=s.title, detail=s.detail, time_ms=s.ms, headline=s.headline,
                                observation=s.observation, image=None if s.image is None else to_data_url(s.image))
                      for n, s in enumerate(stages, 2)]


def _cells(cells, shape) -> list[BoxCell]:
    """Cells as 0-1 boxes relative to the (EXIF-oriented) working image."""
    h, w = shape[:2]
    clip = lambda v: max(0.0, min(1.0, v))
    return [BoxCell(row=c.row, col=c.col, status=c.status,
                    diameter_mm=None if c.diameter_mm is None else round(c.diameter_mm, 1),
                    shift_mm=None if c.shift_mm is None else round(c.shift_mm, 1),
                    box=(clip(c.box[0] / w), clip(c.box[1] / h), clip(c.box[2] / w), clip(c.box[3] / h)))
            for c in cells]


@router.post("", response_model=BoxCountInspectionResult)
def inspect_box(request: Request, image: UploadFile = File(...)) -> BoxCountInspectionResult:
    app = request.app
    settings: BoxCountSettings = app.state.box_settings
    state: PipelineState = app.state.box_count
    if not state.ready:
        raise PipelinePending(state.pending or ["box_count_pipeline"],
                              state.detail or "The box-count inspection pipeline is not ready.")

    started = time.perf_counter()
    inspection_id = new_inspection_id()

    limits = image_limits(settings)
    frame = UploadSource(image.file, limits).get_frame()
    validate_started = time.perf_counter()
    validated = validate_image(frame.data, limits, max_long_edge=settings.imgsz)
    validate_ms = (time.perf_counter() - validate_started) * 1000
    outcome = run_locked(state, lambda: state.engine.inspect(validated, trace=True), log, inspection_id)

    decision = outcome.decision
    command = app.state.output.send(decision.status)
    flags = [f for f in BOX_FLAG_ORDER if f in outcome.flags]
    result = BoxCountInspectionResult(
        inspection_id=inspection_id,
        status=decision.status,
        expected_value=settings.expected_label,
        detected_value=(f"{decision.detected_count} capacitor{'' if decision.detected_count == 1 else 's'}"
                        if decision.detected_count is not None else None),
        reason=decision.reason,
        motor_command=command.command,
        expected_count=settings.expected_quantity,
        detected_count=decision.detected_count,
        reason_code=decision.reason_code,
        reliable=not flags,
        reliability_flags=flags,
        cells=_cells(outcome.cells, validated.rgb.shape),
        cell_counts=decision.cell_counts,
        detector_verdicts=list(outcome.verdicts),
        stages=_stage_cards(validated, validate_ms, outcome.stages),
        thresholds_calibrated=reported_calibrated(state.meta["thresholds"], settings.expected_quantity),
        processing_ms=int((time.perf_counter() - started) * 1000),
    )
    # Log metadata only: never image bytes or file contents.
    log.info("%s status=%s reason=%s count=%s ms=%d", inspection_id, result.status.value,
             result.reason_code.value, result.detected_count, result.processing_ms)
    return result


@router.get("/config", response_model=BoxCountConfigView)
def box_count_config(request: Request) -> BoxCountConfigView:
    settings: BoxCountSettings = request.app.state.box_settings
    state: PipelineState = request.app.state.box_count
    thresholds = state.meta.get("thresholds")
    return BoxCountConfigView(
        expected_value=settings.expected_label,
        detector="yolo + opencv white-cap check" if settings.detector == "yolo" else "opencv",
        expected_count=settings.expected_quantity,
        pipeline_ready=state.ready,
        pending=list(state.pending),
        thresholds_calibrated=bool(thresholds and reported_calibrated(thresholds, settings.expected_quantity)),
        max_upload_bytes=settings.max_upload_bytes,
        allowed_formats=list(settings.allowed_formats),
    )
