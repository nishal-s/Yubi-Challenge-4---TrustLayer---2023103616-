"""Centralized exception hierarchy and HTTP error mapping."""

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from app.core.logging import get_correlation_id


class TrustLayerError(Exception):
    """Base domain error for TRUSTLAYER."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ResourceNotFoundError(TrustLayerError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "NOT_FOUND"


class InvalidInputError(TrustLayerError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    error_code = "INVALID_INPUT"


class DuplicateSubmissionError(TrustLayerError):
    status_code = status.HTTP_409_CONFLICT
    error_code = "DUPLICATE_SUBMISSION"


class UnauthorizedActionError(TrustLayerError):
    status_code = status.HTTP_403_FORBIDDEN
    error_code = "FORBIDDEN"


class InvariantViolationError(TrustLayerError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code = "INVARIANT_VIOLATION"


class RateLimitExceededError(TrustLayerError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "RATE_LIMIT_EXCEEDED"


async def trustlayer_exception_handler(request: Request, exc: TrustLayerError) -> JSONResponse:
    """Format TrustLayerError consistently with correlation ID."""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.error_code,
                "message": exc.message,
                "details": exc.details,
                "correlation_id": get_correlation_id(),
            }
        },
    )


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Ensure FastAPI HTTPExceptions include correlation ID."""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": f"HTTP_{exc.status_code}",
                "message": str(exc.detail),
                "details": {},
                "correlation_id": get_correlation_id(),
            }
        },
    )
