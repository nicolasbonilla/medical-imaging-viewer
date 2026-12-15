"""
Global exception handlers for FastAPI application.

This module provides centralized exception handling that:
1. Catches all AppException instances
2. Converts them to structured JSON responses
3. Ensures consistent error response format
4. Integrates with logging middleware
5. Handles unexpected exceptions gracefully

Exception handlers are registered in main.py during app initialization.
"""

from typing import Union
from fastapi import Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppException, InternalServerException
from app.core.logging import get_logger

logger = get_logger(__name__)


async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    """
    Handle all custom AppException instances.

    This handler catches all exceptions that inherit from AppException
    and converts them to structured JSON responses.

    Args:
        request: FastAPI Request object
        exc: The AppException instance

    Returns:
        JSONResponse with error details

    Example response:
        {
            "error": {
                "code": "NOT_FOUND",
                "message": "File not found: abc123",
                "details": {
                    "file_id": "abc123"
                }
            }
        }
    """
    return JSONResponse(
        status_code=exc.status_code,
        content=exc.to_dict()
    )


async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError
) -> JSONResponse:
    """
    Handle FastAPI validation errors (Pydantic validation).

    Converts Pydantic validation errors to our standard error format.

    Args:
        request: FastAPI Request object
        exc: RequestValidationError from Pydantic

    Returns:
        JSONResponse with validation error details

    Example response:
        {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Invalid request parameters",
                "details": {
                    "errors": [
                        {
                            "loc": ["body", "file_id"],
                            "msg": "field required",
                            "type": "value_error.missing"
                        }
                    ]
                }
            }
        }
    """
    # Review of PR #70 (PRB-020): a password refused by a model validator (e.g. POST /auth/users with a weak
    # password) made this handler fail — the error's `ctx` holds the ValueError object, which is not JSON — so the
    # client got a 500 instead of the reason; and each error's `input` (the password as typed) was written to the
    # log. Errors are now reduced to location, message and type; `ctx` values become text; `input` is never kept.
    errors = _safe_validation_errors(exc.errors())
    from app.core.logging.middleware import route_template
    logger.warning(
        "Request validation failed",
        extra={
            "path": route_template(request),   # RC-149 (PRB-035 F4a): the template, never the concrete path
            "method": request.method,
            "errors": errors
        }
    )

    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Invalid request parameters",
                "details": {
                    "errors": errors
                }
            }
        }
    )


def _safe_validation_errors(errors) -> list:
    """Validation errors without the submitted values (`input`) and with `ctx` values as text."""
    safe = []
    for e in errors or []:
        item = {"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": str(e.get("type", ""))}
        if isinstance(e.get("ctx"), dict):
            item["ctx"] = {str(k): str(v) for k, v in e["ctx"].items()}
        safe.append(item)
    return safe


async def http_exception_handler(
    request: Request,
    exc: StarletteHTTPException
) -> JSONResponse:
    """
    Handle Starlette HTTP exceptions.

    Converts standard HTTP exceptions to our error format.

    Args:
        request: FastAPI Request object
        exc: StarletteHTTPException

    Returns:
        JSONResponse with error details

    Example response:
        {
            "error": {
                "code": "HTTP_404",
                "message": "Not found",
                "details": {}
            }
        }
    """
    # Log HTTP exception
    logger.warning(
        f"HTTP exception: {exc.status_code}",
        extra={
            "path": request.url.path,
            "method": request.method,
            "status_code": exc.status_code,
            "detail": exc.detail
        }
    )

    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": f"HTTP_{exc.status_code}",
                "message": exc.detail,
                "details": {}
            }
        }
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Handle all unhandled exceptions.

    This is the catch-all handler for any exception not caught by
    other handlers. It logs the full exception and returns a generic
    500 error to the client (without exposing internal details).

    Args:
        request: FastAPI Request object
        exc: Any unhandled Exception

    Returns:
        JSONResponse with generic error message

    Example response:
        {
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
                "details": {}
            }
        }
    """
    # Re-review of PR #70, R5: the response carried the exception type and message in `details`, contrary to this
    # docstring — an exception message can hold internal detail (paths, query text, a connection string). The client
    # now gets the generic message only; type and message stay in the server log below (never the request body).
    internal_error = InternalServerException(
        message="An unexpected error occurred",
        details={}
    )

    # Log with full stack trace
    logger.error(
        "Unhandled exception",
        extra={
            "path": request.url.path,
            "method": request.method,
            "exception_type": type(exc).__name__,
            "exception_message": str(exc)
        },
        exc_info=exc
    )

    return JSONResponse(
        status_code=500,
        content=internal_error.to_dict()
    )


async def voxel_spacing_unavailable_handler(request: Request, exc) -> JSONResponse:
    """Handle RC-024 refusals (CAPA-001 CA-5).

    This is NOT an internal error and must not be reported as one. The study
    genuinely lacks the geometry metadata required for quantitative analysis,
    and the operator can act on that — by re-importing with complete
    DICOM/NIfTI headers. The catch-all handler would replace the actionable
    message with "An unexpected error occurred", which would lead a user to
    file a bug rather than fix their data.

    422 rather than 400: the request is well formed; the referenced resource is
    not analysable.
    """
    logger.warning(
        "Quantitative analysis refused: voxel spacing unavailable",
        extra={"path": str(request.url.path), "reason": str(exc)},
    )
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VOXEL_SPACING_UNAVAILABLE",
                "message": str(exc),
                "details": {
                    "risk_control": "RC-024",
                    "hazard": "HAZ-014",
                },
            }
        },
    )


def register_exception_handlers(app) -> None:
    """
    Register all exception handlers with the FastAPI app.

    This function should be called during app initialization in main.py.

    Args:
        app: FastAPI application instance

    Example:
        from app.core.exception_handlers import register_exception_handlers

        app = FastAPI()
        register_exception_handlers(app)
    """
    # Custom AppException handler (highest priority for our exceptions)
    app.add_exception_handler(AppException, app_exception_handler)

    # Pydantic validation errors
    app.add_exception_handler(RequestValidationError, validation_exception_handler)

    # Starlette HTTP exceptions
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    # RC-024: voxel spacing refusals are a client-actionable condition, not an
    # internal error. Registered before the catch-all so the actionable message
    # survives (CAPA-001 CA-5).
    from app.utils.spacing_utils import VoxelSpacingUnavailableError
    app.add_exception_handler(
        VoxelSpacingUnavailableError, voxel_spacing_unavailable_handler
    )

    # Catch-all for unhandled exceptions (lowest priority)
    app.add_exception_handler(Exception, unhandled_exception_handler)

    logger.info("Exception handlers registered successfully")
