"""Shared pytest fixtures: a throwaway, fully indexed database and an API client."""

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))


@pytest.fixture(scope="session")
def indexed_db_path(tmp_path_factory):
    """Index every workflow into a temporary SQLite file (takes about 1 second)."""
    db_path = tmp_path_factory.mktemp("db") / "workflows.db"
    os.environ["WORKFLOW_DB_PATH"] = str(db_path)
    os.chdir(REPO_ROOT)  # the indexer reads the relative "workflows" folder

    from workflow_db import WorkflowDatabase

    WorkflowDatabase(str(db_path)).index_all_workflows(force_reindex=True)
    return db_path


@pytest.fixture(scope="session")
def client(indexed_db_path):
    """FastAPI test client bound to the temporary database."""
    from fastapi.testclient import TestClient

    import api_server

    with TestClient(api_server.app) as test_client:
        yield test_client
