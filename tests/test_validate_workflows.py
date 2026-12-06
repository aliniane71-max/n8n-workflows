"""Unit tests for scripts/validate_workflows.py and a full-collection check."""

from pathlib import Path

from validate_workflows import validate_file, validate_workflow

REPO_ROOT = Path(__file__).resolve().parent.parent


def _workflow(connections):
    return {
        "name": "Demo",
        "nodes": [
            {"id": "a1", "name": "Start", "type": "n8n-nodes-base.manualTrigger"},
            {"id": "b2", "name": "Send", "type": "n8n-nodes-base.telegram"},
        ],
        "connections": connections,
    }


def test_valid_workflow_has_no_findings():
    data = _workflow({"Start": {"main": [[{"node": "Send", "type": "main"}]]}})
    assert validate_workflow(data) == ([], [])


def test_missing_required_keys_are_errors():
    errors, _ = validate_workflow({"name": "x"})
    assert any("nodes" in e for e in errors)
    assert any("connections" in e for e in errors)


def test_non_object_is_error():
    errors, _ = validate_workflow([])
    assert errors


def test_connections_keyed_by_id_are_flagged():
    data = _workflow({"a1": {"main": [[{"node": "b2", "type": "main"}]]}})
    errors, warnings = validate_workflow(data)
    assert errors == []
    assert any("node IDs instead of node names" in w for w in warnings)


def test_unknown_connection_target_is_flagged():
    data = _workflow({"Start": {"main": [[{"node": "Ghost", "type": "main"}]]}})
    _, warnings = validate_workflow(data)
    assert any("Ghost" in w for w in warnings)


def test_duplicate_node_ids_are_flagged():
    data = _workflow({})
    data["nodes"][1]["id"] = "a1"
    _, warnings = validate_workflow(data)
    assert any("duplicate node id" in w for w in warnings)


def test_every_repository_workflow_parses_without_errors():
    files = sorted((REPO_ROOT / "workflows").rglob("*.json"))
    assert files, "no workflow files found"
    broken = {str(f): validate_file(f)[0] for f in files if validate_file(f)[0]}
    assert broken == {}
