"""Read-only SQLite FTS5 implementation of the WorkflowRepository port."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

from ..domain import (
    CatalogStats,
    Complexity,
    SearchPage,
    SearchQuery,
    TriggerType,
    WorkflowSummary,
    build_fts_query,
)

_SUMMARY_COLUMNS = (
    "w.id, w.filename, w.relative_path, w.name, w.active, w.description, w.trigger_type, "
    "w.complexity, w.node_count, w.integrations, w.tags, w.created_at, w.updated_at, w.file_hash"
)


def _to_summary(row: sqlite3.Row) -> WorkflowSummary:
    return WorkflowSummary(
        id=row["id"],
        filename=row["filename"],
        relative_path=row["relative_path"],
        name=row["name"],
        active=bool(row["active"]),
        description=row["description"],
        trigger_type=row["trigger_type"],
        complexity=row["complexity"],
        node_count=row["node_count"],
        integrations=tuple(json.loads(row["integrations"] or "[]")),
        tags=tuple(json.loads(row["tags"] or "[]")),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        file_hash=row["file_hash"],
    )


class SQLiteWorkflowRepository:
    """Opens the index read-only (``mode=ro``), so a compromised API cannot alter it.

    A connection is opened per call: it costs tens of microseconds with SQLite,
    keeps the class thread-safe for FastAPI's thread pool, and picks up a newly
    built index (atomic file swap) without restart.
    """

    def __init__(self, db_path: Path):
        self._db_path = Path(db_path)
        self._meta_lock = threading.Lock()
        self._meta_key: Optional[Tuple[int, int]] = None
        self._meta: Dict[str, str] = {}

    # ------------------------------------------------------------------ plumbing

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        uri = f"{self._db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _metadata(self) -> Dict[str, str]:
        """Index build metadata, re-read only when the database file changes."""
        stat = self._db_path.stat()
        key = (stat.st_ino, stat.st_mtime_ns)
        with self._meta_lock:
            if key != self._meta_key:
                with self._connect() as conn:
                    rows = conn.execute("SELECT key, value FROM index_metadata").fetchall()
                self._meta = {row["key"]: row["value"] for row in rows}
                self._meta_key = key
            return self._meta

    def version(self) -> str:
        return self._metadata().get("content_hash", "")[:16] or "unversioned"

    def is_ready(self) -> bool:
        try:
            return int(self._metadata().get("workflow_count", "0")) > 0
        except (OSError, sqlite3.Error, ValueError):
            return False

    # ------------------------------------------------------------------ queries

    def search(self, query: SearchQuery) -> SearchPage:
        conditions: List[str] = []
        params: List[object] = []

        fts = build_fts_query(query.text)
        if fts:
            source = "workflows_fts JOIN workflows w ON w.id = workflows_fts.rowid"
            conditions.append("workflows_fts MATCH ?")
            params.append(fts)
            order = "bm25(workflows_fts), w.id"
        else:
            source = "workflows w"
            order = "w.filename"

        if query.trigger is not TriggerType.ALL:
            conditions.append("w.trigger_type = ?")
            params.append(query.trigger.value)
        if query.complexity is not Complexity.ALL:
            conditions.append("w.complexity = ?")
            params.append(query.complexity.value)
        if query.active_only:
            conditions.append("w.active = 1")

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM {source} {where}", params).fetchone()[0]
            rows = conn.execute(
                f"SELECT {_SUMMARY_COLUMNS} FROM {source} {where} ORDER BY {order} LIMIT ? OFFSET ?",
                params + [query.limit, query.offset],
            ).fetchall()
        return SearchPage(items=tuple(_to_summary(r) for r in rows), total=total)

    def get(self, filename: str) -> Optional[WorkflowSummary]:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {_SUMMARY_COLUMNS} FROM workflows w WHERE w.filename = ?", (filename,)
            ).fetchone()
        return _to_summary(row) if row else None

    def by_integrations(self, services: Sequence[str], limit: int, offset: int) -> SearchPage:
        if not services:
            return SearchPage(items=(), total=0)
        placeholders = ", ".join("?" for _ in services)
        subquery = (
            "SELECT DISTINCT workflow_id FROM workflow_integrations "
            f"WHERE integration IN ({placeholders})"
        )
        with self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM ({subquery})", list(services)).fetchone()[0]
            rows = conn.execute(
                f"SELECT {_SUMMARY_COLUMNS} FROM workflows w WHERE w.id IN ({subquery}) "
                "ORDER BY w.filename LIMIT ? OFFSET ?",
                list(services) + [limit, offset],
            ).fetchall()
        return SearchPage(items=tuple(_to_summary(r) for r in rows), total=total)

    def stats(self) -> CatalogStats:
        with self._connect() as conn:
            total, active, total_nodes = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(active), 0), COALESCE(SUM(node_count), 0) FROM workflows"
            ).fetchone()
            triggers = dict(
                conn.execute("SELECT trigger_type, COUNT(*) FROM workflows GROUP BY trigger_type").fetchall()
            )
            complexity = dict(
                conn.execute("SELECT complexity, COUNT(*) FROM workflows GROUP BY complexity").fetchall()
            )
            unique = conn.execute(
                "SELECT COUNT(DISTINCT integration) FROM workflow_integrations"
            ).fetchone()[0]
        return CatalogStats(
            total=total,
            active=active,
            inactive=total - active,
            triggers=triggers,
            complexity=complexity,
            total_nodes=total_nodes,
            unique_integrations=unique,
            last_indexed=self._metadata().get("built_at", ""),
        )

    def integrations(self) -> List[Tuple[str, int]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT integration, COUNT(*) AS n FROM workflow_integrations "
                "GROUP BY integration ORDER BY n DESC, integration"
            ).fetchall()
        return [(row[0], row[1]) for row in rows]
