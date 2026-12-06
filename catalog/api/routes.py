"""HTTP endpoints. Thin: parse input, call the service, shape the response.

Handlers that touch SQLite or files are plain ``def`` on purpose: FastAPI runs
them in a thread pool, so a slow query (worst case measured ~5 ms) never stalls
the event loop, and sqlite3 releases the GIL while it works. Measured cost: about
20% less throughput per process on uncached searches than ``async def`` (which
blocks the loop). Handlers that do no I/O (``/health``, ``get_service``) are
``async def`` so liveness never waits on a saturated thread pool.
"""

from __future__ import annotations

import hashlib
from typing import Callable, Optional

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from .. import __version__
from ..domain import Complexity, SearchQuery, TriggerType
from ..service import CatalogService
from .schemas import (
    CategoriesResponse,
    CategoryMappingsResponse,
    DiagramResponse,
    HealthResponse,
    IntegrationCount,
    IntegrationsResponse,
    SearchResponse,
    StatsResponse,
    WorkflowDetailResponse,
    WorkflowOut,
)

router = APIRouter()

MAX_PAGE = 1000  # bounds OFFSET; deep pagination is a scraping pattern, not a UI one
FILENAME = Path(..., min_length=6, max_length=205, description="Workflow file name, e.g. 0001_x.json")


async def get_service(request: Request) -> CatalogService:
    # async on purpose: a sync dependency costs one extra thread-pool hop per request
    return request.app.state.service


def cached_json(request: Request, build: Callable[[], BaseModel], validator: str) -> Response:
    """JSON response with a strong ETag; answers 304 when the client copy is current.

    Data only changes when a new index is deployed, so the ETag derives from the
    index version (or the file hash) and is known *before* any work: a 304 costs
    no query and no serialization. ``build`` runs only when a body is needed, and
    pydantic's native serializer is ~10x cheaper than ``jsonable_encoder``.
    """
    etag = '"' + hashlib.sha256(validator.encode()).hexdigest()[:32] + '"'
    max_age = request.app.state.settings.http_max_age
    headers = {"ETag": etag, "Cache-Control": f"public, max-age={max_age}, stale-while-revalidate=86400"}
    if etag in [tag.strip() for tag in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(build().model_dump_json(), media_type="application/json", headers=headers)


def _search_body(page_obj, page: int, per_page: int, query: str, filters: dict) -> SearchResponse:
    total = page_obj.total
    return SearchResponse(
        workflows=[WorkflowOut.from_domain(w) for w in page_obj.items],
        total=total,
        page=page,
        per_page=per_page,
        pages=(total + per_page - 1) // per_page,
        query=query,
        filters=filters,
    )


def _list_validator(service: CatalogService, request: Request) -> str:
    return f"{service.version}|{request.url.path}|{request.url.query}"


# --------------------------------------------------------------------------- probes


@router.get("/health", response_model=HealthResponse, tags=["ops"])
async def health() -> HealthResponse:
    """Liveness: the process answers. Never touches the database."""
    return HealthResponse(status="healthy", version=__version__)


@router.get("/ready", response_model=HealthResponse, tags=["ops"], responses={503: {}})
def ready(service: CatalogService = Depends(get_service)):
    """Readiness: the index is present and not empty."""
    if not service.is_ready():
        return JSONResponse(status_code=503, content={"status": "not ready", "version": __version__})
    return HealthResponse(status="ready", version=__version__, index_version=service.version)


# --------------------------------------------------------------------------- catalog


@router.get("/api/stats", response_model=StatsResponse, tags=["catalog"])
def stats(request: Request, service: CatalogService = Depends(get_service)):
    return cached_json(request, lambda: StatsResponse.from_domain(service.stats()), f"{service.version}|stats")


@router.get("/api/workflows", response_model=SearchResponse, tags=["catalog"])
def search_workflows(
    request: Request,
    q: str = Query("", max_length=200, description="Words to search (prefix match, all words required)"),
    trigger: TriggerType = Query(TriggerType.ALL),
    complexity: Complexity = Query(Complexity.ALL),
    active_only: bool = Query(False),
    page: int = Query(1, ge=1, le=MAX_PAGE),
    per_page: int = Query(20, ge=1, le=100),
    service: CatalogService = Depends(get_service),
):
    query = SearchQuery(
        text=q,
        trigger=trigger,
        complexity=complexity,
        active_only=active_only,
        limit=per_page,
        offset=(page - 1) * per_page,
    )
    filters = {"trigger": trigger.value, "complexity": complexity.value, "active_only": active_only}
    return cached_json(
        request,
        lambda: _search_body(service.search(query), page, per_page, q, filters),
        _list_validator(service, request),
    )


# Declared before /api/workflows/{filename}/... so "category" is never read as a file name
@router.get("/api/workflows/category/{category}", response_model=SearchResponse, tags=["catalog"])
def search_by_category(
    request: Request,
    category: str = Path(..., max_length=64),
    page: int = Query(1, ge=1, le=MAX_PAGE),
    per_page: int = Query(20, ge=1, le=100),
    service: CatalogService = Depends(get_service),
):
    return cached_json(
        request,
        lambda: _search_body(
            service.search_by_category(category, limit=per_page, offset=(page - 1) * per_page),
            page, per_page, f"category:{category}", {"category": category},
        ),
        _list_validator(service, request),
    )


@router.get("/api/workflows/{filename}", response_model=WorkflowDetailResponse, tags=["workflow"])
def workflow_detail(request: Request, filename: str = FILENAME, service: CatalogService = Depends(get_service)):
    summary = service.get_workflow(filename)  # cheap, cached: gives the ETag before reading the file

    def build() -> WorkflowDetailResponse:
        current, raw = service.get_workflow_json(filename)
        return WorkflowDetailResponse(metadata=WorkflowOut.from_domain(current), raw_json=raw)

    return cached_json(request, build, f"detail|{summary.file_hash}")


@router.get("/api/workflows/{filename}/download", tags=["workflow"])
def workflow_download(request: Request, filename: str = FILENAME, service: CatalogService = Depends(get_service)):
    summary, path = service.get_workflow_path(filename)
    return FileResponse(
        str(path),
        media_type="application/json",
        filename=summary.filename,
        headers={"Cache-Control": f"public, max-age={request.app.state.settings.http_max_age}"},
    )


@router.get("/api/workflows/{filename}/diagram", response_model=DiagramResponse, tags=["workflow"])
def workflow_diagram(request: Request, filename: str = FILENAME, service: CatalogService = Depends(get_service)):
    summary = service.get_workflow(filename)
    return cached_json(
        request, lambda: DiagramResponse(diagram=service.get_diagram(filename)[1]), f"diagram|{summary.file_hash}"
    )


@router.get("/api/integrations", response_model=IntegrationsResponse, tags=["catalog"])
def integrations(request: Request, service: CatalogService = Depends(get_service)):
    def build() -> IntegrationsResponse:
        items = [IntegrationCount(name=name, count=count) for name, count in service.integrations()]
        return IntegrationsResponse(integrations=items, count=len(items))

    return cached_json(request, build, f"{service.version}|integrations")


@router.get("/api/categories", response_model=CategoriesResponse, tags=["catalog"])
def categories(request: Request, service: CatalogService = Depends(get_service)):
    return cached_json(
        request, lambda: CategoriesResponse(categories=service.categories()), f"{service.version}|categories"
    )


@router.get("/api/category-mappings", response_model=CategoryMappingsResponse, tags=["catalog"])
def category_mappings(request: Request, service: CatalogService = Depends(get_service)):
    return cached_json(
        request, lambda: CategoryMappingsResponse(mappings=service.category_mappings()), f"{service.version}|mappings"
    )


def optional_static_index(static_dir) -> Optional[str]:
    index = static_dir / "index.html"
    return str(index) if index.is_file() else None
