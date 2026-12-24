"""Exception handlers: every failure becomes an InspectionError envelope with no motor command."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import InferenceError, PipelinePending
from app.core.image_input import ImageValidationError
from app.core.limits import inspection_type_for_path
from app.core.schemas import ERROR_HTTP_STATUS, ErrorCode, InspectionError

log = logging.getLogger("inspection")


def error_response(request: Request, code: ErrorCode, message: str) -> JSONResponse:
    body = InspectionError(
        inspection_type=inspection_type_for_path(request.url.path), error_code=code, message=message
    )
    return JSONResponse(status_code=ERROR_HTTP_STATUS[code], content=body.model_dump(mode="json"))


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ImageValidationError)
    async def _image_error(request: Request, exc: ImageValidationError):
        return error_response(request, exc.code, exc.message)

    @app.exception_handler(PipelinePending)
    async def _pending(request: Request, exc: PipelinePending):
        return error_response(request, ErrorCode.PIPELINE_PENDING, str(exc))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return error_response(
            request, ErrorCode.INVALID_REQUEST, "The request must include an 'image' file field."
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api/inspection/"):
            if exc.status_code in (400, 422):
                return error_response(request, ErrorCode.INVALID_REQUEST, "The request could not be read.")
            if exc.status_code == 404:
                return JSONResponse(status_code=404, content={"detail": "Not found"})
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(InferenceError)
    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        # Details go to the log only; the body is generic. Image bytes are never logged.
        log.error("inspection failed: %s", type(exc).__name__, exc_info=exc)
        return error_response(
            request, ErrorCode.INFERENCE_FAILED, "The inspection could not be completed. Please try again."
        )
