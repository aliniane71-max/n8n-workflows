#!/usr/bin/env python3
"""Deprecated facade over the ``catalog`` package.

Kept so that scripts/ and the GitHub Actions that call
``python workflow_db.py --index --force`` keep working. New code should use
``catalog.adapters.indexer.build_index`` and ``SQLiteWorkflowRepository``.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from catalog.adapters.indexer import build_index
from catalog.adapters.sqlite_repository import SQLiteWorkflowRepository
from catalog.config import Settings
from catalog.domain import SERVICE_CATEGORIES, Complexity, SearchQuery, TriggerType, WorkflowSummary


def _as_dict(w: WorkflowSummary) -> Dict[str, Any]:
    return {
        "id": w.id,
        "filename": w.filename,
        "name": w.name,
        "active": w.active,
        "description": w.description,
        "trigger_type": w.trigger_type,
        "complexity": w.complexity,
        "node_count": w.node_count,
        "integrations": list(w.integrations),
        "tags": list(w.tags),
        "created_at": w.created_at,
        "updated_at": w.updated_at,
    }


class WorkflowDatabase:
    def __init__(self, db_path: Optional[str] = None):
        settings = Settings.from_env()
        self.db_path = str(db_path or os.environ.get("WORKFLOW_DB_PATH") or settings.db_path)
        self.workflows_dir = str(settings.workflows_dir)
        if not Path(self.db_path).is_file():
            self.index_all_workflows()
        self._repo = SQLiteWorkflowRepository(Path(self.db_path))

    def index_all_workflows(self, force_reindex: bool = False) -> Dict[str, int]:
        """Always a full rebuild now (about one second for the whole collection)."""
        report = build_index(Path(self.workflows_dir), Path(self.db_path))
        return {"processed": report.indexed, "skipped": 0, "errors": len(report.errors)}

    def search_workflows(
        self,
        query: str = "",
        trigger_filter: str = "all",
        complexity_filter: str = "all",
        active_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        page = self._repo.search(
            SearchQuery(
                text=query,
                trigger=TriggerType(trigger_filter),
                complexity=Complexity(complexity_filter),
                active_only=active_only,
                limit=limit,
                offset=offset,
            )
        )
        return [_as_dict(w) for w in page.items], page.total

    def get_stats(self) -> Dict[str, Any]:
        return dict(self._repo.stats().__dict__)

    def get_service_categories(self) -> Dict[str, List[str]]:
        return {name: list(services) for name, services in SERVICE_CATEGORIES.items()}

    def search_by_category(self, category: str, limit: int = 50, offset: int = 0) -> Tuple[List[Dict[str, Any]], int]:
        page = self._repo.by_integrations(SERVICE_CATEGORIES.get(category, ()), limit, offset)
        return [_as_dict(w) for w in page.items], page.total


def main() -> None:
    parser = argparse.ArgumentParser(description="n8n workflow database (deprecated, use python -m catalog)")
    parser.add_argument("--index", action="store_true", help="index all workflows")
    parser.add_argument("--force", action="store_true", help="kept for compatibility (always full rebuild)")
    parser.add_argument("--search", help="search workflows")
    parser.add_argument("--stats", action="store_true", help="show statistics")
    args = parser.parse_args()

    if args.index:
        settings = Settings.from_env()
        report = build_index(settings.workflows_dir, settings.db_path)
        print(f"Indexed {report.indexed} workflows")
        return

    db = WorkflowDatabase()
    if args.search:
        results, total = db.search_workflows(args.search, limit=10)
        print(f"Found {total} workflows:")
        for w in results:
            print(f"  - {w['name']} ({w['trigger_type']}, {w['node_count']} nodes)")
    elif args.stats:
        for key, value in db.get_stats().items():
            print(f"  {key}: {value}")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
