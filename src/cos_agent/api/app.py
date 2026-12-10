"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from cos_agent import __version__
from cos_agent.api import health, jobs, telegram, webhooks
from cos_agent.config import Settings, get_settings
from cos_agent.container import Container, summary
from cos_agent.log import configure_logging, get_logger

log = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = await Container.build(settings)
        app.state.container = container
        log.info("cos-agent started", extra=summary(container))
        try:
            yield
        finally:
            await container.close()

    app = FastAPI(
        title="AFRISINC Chief of Staff",
        version=__version__,
        lifespan=lifespan,
        # No public API docs in production.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    app.include_router(health.router)
    app.include_router(telegram.router)
    app.include_router(webhooks.router)
    app.include_router(jobs.router)
    return app
