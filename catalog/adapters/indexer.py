"""Build the SQLite index from the workflow files (the only write path).

The index is built into a temporary file and swapped in with an atomic rename,
so readers never see a half-built database. In production the index is built
once at image build time and the container filesystem stays read-only.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple

from ..analysis import summarize_workflow
from ..domain import WorkflowRecord, is_valid_filename
from .schema import SCHEMA_SQL, SCHEMA_VERSION

log = logging.getLogger(__name__)


@dataclass
class IndexReport:
    indexed: int = 0
    errors: List[Tuple[str, str]] = field(default_factory=list)  # (relative path, reason)
    content_hash: str = ""
    built_at: str = ""


def read_workflow(path: Path, workflows_dir: Path) -> WorkflowRecord:
    """Parse and analyse one workflow file. Raises ValueError on invalid content."""
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("top-level JSON value is not an object")

    relative = path.relative_to(workflows_dir)
    meta = summarize_workflow(data, path.name)
    return WorkflowRecord(
        filename=path.name,
        relative_path=relative.as_posix(),
        folder=relative.parts[0] if len(relative.parts) > 1 else "",
        file_hash=hashlib.sha256(raw).hexdigest(),
        file_size=len(raw),
        **meta,
    )


def _insert(conn: sqlite3.Connection, record: WorkflowRecord) -> None:
    cursor = conn.execute(
        """
        INSERT INTO workflows (
            filename, relative_path, folder, name, workflow_id, active, description,
            trigger_type, complexity, node_count, integrations, tags,
            created_at, updated_at, file_hash, file_size
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record.filename,
            record.relative_path,
            record.folder,
            record.name,
            record.workflow_id,
            int(record.active),
            record.description,
            record.trigger_type,
            record.complexity,
            record.node_count,
            json.dumps(list(record.integrations), ensure_ascii=False),
            json.dumps(list(record.tags), ensure_ascii=False),
            record.created_at,
            record.updated_at,
            record.file_hash,
            record.file_size,
        ),
    )
    conn.executemany(
        "INSERT INTO workflow_integrations (workflow_id, integration) VALUES (?, ?)",
        [(cursor.lastrowid, name) for name in record.integrations],
    )


def build_index(workflows_dir: Path, db_path: Path) -> IndexReport:
    """Index every ``*.json`` below ``workflows_dir`` into ``db_path`` (replaced atomically).

    Files that cannot be indexed (invalid JSON, unsafe name, duplicate name) are
    skipped and listed in the report; they never abort the build.
    """
    workflows_dir = Path(workflows_dir).resolve()
    db_path = Path(db_path)
    if not workflows_dir.is_dir():
        raise FileNotFoundError(f"workflows directory not found: {workflows_dir}")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_name(db_path.name + ".building")
    if tmp_path.exists():
        tmp_path.unlink()

    report = IndexReport()
    content_digest = hashlib.sha256()
    seen: set = set()

    conn = sqlite3.connect(str(tmp_path))
    try:
        # Temporary file + atomic rename: durability settings can be relaxed safely
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.executescript(SCHEMA_SQL)

        for path in sorted(workflows_dir.rglob("*.json")):
            relative = path.relative_to(workflows_dir).as_posix()
            if not is_valid_filename(path.name):
                report.errors.append((relative, "file name does not match [A-Za-z0-9_-]+.json"))
                continue
            if path.name in seen:
                report.errors.append((relative, "duplicate file name"))
                continue
            try:
                record = read_workflow(path, workflows_dir)
            except (OSError, ValueError) as exc:
                report.errors.append((relative, str(exc)))
                continue
            seen.add(path.name)
            _insert(conn, record)
            content_digest.update(f"{record.relative_path}:{record.file_hash}\n".encode())
            report.indexed += 1

        conn.execute("INSERT INTO workflows_fts (workflows_fts) VALUES ('rebuild')")
        report.content_hash = content_digest.hexdigest()
        report.built_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        conn.executemany(
            "INSERT INTO index_metadata (key, value) VALUES (?, ?)",
            [
                ("schema_version", SCHEMA_VERSION),
                ("built_at", report.built_at),
                ("workflow_count", str(report.indexed)),
                ("content_hash", report.content_hash),
            ],
        )
        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()

    os.replace(tmp_path, db_path)
    for relative, reason in report.errors:
        log.warning("not indexed: %s (%s)", relative, reason)
    log.info("indexed %d workflows into %s (%d skipped)", report.indexed, db_path, len(report.errors))
    return report
