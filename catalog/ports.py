"""Interfaces the service depends on. Adapters implement them; tests can fake them."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:  # Python 3.8+ has Protocol in typing
    from typing import Protocol
except ImportError:  # pragma: no cover
    from typing_extensions import Protocol  # type: ignore

from .domain import CatalogStats, SearchPage, SearchQuery, WorkflowSummary


class WorkflowRepository(Protocol):
    """Read model of the workflow index."""

    def search(self, query: SearchQuery) -> SearchPage: ...

    def get(self, filename: str) -> Optional[WorkflowSummary]: ...

    def by_integrations(self, services: Sequence[str], limit: int, offset: int) -> SearchPage: ...

    def stats(self) -> CatalogStats: ...

    def integrations(self) -> List[Tuple[str, int]]: ...

    def version(self) -> str:
        """Identifier of the current index build (changes when content changes)."""
        ...

    def is_ready(self) -> bool: ...


class WorkflowFileStore(Protocol):
    """Access to the raw workflow JSON files."""

    def path_for(self, relative_path: str) -> Path: ...

    def read_json(self, relative_path: str) -> Dict[str, Any]: ...


class CategorySource(Protocol):
    """Curated categories shipped with the repository (context/*.json)."""

    def categories(self) -> List[str]: ...

    def mappings(self) -> Dict[str, str]: ...
