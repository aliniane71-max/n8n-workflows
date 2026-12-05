"""Unit tests for pure code: domain rules, workflow analysis, diagrams, cache, limiter."""

import pytest

from catalog import cache as cache_module
from catalog.analysis import format_workflow_name, normalize_tags, summarize_workflow
from catalog.api.security import FixedWindowRateLimiter
from catalog.cache import TTLCache
from catalog.diagram import generate_mermaid_diagram
from catalog.domain import InvalidFilename, build_fts_query, validate_filename

# --------------------------------------------------------------------------- filenames


@pytest.mark.parametrize("name", ["0001_Telegram_Schedule.json", "a-b_c.json", "X.json"])
def test_valid_filenames(name):
    assert validate_filename(name) == name


@pytest.mark.parametrize(
    "name",
    ["../x.json", "a/b.json", "a\\b.json", "..json", "x.json.exe", "x.JSON", "x%2e.json", "x\x00.json",
     "with space.json", "é.json", "", "a" * 201 + ".json"],
)
def test_invalid_filenames(name):
    with pytest.raises(InvalidFilename):
        validate_filename(name)


# --------------------------------------------------------------------------- full-text query


def test_fts_query_quotes_every_term_as_prefix():
    assert build_fts_query("Telegram  bot") == '"telegram"* "bot"*'


@pytest.mark.parametrize("text", ["", "   ", '"', "()*:-^", None])
def test_fts_query_empty_when_no_words(text):
    assert build_fts_query(text) is None


def test_fts_query_strips_operators_and_limits_terms():
    query = build_fts_query('title:x NEAR(a b) "unbalanced ' + " w" * 50)
    assert ":" not in query and "(" not in query
    assert query.count('"*') <= 12


# --------------------------------------------------------------------------- analysis


def test_string_false_is_not_active():
    assert summarize_workflow({"active": "false", "nodes": []}, "x.json")["active"] is False
    assert summarize_workflow({"active": True, "nodes": []}, "x.json")["active"] is True


def test_integrations_are_sorted_and_trigger_detected():
    nodes = [
        {"type": "n8n-nodes-base.webhook", "name": "Webhook"},
        {"type": "n8n-nodes-base.slack", "name": "Notify"},
        {"type": "n8n-nodes-base.telegram", "name": "Send"},
    ]
    meta = summarize_workflow({"nodes": nodes}, "0001_Demo.json")
    assert meta["trigger_type"] == "Webhook"
    assert list(meta["integrations"]) == sorted(meta["integrations"])
    assert "Telegram" in meta["integrations"]


def test_malformed_fields_are_tolerated():
    meta = summarize_workflow({"name": None, "nodes": ["bad", None, {"type": 3}], "tags": "x"}, "0002_Odd.json")
    assert meta["name"] == "Odd"
    assert meta["tags"] == ()


def test_format_name_and_tags():
    assert format_workflow_name("0001_http_api_sync.json") == "HTTP API Sync"
    assert normalize_tags([{"id": "1", "name": "ops"}, "ai", None]) == ("ops", "ai")


# --------------------------------------------------------------------------- diagram


def test_diagram_escapes_labels():
    nodes = [{"name": 'Evil "<img src=x onerror=alert(1)>', "type": "n8n-nodes-base.set"}]
    diagram = generate_mermaid_diagram(nodes, {})
    assert "<img" not in diagram and '"<' not in diagram
    assert "#lt;img" in diagram


def test_diagram_resolves_connections_by_name_and_id():
    nodes = [{"id": "a", "name": "Start", "type": "manualTrigger"}, {"id": "b", "name": "End", "type": "set"}]
    by_name = generate_mermaid_diagram(nodes, {"Start": {"main": [[{"node": "End"}]]}})
    by_id = generate_mermaid_diagram(nodes, {"a": {"main": [[{"node": "b"}]]}})
    assert "node0 --> node1" in by_name
    assert "node0 --> node1" in by_id


def test_diagram_handles_empty_and_garbage():
    assert "EmptyWorkflow" in generate_mermaid_diagram([], {})
    assert generate_mermaid_diagram([{"name": "A"}], {"A": "garbage", "B": {"main": "x"}}).startswith("graph TD")


# --------------------------------------------------------------------------- cache


def test_cache_expires_and_evicts(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(cache_module.time, "monotonic", lambda: clock[0])
    cache = TTLCache(max_entries=2, ttl_seconds=10)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.get("a")  # "a" becomes most recently used
    cache.set("c", 3)  # evicts "b"
    assert cache.get("b") is None and cache.get("a") == 1
    clock[0] += 11
    assert cache.get("a") is None


def test_cache_get_or_set_computes_once():
    calls = []
    cache = TTLCache(10, 60)
    for _ in range(3):
        cache.get_or_set("k", lambda: calls.append(1) or "v")
    assert len(calls) == 1


def test_disabled_cache_always_computes():
    cache = TTLCache(0, 0)
    cache.set("k", 1)
    assert cache.get("k") is None


# --------------------------------------------------------------------------- rate limiter


def test_rate_limiter_window_and_memory_bound():
    limiter = FixedWindowRateLimiter(limit_per_minute=2, max_keys=3)
    assert limiter.hit("ip", now=60.0)[0]
    assert limiter.hit("ip", now=61.0)[0]
    allowed, retry_after = limiter.hit("ip", now=62.0)
    assert not allowed and retry_after == 58
    assert limiter.hit("ip", now=121.0)[0]  # new window
    for i in range(10):
        limiter.hit(f"other{i}", now=121.0)
    assert len(limiter._windows) <= 3
