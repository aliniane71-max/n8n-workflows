#!/usr/bin/env python3
"""
Validate every n8n workflow JSON file in the repository.

Errors (exit code 1):
  - file is not valid JSON / not a JSON object
  - missing or wrong-typed required keys: name (str), nodes (list), connections (dict)

Warnings (exit code 1 only with --strict):
  - duplicate node ids or node names (n8n links nodes by name)
  - connections that point from or to a node that does not exist

Usage:
  python scripts/validate_workflows.py                 # whole workflows/ folder
  python scripts/validate_workflows.py path/to/file.json other_dir/
  python scripts/validate_workflows.py --strict --quiet
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGET = REPO_ROOT / "workflows"


def iter_json_files(targets: Iterable[Path]) -> Iterable[Path]:
    for target in targets:
        if target.is_dir():
            yield from sorted(target.rglob("*.json"))
        elif target.suffix == ".json":
            yield target


def validate_workflow(data) -> Tuple[List[str], List[str]]:
    """Return (errors, warnings) for one parsed workflow."""
    errors: List[str] = []
    warnings: List[str] = []

    if not isinstance(data, dict):
        return ["top-level value is not a JSON object"], warnings

    if not isinstance(data.get("name"), str) or not data.get("name", "").strip():
        errors.append("missing or empty 'name'")
    if not isinstance(data.get("nodes"), list):
        errors.append("'nodes' missing or not a list")
    if not isinstance(data.get("connections"), dict):
        errors.append("'connections' missing or not an object")
    if errors:
        return errors, warnings

    nodes = [n for n in data["nodes"] if isinstance(n, dict)]
    if len(nodes) != len(data["nodes"]):
        warnings.append("some entries in 'nodes' are not objects")

    ids = [n["id"] for n in nodes if "id" in n]
    for node_id, count in Counter(ids).items():
        if count > 1:
            warnings.append(f"duplicate node id {node_id!r} ({count}x)")

    names = [n.get("name") for n in nodes]
    for name, count in Counter(names).items():
        if count > 1:
            warnings.append(f"duplicate node name {name!r} ({count}x)")

    known = set(names)
    id_set = set(ids)
    keyed_by_id = 0
    unknown: List[str] = []
    for source, outputs in data["connections"].items():
        refs = [source]
        if isinstance(outputs, dict):
            for branches in outputs.values():
                for branch in branches or []:
                    for link in branch or []:
                        if isinstance(link, dict) and link.get("node") is not None:
                            refs.append(link["node"])
        for ref in refs:
            if ref in known:
                continue
            if ref in id_set:
                keyed_by_id += 1
            else:
                unknown.append(ref)

    if keyed_by_id:
        warnings.append(
            f"{keyed_by_id} connection reference(s) use node IDs instead of node "
            "names: n8n links nodes by name, so these links are lost on import"
        )
    for ref in sorted(set(unknown)):
        warnings.append(f"connection references unknown node {ref!r}")

    return errors, warnings


FILENAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,200}\.json$")  # same rule as the API


def validate_file(path: Path) -> Tuple[List[str], List[str]]:
    name_errors = []
    if not FILENAME_RE.fullmatch(path.name):
        name_errors.append("file name must match [A-Za-z0-9_-]+.json (the API cannot serve it otherwise)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return name_errors + [f"cannot parse: {exc}"], []
    errors, warnings = validate_workflow(data)
    return name_errors + errors, warnings


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="*", type=Path, help="files or folders")
    parser.add_argument("--strict", action="store_true", help="fail on warnings")
    parser.add_argument("--quiet", action="store_true", help="only print summary")
    args = parser.parse_args(argv)

    targets = args.paths or [DEFAULT_TARGET]
    report: Dict[Path, Tuple[List[str], List[str]]] = {}
    for path in iter_json_files(targets):
        report[path] = validate_file(path)

    with_errors = {p: r for p, r in report.items() if r[0]}
    with_warnings = {p: r for p, r in report.items() if r[1]}

    if not args.quiet:
        for path, (errors, warnings) in report.items():
            for msg in errors:
                print(f"ERROR   {path}: {msg}")
            for msg in warnings:
                print(f"WARNING {path}: {msg}")

    total = len(report)
    print(
        f"Checked {total} files: {total - len(with_errors)} valid, "
        f"{len(with_errors)} with errors, {len(with_warnings)} with warnings"
    )

    if total == 0:
        print("No workflow files found", file=sys.stderr)
        return 1
    if with_errors or (args.strict and with_warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
