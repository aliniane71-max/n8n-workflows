"""Mermaid flowchart generation for a workflow. Pure function, no I/O."""

from __future__ import annotations

from typing import Any, Dict, List

_STYLES = (
    (("trigger", "webhook", "cron"), "fill:#b3e0ff,stroke:#0066cc"),
    (("if", "switch"), "fill:#ffffb3,stroke:#e6e600"),
    (("function", "code"), "fill:#d9b3ff,stroke:#6600cc"),
    (("error",), "fill:#ffb3b3,stroke:#cc0000"),
)
_DEFAULT_STYLE = "fill:#d9d9d9,stroke:#666666"


def _escape_label(text: str) -> str:
    """Escape text for a Mermaid label (entity codes, no raw HTML or quotes)."""
    return (
        str(text)
        .replace("#", "#35;")
        .replace('"', "#quot;")
        .replace("<", "#lt;")
        .replace(">", "#gt;")
        .replace("\n", " ")
        .replace("\r", " ")
    )


def _style_for(node_type: str) -> str:
    lowered = node_type.lower()
    for keywords, style in _STYLES:
        if any(k in lowered for k in keywords):
            return style
    return _DEFAULT_STYLE


def generate_mermaid_diagram(nodes: List[Dict[str, Any]], connections: Dict[str, Any]) -> str:
    """Build Mermaid ``graph TD`` code from n8n nodes and connections.

    Connections are resolved by node name (n8n's format) and, as a fallback, by
    node id: about two thirds of this collection key connections by id.
    """
    nodes = [n for n in nodes or [] if isinstance(n, dict)]
    if not nodes:
        return "graph TD\n  EmptyWorkflow[No nodes found in workflow]"

    mermaid_id: Dict[str, str] = {}
    lines = ["graph TD"]
    for index, node in enumerate(nodes):
        name = str(node.get("name") or f"Node {index}")
        if name in mermaid_id:  # duplicate names: keep the first node
            continue
        node_ref = f"node{index}"
        mermaid_id[name] = node_ref
        if node.get("id") is not None:
            mermaid_id.setdefault(str(node["id"]), node_ref)

        node_type = str(node.get("type") or "").replace("n8n-nodes-base.", "")
        label = f"{_escape_label(name)}<br>({_escape_label(node_type)})"
        lines.append(f'  {node_ref}["{label}"]')
        lines.append(f"  style {node_ref} {_style_for(node_type)}")

    for source, outputs in (connections or {}).items():
        source_ref = mermaid_id.get(str(source))
        if not source_ref or not isinstance(outputs, dict):
            continue
        branches = outputs.get("main")
        if not isinstance(branches, list):
            continue
        for output_index, links in enumerate(branches):
            for link in links if isinstance(links, list) else []:
                target_ref = mermaid_id.get(str(link.get("node"))) if isinstance(link, dict) else None
                if not target_ref:
                    continue
                arrow = f" -->|{output_index}| " if len(branches) > 1 else " --> "
                lines.append(f"  {source_ref}{arrow}{target_ref}")

    return "\n".join(lines)
