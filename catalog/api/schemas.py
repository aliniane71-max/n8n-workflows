"""Public response models. Shapes are kept compatible with static/index.html."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict

from ..domain import CatalogStats, WorkflowSummary


class WorkflowOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: Optional[int] = None
    filename: str
    name: str
    active: bool
    description: str = ""
    trigger_type: str = "Manual"
    complexity: str = "low"
    node_count: int = 0
    integrations: List[str] = []
    tags: List[str] = []
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    @classmethod
    def from_domain(cls, w: WorkflowSummary) -> "WorkflowOut":
        return cls(
            id=w.id,
            filename=w.filename,
            name=w.name,
            active=w.active,
            description=w.description,
            trigger_type=w.trigger_type,
            complexity=w.complexity,
            node_count=w.node_count,
            integrations=list(w.integrations),
            tags=list(w.tags),
            created_at=w.created_at,
            updated_at=w.updated_at,
        )


class SearchResponse(BaseModel):
    workflows: List[WorkflowOut]
    total: int
    page: int
    per_page: int
    pages: int
    query: str
    filters: Dict[str, Any]


class StatsResponse(BaseModel):
    total: int
    active: int
    inactive: int
    triggers: Dict[str, int]
    complexity: Dict[str, int]
    total_nodes: int
    unique_integrations: int
    last_indexed: str

    @classmethod
    def from_domain(cls, s: CatalogStats) -> "StatsResponse":
        return cls(**s.__dict__)


class WorkflowDetailResponse(BaseModel):
    metadata: WorkflowOut
    raw_json: Dict[str, Any]


class DiagramResponse(BaseModel):
    diagram: str


class CategoriesResponse(BaseModel):
    categories: List[str]


class CategoryMappingsResponse(BaseModel):
    mappings: Dict[str, str]


class IntegrationCount(BaseModel):
    name: str
    count: int


class IntegrationsResponse(BaseModel):
    integrations: List[IntegrationCount]
    count: int


class HealthResponse(BaseModel):
    status: str
    version: str
    index_version: Optional[str] = None


class ErrorResponse(BaseModel):
    detail: str
    request_id: Optional[str] = None
