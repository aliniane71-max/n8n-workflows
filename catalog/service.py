"""Use cases of the catalog. Depends on ports only, never on SQLite or FastAPI."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple, TypeVar

from .cache import TTLCache
from .diagram import generate_mermaid_diagram
from .domain import (
    SERVICE_CATEGORIES,
    CatalogStats,
    SearchPage,
    SearchQuery,
    WorkflowNotFound,
    WorkflowSummary,
    validate_filename,
)
from .ports import CategorySource, WorkflowFileStore, WorkflowRepository

T = TypeVar("T")


class CatalogService:
    """Read-only use cases. Results are cached per index version.

    Raw workflow JSON is deliberately not cached: files are served from the OS
    page cache and caching them here would multiply memory per worker.
    """

    def __init__(
        self,
        repository: WorkflowRepository,
        files: WorkflowFileStore,
        categories: CategorySource,
        cache: TTLCache,
    ):
        self._repo = repository
        self._files = files
        self._categories = categories
        self._cache = cache

    @property
    def version(self) -> str:
        return self._repo.version()

    def is_ready(self) -> bool:
        return self._repo.is_ready()

    def _cached(self, key: Tuple[Any, ...], factory: Callable[[], T]) -> T:
        return self._cache.get_or_set((self.version,) + key, factory)

    # ------------------------------------------------------------------ search

    def search(self, query: SearchQuery) -> SearchPage:
        return self._cached(("search", query), lambda: self._repo.search(query))

    def search_by_category(self, category: str, limit: int, offset: int) -> SearchPage:
        services = SERVICE_CATEGORIES.get(category)
        if not services:
            return SearchPage(items=(), total=0)
        return self._cached(
            ("category", category, limit, offset),
            lambda: self._repo.by_integrations(services, limit, offset),
        )

    # ------------------------------------------------------------------ one workflow

    def get_workflow(self, filename: str) -> WorkflowSummary:
        validate_filename(filename)
        summary = self._cached(("workflow", filename), lambda: self._repo.get(filename))
        if summary is None:
            raise WorkflowNotFound(filename)
        return summary

    def get_workflow_json(self, filename: str) -> Tuple[WorkflowSummary, Dict[str, Any]]:
        summary = self.get_workflow(filename)
        return summary, self._files.read_json(summary.relative_path)

    def get_workflow_path(self, filename: str) -> Tuple[WorkflowSummary, Path]:
        summary = self.get_workflow(filename)
        return summary, self._files.path_for(summary.relative_path)

    def get_diagram(self, filename: str) -> Tuple[WorkflowSummary, str]:
        summary = self.get_workflow(filename)

        def build() -> str:
            raw = self._files.read_json(summary.relative_path)
            return generate_mermaid_diagram(raw.get("nodes", []), raw.get("connections", {}))

        return summary, self._cached(("diagram", filename), build)

    # ------------------------------------------------------------------ aggregates

    def stats(self) -> CatalogStats:
        return self._cached(("stats",), self._repo.stats)

    def integrations(self) -> List[Tuple[str, int]]:
        return self._cached(("integrations",), self._repo.integrations)

    def categories(self) -> List[str]:
        return self._cached(("categories",), self._categories.categories)

    def category_mappings(self) -> Dict[str, str]:
        return self._cached(("category_mappings",), self._categories.mappings)
