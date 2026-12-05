"""End-to-end API tests against the real workflow collection."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from catalog.api.app import create_app
from catalog.cache import TTLCache
from catalog.config import Settings
from catalog.domain import CatalogStats
from catalog.service import CatalogService

WIRED_WORKFLOW = "9001_Scalable_Webhook_Orchestrator_Webhook.json"  # one of 4 with valid links


# --------------------------------------------------------------------------- probes and stats


def test_health_and_ready(client):
    assert client.get("/health").json()["status"] == "healthy"
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["index_version"]


def test_stats_match_files_on_disk(client, workflow_files):
    body = client.get("/api/stats").json()
    assert body["total"] == len(workflow_files)
    assert body["active"] + body["inactive"] == body["total"]
    assert body["last_indexed"]  # build time, no longer "now"


def test_integrations_endpoint_is_populated(client):
    body = client.get("/api/integrations").json()
    assert body["count"] == client.get("/api/stats").json()["unique_integrations"]
    assert body["integrations"][0]["count"] >= body["integrations"][-1]["count"]


# --------------------------------------------------------------------------- search


def test_search_finds_telegram_workflows(client):
    body = client.get("/api/workflows", params={"q": "telegram", "per_page": 5}).json()
    assert body["total"] > 0
    assert 0 < len(body["workflows"]) <= 5
    assert body["pages"] == -(-body["total"] // 5)


def test_search_matches_word_prefixes(client):
    assert client.get("/api/workflows", params={"q": "telegr"}).json()["total"] > 0


@pytest.mark.parametrize("q", ['"', "NEAR(", "a OR", "-x", "filename:x", "*", "'; DROP TABLE workflows;--", "é ü 中文"])
def test_search_never_fails_on_fts_syntax(client, q):
    response = client.get("/api/workflows", params={"q": q})
    assert response.status_code == 200, response.text


def test_search_filters_and_bounds(client):
    assert client.get("/api/workflows", params={"trigger": "Webhook"}).status_code == 200
    assert client.get("/api/workflows", params={"trigger": "nope"}).status_code == 422
    assert client.get("/api/workflows", params={"complexity": "extreme"}).status_code == 422
    assert client.get("/api/workflows", params={"per_page": 101}).status_code == 422
    assert client.get("/api/workflows", params={"page": 0}).status_code == 422
    assert client.get("/api/workflows", params={"page": 1001}).status_code == 422
    assert client.get("/api/workflows", params={"q": "x" * 201}).status_code == 422


def test_validation_errors_do_not_echo_input(client):
    body = client.get("/api/workflows", params={"trigger": "<script>"}).json()
    assert "<script>" not in str(body)
    assert body["request_id"]


def test_category_search(client):
    body = client.get("/api/workflows/category/messaging").json()
    assert body["total"] > 0
    assert client.get("/api/workflows/category/unknown").json()["total"] == 0


# --------------------------------------------------------------------------- one workflow


def test_workflow_detail_returns_raw_json(client, workflow_files):
    filename = workflow_files[0].name
    body = client.get(f"/api/workflows/{filename}").json()
    assert body["metadata"]["filename"] == filename
    assert "nodes" in body["raw_json"]
    assert "relative_path" not in body["metadata"]  # internal field stays internal


def test_renamed_file_is_reachable(client):
    assert client.get("/api/workflows/Academic_Assistant_Chatbot_Telegram_OpenAI.json").status_code == 200


def test_unknown_workflow_is_404(client):
    response = client.get("/api/workflows/does_not_exist_9999.json")
    assert response.status_code == 404
    assert response.json()["detail"] == "Workflow not found"


@pytest.mark.parametrize(
    "attempt",
    ["..%2F..%2Fetc%2Fpasswd", "..%5Capi_server.py", "%2e%2e%2fapi_server.py", "....json", "a.json.exe", "x;rm.json"],
)
def test_path_traversal_is_blocked(client, attempt):
    response = client.get(f"/api/workflows/{attempt}")
    assert response.status_code in (400, 404, 422), attempt
    assert "root:" not in response.text


def test_download_returns_the_file(client, workflow_files):
    path = workflow_files[0]
    response = client.get(f"/api/workflows/{path.name}/download")
    assert response.status_code == 200
    assert response.content == path.read_bytes()
    assert path.name in response.headers["content-disposition"]


def test_diagram_draws_edges(client):
    diagram = client.get(f"/api/workflows/{WIRED_WORKFLOW}/diagram").json()["diagram"]
    assert diagram.startswith("graph TD")
    assert "-->" in diagram


# --------------------------------------------------------------------------- HTTP behaviour


def test_etag_revalidation_returns_304(client):
    first = client.get("/api/stats")
    etag = first.headers["etag"]
    second = client.get("/api/stats", headers={"If-None-Match": etag})
    assert second.status_code == 304
    assert "public" in first.headers["cache-control"]


def test_security_headers(client):
    headers = client.get("/api/stats").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in headers["content-security-policy"]
    assert headers["x-request-id"]


def test_request_id_is_echoed_only_when_safe(client):
    assert client.get("/health", headers={"X-Request-ID": "abc-123"}).headers["x-request-id"] == "abc-123"
    assert client.get("/health", headers={"X-Request-ID": "bad id\r\n"}).headers["x-request-id"] != "bad id"


def test_reindex_endpoint_no_longer_exists(client):
    assert client.post("/api/reindex").status_code in (404, 405)


def test_cors_allows_only_configured_origins(client):
    allowed = client.get("/api/stats", headers={"Origin": "http://localhost:8000"})
    denied = client.get("/api/stats", headers={"Origin": "https://evil.example"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:8000"
    assert "access-control-allow-origin" not in denied.headers


# --------------------------------------------------------------------------- failure modes


class _BrokenRepo:
    def version(self):
        return "v"

    def is_ready(self):
        return True

    def stats(self):
        raise RuntimeError("secret detail /etc/shadow")


def _app_with(repo, **settings_overrides):
    settings = Settings.from_env(db_path=Path("unused.db"), auto_index=False, log_level="CRITICAL", **settings_overrides)
    service = CatalogService(repo, files=None, categories=None, cache=TTLCache(0, 0))
    return create_app(settings, service=service)


def test_internal_errors_do_not_leak_details():
    client = TestClient(_app_with(_BrokenRepo()), raise_server_exceptions=False)
    response = client.get("/api/stats")
    assert response.status_code == 500
    assert "secret" not in response.text
    assert response.json()["detail"] == "Internal server error"


class _OneShotRepo(_BrokenRepo):
    """Answers stats once, then fails: proves a 304 is served without touching storage."""

    calls = 0

    def stats(self):
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("storage must not be read on revalidation")
        return CatalogStats(1, 0, 1, {"Manual": 1}, {"low": 1}, 1, 0, "2026-01-01T00:00:00+00:00")


def test_revalidation_does_no_storage_work():
    repo = _OneShotRepo()
    client = TestClient(_app_with(repo), raise_server_exceptions=False)
    etag = client.get("/api/stats").headers["etag"]
    assert client.get("/api/stats", headers={"If-None-Match": etag}).status_code == 304
    assert repo.calls == 1


def test_rate_limit_returns_429_with_retry_after():
    client = TestClient(_app_with(_BrokenRepo(), rate_limit_per_minute=2), raise_server_exceptions=False)
    codes = [client.get("/api/workflows/category/unknown").status_code for _ in range(3)]
    assert codes[:2] == [200, 200]
    assert codes[2] == 429
    assert int(client.get("/api/stats").headers["retry-after"]) > 0
    assert client.get("/health").status_code == 200  # probes are never rate limited
