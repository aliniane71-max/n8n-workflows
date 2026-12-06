"""Indexer, repository and service tests on small synthetic collections."""

import json
from pathlib import Path

import pytest

from catalog.adapters.filesystem import FileSystemWorkflowStore
from catalog.adapters.indexer import build_index
from catalog.adapters.sqlite_repository import SQLiteWorkflowRepository
from catalog.cache import TTLCache
from catalog.domain import InvalidFilename, SearchQuery, TriggerType, WorkflowNotFound
from catalog.service import CatalogService


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


@pytest.fixture
def collection(tmp_path):
    root = tmp_path / "workflows"
    _write(root / "Telegram" / "0001_Telegram_Bot.json", {
        "name": "Telegram Bot",
        "active": True,
        "nodes": [{"id": "1", "name": "Hook", "type": "n8n-nodes-base.webhook"},
                  {"id": "2", "name": "Send", "type": "n8n-nodes-base.telegram"}],
        "connections": {"Hook": {"main": [[{"node": "Send"}]]}},
    })
    _write(root / "Slack" / "0002_Slack_Alert.json", {
        "name": "Slack Alert", "active": "false",
        "nodes": [{"name": "Cron", "type": "n8n-nodes-base.cron"}, {"name": "Post", "type": "n8n-nodes-base.slack"}],
        "connections": {},
    })
    _write(root / "Broken" / "0003_Broken.json", "{not json")
    _write(root / "Bad" / "bad name (1).json", {"name": "x", "nodes": [], "connections": {}})
    _write(root / "Zdup" / "0001_Telegram_Bot.json", {"name": "dup", "nodes": [], "connections": {}})
    return root


@pytest.fixture
def repo(collection, tmp_path):
    db = tmp_path / "db" / "index.db"
    report = build_index(collection, db)
    assert report.indexed == 2
    reasons = " ".join(reason for _, reason in report.errors)
    assert "invalid JSON" in reasons and "file name" in reasons and "duplicate" in reasons
    return SQLiteWorkflowRepository(db)


def test_index_content(repo):
    stats = repo.stats()
    assert (stats.total, stats.active, stats.inactive) == (2, 1, 1)
    assert stats.triggers == {"Webhook": 1, "Scheduled": 1}
    assert stats.last_indexed and repo.is_ready()
    assert dict(repo.integrations()) == {"Slack": 1, "Telegram": 1, "Webhook": 1}


def test_search_filters_and_pagination(repo):
    assert repo.search(SearchQuery(text="telegr")).total == 1
    assert repo.search(SearchQuery(trigger=TriggerType.SCHEDULED)).items[0].filename == "0002_Slack_Alert.json"
    assert repo.search(SearchQuery(active_only=True)).total == 1
    page = repo.search(SearchQuery(limit=1, offset=1))
    assert page.total == 2 and len(page.items) == 1
    assert repo.search(SearchQuery(text='" OR NEAR(')).total == 0  # no FTS syntax error


def test_get_and_category(repo):
    assert repo.get("0001_Telegram_Bot.json").relative_path == "Telegram/0001_Telegram_Bot.json"
    assert repo.get("missing.json") is None
    assert repo.by_integrations(["Slack", "Telegram"], 10, 0).total == 2


def test_repository_is_read_only(repo, tmp_path):
    import sqlite3

    with repo._connect() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM workflows")


def test_rebuild_changes_version_atomically(collection, tmp_path):
    db = tmp_path / "v.db"
    build_index(collection, db)
    repo = SQLiteWorkflowRepository(db)
    before = repo.version()
    _write(collection / "New" / "0004_New.json", {"name": "n", "nodes": [], "connections": {}})
    build_index(collection, db)
    assert repo.version() != before
    assert not db.with_name(db.name + ".building").exists()


def test_file_store_refuses_escape(collection):
    store = FileSystemWorkflowStore(collection)
    assert store.read_json("Telegram/0001_Telegram_Bot.json")["name"] == "Telegram Bot"
    with pytest.raises(WorkflowNotFound):
        store.path_for("../../etc/passwd")


# --------------------------------------------------------------------------- service


class _CountingRepo:
    def __init__(self, inner):
        self.inner, self.calls, self._version = inner, 0, "v1"

    def version(self):
        return self._version

    def get(self, filename):
        self.calls += 1
        return self.inner.get(filename)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_service_caches_per_index_version(repo, collection):
    counting = _CountingRepo(repo)
    service = CatalogService(counting, FileSystemWorkflowStore(collection), categories=None, cache=TTLCache(100, 60))
    for _ in range(3):
        service.get_workflow("0001_Telegram_Bot.json")
    assert counting.calls == 1
    counting._version = "v2"  # a new index was deployed
    service.get_workflow("0001_Telegram_Bot.json")
    assert counting.calls == 2


def test_service_validates_before_touching_storage(repo, collection):
    counting = _CountingRepo(repo)
    service = CatalogService(counting, FileSystemWorkflowStore(collection), categories=None, cache=TTLCache(0, 0))
    with pytest.raises(InvalidFilename):
        service.get_workflow("../secret.json")
    assert counting.calls == 0
    with pytest.raises(WorkflowNotFound):
        service.get_workflow("0999_Missing.json")
    _, diagram = service.get_diagram("0001_Telegram_Bot.json")
    assert "-->" in diagram
