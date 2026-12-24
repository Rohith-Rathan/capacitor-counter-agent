"""Application factory. Each inspection pipeline loads independently (one failing never stops another)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Callable

from fastapi import FastAPI

from app.api import box_count, capacitor, health
from app.core.config import CapacitorSettings, ConfigError, load_settings
from app.core.http_errors import install_error_handlers
from app.core.limits import BodySizeLimitMiddleware
from app.core.output_adapter import SimulatedOutputAdapter
from app.core.registry import PipelineState
from app.inspections.box_count.config import BoxCountSettings, load_box_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

MULTIPART_OVERHEAD_BYTES = 64 * 1024


def create_app(
    settings: CapacitorSettings | None = None,
    capacitor_state_factory: Callable[[CapacitorSettings], PipelineState] | None = None,
    box_count_state_factory: Callable[[BoxCountSettings], PipelineState] | None = None,
    box_settings: BoxCountSettings | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    build_capacitor = capacitor_state_factory or capacitor.build_capacitor_state
    build_box = box_count_state_factory or box_count.build_box_count_state
    box_config_error: str | None = None
    if box_settings is None:
        try:
            box_settings = load_box_settings()
        except ConfigError as exc:  # only the box pipeline is affected; fall back to defaults for limits
            box_settings, box_config_error = BoxCountSettings(), str(exc)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.capacitor = build_capacitor(settings)
        if box_config_error is not None:
            app.state.box_count = PipelineState(name="box_count", pending=["box_count_config"],
                                                detail=box_config_error)
        else:
            app.state.box_count = build_box(box_settings)
        yield

    app = FastAPI(title="Capacitor Inspection API (POC / Simulation Mode)", lifespan=lifespan)
    app.state.settings = settings
    app.state.output = SimulatedOutputAdapter()
    app.state.capacitor = PipelineState(name="capacitor", pending=["not_started"])  # until lifespan runs
    app.state.box_settings = box_settings
    app.state.box_count = PipelineState(name="box_count", pending=["not_started"])
    app.add_middleware(BodySizeLimitMiddleware,
                       max_body_bytes=settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(capacitor.router)
    app.include_router(box_count.router)
    return app


app = create_app()
