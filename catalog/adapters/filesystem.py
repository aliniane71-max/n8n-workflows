"""Filesystem adapters: raw workflow files and curated category files."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..domain import WorkflowNotFound

log = logging.getLogger(__name__)


class FileSystemWorkflowStore:
    """Resolves indexed relative paths inside the workflows directory only."""

    def __init__(self, root: Path):
        self._root = Path(root).resolve()

    def path_for(self, relative_path: str) -> Path:
        path = (self._root / relative_path).resolve()
        # Defense in depth: the path comes from our own index, but never trust it
        try:
            path.relative_to(self._root)
        except ValueError:
            log.error("blocked path outside workflows directory: %s", relative_path)
            raise WorkflowNotFound(relative_path) from None
        if not path.is_file():
            raise WorkflowNotFound(relative_path)
        return path

    def read_json(self, relative_path: str) -> Dict[str, Any]:
        with self.path_for(relative_path).open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}


class JsonCategorySource:
    """Reads context/unique_categories.json and context/search_categories.json once."""

    def __init__(self, context_dir: Path):
        self._dir = Path(context_dir)
        self._lock = threading.Lock()
        self._search_data: Optional[List[Dict[str, Any]]] = None

    def _load(self, name: str) -> Any:
        path = self._dir / name
        if not path.is_file():
            return None
        try:
            with path.open("r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            log.error("cannot read %s: %s", path, exc)
            return None

    def _search_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            if self._search_data is None:
                data = self._load("search_categories.json")
                self._search_data = [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []
            return self._search_data

    def categories(self) -> List[str]:
        unique = self._load("unique_categories.json")
        if isinstance(unique, list) and unique:
            return [str(c) for c in unique]
        found = {entry.get("category") or "Uncategorized" for entry in self._search_entries()}
        return sorted(found) or ["Uncategorized"]

    def mappings(self) -> Dict[str, str]:
        return {
            str(entry["filename"]): entry.get("category") or "Uncategorized"
            for entry in self._search_entries()
            if entry.get("filename")
        }
