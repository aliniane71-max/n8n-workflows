"""End-to-end checks of the search API against the real workflow collection."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_FILES = sorted((REPO_ROOT / "workflows").rglob("*.json"))


def test_health(client):
    assert client.get("/health").status_code == 200


def test_stats_match_files_on_disk(client):
    response = client.get("/api/stats")
    assert response.status_code == 200
    assert response.json()["total"] == len(WORKFLOW_FILES)


def test_search_finds_telegram_workflows(client):
    response = client.get("/api/workflows", params={"q": "telegram", "per_page": 5})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] > 0
    assert 0 < len(body["workflows"]) <= 5


def test_search_pagination_bounds(client):
    assert client.get("/api/workflows", params={"per_page": 101}).status_code == 422
    assert client.get("/api/workflows", params={"page": 0}).status_code == 422


def test_workflow_detail_returns_raw_json(client):
    filename = WORKFLOW_FILES[0].name
    response = client.get(f"/api/workflows/{filename}")
    assert response.status_code == 200
    assert "nodes" in response.text


def test_unknown_workflow_is_404(client):
    response = client.get("/api/workflows/does_not_exist_9999.json")
    assert response.status_code == 404


def test_path_traversal_is_blocked(client):
    for attempt in ("..%2F..%2Fetc%2Fpasswd", "..%5Capi_server.py"):
        response = client.get(f"/api/workflows/{attempt}")
        assert response.status_code in (400, 404), attempt


def test_reindex_requires_admin_token(client):
    response = client.post("/api/reindex")
    assert response.status_code not in (200, 202)


def test_categories_endpoint(client):
    response = client.get("/api/categories")
    assert response.status_code == 200
