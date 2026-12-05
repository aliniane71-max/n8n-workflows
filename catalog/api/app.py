"""Composition root: wires adapters into the service and builds the FastAPI app.

    uvicorn catalog.api.app:create_app --factory
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.encoders import jsonable_encoder

from .. import __version__
from ..adapters.filesystem import FileSystemWorkflowStore, JsonCategorySource
from ..adapters.indexer import build_index
from ..adapters.sqlite_repository import SQLiteWorkflowRepository
from ..cache import TTLCache
from ..config import Settings
from ..domain import CatalogError, InvalidFilename, WorkflowNotFound
from ..service import CatalogService
from .routes import optional_static_index, router
from .security import FixedWindowRateLimiter, HttpGuardMiddleware

log = logging.getLogger("catalog")

_STATUS_BY_ERROR = {InvalidFilename: 400, WorkflowNotFound: 404}


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def build_service(settings: Settings) -> CatalogService:
    """Create adapters and the service. Builds the index first if allowed and missing."""
    if not settings.db_path.is_file():
        if not settings.auto_index:
            raise RuntimeError(
                f"index not found at {settings.db_path}; run `python -m catalog index` "
                "(done at image build time in production)"
            )
        log.info("index missing, building it from %s", settings.workflows_dir)
        build_index(settings.workflows_dir, settings.db_path)

    return CatalogService(
        repository=SQLiteWorkflowRepository(settings.db_path),
        files=FileSystemWorkflowStore(settings.workflows_dir),
        categories=JsonCategorySource(settings.context_dir),
        cache=TTLCache(settings.cache_max_entries, settings.cache_ttl_seconds),
    )


def create_app(settings: Optional[Settings] = None, service: Optional[CatalogService] = None) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)
    service = service or build_service(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if service.is_ready():
            log.info("catalog %s ready, index %s", __version__, service.version)
        else:
            log.warning("catalog started with an empty or unreadable index")
        yield

    app = FastAPI(
        title="n8n Workflow Catalog API",
        description="Search and download n8n workflow templates.",
        version=__version__,
        lifespan=lifespan,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.service = service

    # Middleware order: the last added runs first on the request
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,  # the API uses no cookies or auth headers
        allow_methods=["GET"],
        allow_headers=["Content-Type", "If-None-Match"],
        expose_headers=["ETag", "X-Request-ID"],
        max_age=600,
    )
    # Added last = outermost: every response (even CORS preflight, 429, 500) gets its headers
    app.add_middleware(HttpGuardMiddleware, limiter=FixedWindowRateLimiter(settings.rate_limit_per_minute))

    def _request_id(request: Request) -> Optional[str]:
        return getattr(request.state, "request_id", None)

    @app.exception_handler(CatalogError)
    async def catalog_error(request: Request, exc: CatalogError):
        status = next((code for cls, code in _STATUS_BY_ERROR.items() if isinstance(exc, cls)), 400)
        return JSONResponse(
            status_code=status,
            content={"detail": exc.public_message, "request_id": _request_id(request)},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Keep FastAPI's field-level details but never echo the raw input back
        errors = [{k: v for k, v in e.items() if k in ("loc", "msg", "type")} for e in exc.errors()]
        return JSONResponse(
            status_code=422,
            content=jsonable_encoder({"detail": errors, "request_id": _request_id(request)}),
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        log.exception("unhandled error on %s %s rid=%s", request.method, request.url.path, _request_id(request))
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": _request_id(request)},
        )

    app.include_router(router)

    index_html = optional_static_index(settings.static_dir)

    @app.get("/", include_in_schema=False)
    def root():
        if index_html:
            return FileResponse(index_html)
        return HTMLResponse("<h1>n8n Workflow Catalog</h1><p>See <a href='/docs'>/docs</a>.</p>")

    if settings.static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(settings.static_dir)), name="static")

    return app
