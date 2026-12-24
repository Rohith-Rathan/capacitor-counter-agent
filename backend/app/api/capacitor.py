"""Capacitor inspection endpoints. Wires UploadSource -> engine -> SimulatedOutputAdapter."""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, File, Request, UploadFile

from app.core.config import CapacitorSettings, ConfigError, format_decimal, load_thresholds
from app.core.errors import PipelinePending
from app.core.image_input import UploadSource, validate_image
from app.core.inspection_flow import image_limits, new_inspection_id, run_locked
from app.core.registry import PipelineState
from app.core.schemas import CapacitorConfigView, CapacitorInspectionResult, StageCard
from app.core.stage_images import thumb, to_data_url
from app.inspections.capacitor.engine import CapacitorEngine
from app.inspections.capacitor.locator import build_locator
from app.inspections.capacitor.ocr import PaddleOcrEngine
from app.inspections.capacitor.stages import STEP_INFO

log = logging.getLogger("inspection.capacitor")
router = APIRouter(prefix="/api/inspection/capacitor", tags=["capacitor"])


def build_capacitor_state(settings: CapacitorSettings) -> PipelineState:
    """Load thresholds + models once. Failure leaves the pipeline 'pending'; it never raises."""
    state = PipelineState(name="capacitor")
    try:
        thresholds = load_thresholds(settings.thresholds_path)
        state.meta["thresholds"] = thresholds
        locator = build_locator(settings, thresholds)
        ocr = PaddleOcrEngine(settings)
        state.engine = CapacitorEngine(locator, ocr, settings, thresholds)
        state.ready = True
    except PipelinePending as exc:
        state.pending, state.detail = list(exc.pending), str(exc)
        log.warning("capacitor pipeline pending: %s", exc)
    except ConfigError as exc:
        state.pending, state.detail = ["capacitor_config"], str(exc)
        log.error("capacitor configuration invalid: %s", exc)
    except Exception as exc:  # never let one pipeline stop the app from starting
        state.pending, state.detail = ["capacitor_pipeline_error"], type(exc).__name__
        log.exception("capacitor pipeline failed to start")
    return state


def _stage_cards(validated, validate_ms: float, stages) -> list[StageCard]:
    """Cards numbered from 1 (engine steps 3-9 shown as 1-7). Step 3 (validate_image) runs here, before the engine."""
    title, detail = STEP_INFO[3]
    first = StageCard(
        step=1, title=title, detail=detail, time_ms=round(validate_ms, 1),
        headline=f"{validated.rgb.shape[1]} × {validated.rgb.shape[0]} px, {validated.format}",
        observation=f"Working image is {validated.scale:.0%} of the original size; the original is kept for the "
                    "zoomed re-read in step 6.",
        image=to_data_url(thumb(validated.rgb)[0]))
    return [first] + [StageCard(step=s.step - 2, title=s.title, detail=s.detail, time_ms=s.ms, headline=s.headline,
                                observation=s.observation, image=None if s.image is None else to_data_url(s.image))
                      for s in stages]


@router.post("", response_model=CapacitorInspectionResult)
def inspect_capacitor(request: Request, image: UploadFile = File(...)) -> CapacitorInspectionResult:
    app = request.app
    settings: CapacitorSettings = app.state.settings
    state: PipelineState = app.state.capacitor
    if not state.ready:
        raise PipelinePending(state.pending or ["capacitor_pipeline"],
                              state.detail or "The capacitor inspection pipeline is not ready.")

    started = time.perf_counter()
    inspection_id = new_inspection_id()

    limits = image_limits(settings)
    frame = UploadSource(image.file, limits).get_frame()
    validate_started = time.perf_counter()
    validated = validate_image(frame.data, limits, max_long_edge=settings.max_long_edge,
                               max_full_edge=settings.max_full_edge)
    validate_ms = (time.perf_counter() - validate_started) * 1000
    outcome = run_locked(state, lambda: state.engine.inspect(validated, trace=True), log, inspection_id)

    decision, evidence = outcome.decision, outcome.evidence
    command = app.state.output.send(decision.status)
    thresholds = state.meta["thresholds"]
    result = CapacitorInspectionResult(
        inspection_id=inspection_id,
        status=decision.status,
        expected_value=settings.expected_label,
        detected_value=(f"{format_decimal(decision.detected_value)} MFD"
                        if decision.detected_value is not None else None),
        confidence=decision.confidence,
        reason=decision.reason,
        motor_command=command.command,
        reason_code=decision.reason_code,
        confidence_detail=decision.confidence_detail,
        capacitor_verified=evidence.capacitor_verified,
        thresholds_calibrated=thresholds.calibrated,
        processing_ms=int((time.perf_counter() - started) * 1000),
        stages=_stage_cards(validated, validate_ms, outcome.stages),
    )
    # Log metadata only: never image bytes or file contents.
    log.info("%s status=%s reason=%s passes=%d ms=%d", inspection_id, result.status.value,
             result.reason_code.value, evidence.ocr_passes, result.processing_ms)
    return result


@router.get("/config", response_model=CapacitorConfigView)
def capacitor_config(request: Request) -> CapacitorConfigView:
    settings: CapacitorSettings = request.app.state.settings
    state: PipelineState = request.app.state.capacitor
    thresholds = state.meta.get("thresholds")
    return CapacitorConfigView(
        expected_value=settings.expected_label,
        locator_mode=settings.locator_mode,
        pipeline_ready=state.ready,
        pending=list(state.pending),
        thresholds_calibrated=bool(thresholds and thresholds.calibrated),
        max_upload_bytes=settings.max_upload_bytes,
        allowed_formats=list(settings.allowed_formats),
    )
