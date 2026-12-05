"""Shared fixtures: a throwaway index built from the real collection, and API clients."""

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from catalog.api.app import create_app  # noqa: E402
from catalog.config import Settings  # noqa: E402


@pytest.fixture(scope="session")
def settings(tmp_path_factory) -> Settings:
    db_path = tmp_path_factory.mktemp("db") / "workflows.db"
    return Settings.from_env(
        db_path=db_path,
        auto_index=True,  # builds the index from workflows/ (about one second)
        rate_limit_per_minute=0,
        log_level="WARNING",
    )


@pytest.fixture(scope="session")
def client(settings):
    from fastapi.testclient import TestClient

    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def workflow_files():
    return sorted((REPO_ROOT / "workflows").rglob("*.json"))
