"""FastAPI application entry point for TRUSTLAYER."""

import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    agents,
    audio,
    audit,
    auth,
    conversations,
    dashboard,
    health,
    policies,
    reports,
    reviews,
    violations,
)
from app.core.config import get_settings
from app.core.exceptions import (
    TrustLayerError,
    http_exception_handler,
    trustlayer_exception_handler,
)
from app.core.logging import configure_logging, set_correlation_id
from app.core.rate_limit import RateLimitMiddleware
from app.database.init_db import init_database

settings = get_settings()
configure_logging(settings.LOG_LEVEL)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Initializing TRUSTLAYER database and baseline policies...")
    init_database()
    yield
    logger.info("Shutting down TRUSTLAYER API.")


def create_app() -> FastAPI:
    app = FastAPI(
        title="TRUSTLAYER – AI Voice Agent Safety & Compliance Intelligence Platform",
        description="Multi-agent voice-agent safety auditing, deterministic invariant enforcement, and compliance reporting.",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RateLimitMiddleware)

    @app.middleware("http")
    async def correlation_id_middleware(request: Request, call_next):
        cid = set_correlation_id(request.headers.get("X-Correlation-ID"))
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = cid
        return response

    app.add_exception_handler(TrustLayerError, trustlayer_exception_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(conversations.router)
    app.include_router(audio.router)
    app.include_router(dashboard.router)
    app.include_router(violations.router)
    app.include_router(policies.router)
    app.include_router(reviews.router)
    app.include_router(agents.router)
    app.include_router(audit.router)
    app.include_router(reports.router)

    return app


app = create_app()
