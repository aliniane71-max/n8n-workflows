#!/usr/bin/env python3
"""
Restore workflow files from a known-good git revision, safely.

Context: commits f293c236 and 3c0a92c4 (2025-09-29) rewrote the collection
(injected error-handler nodes, replaced real nodes with noOp placeholders) and
5ffee225 later deleted the injected nodes but left the connections pointing at
them. Revision c4885eee (2025-08-05) predates the damage.

For every current workflow file, this script loads the same path at the good
revision and restores it only if ALL checks pass:
  - the old version is valid JSON with name / nodes / connections
  - every connection references an existing node name (n8n imports it wired)
  - the old version has no more noOp nodes than the current one
  - a secret scan finds nothing in the old version that the current one lacks
    (the damaging commits claimed to remove sensitive data)

Dry run by default; pass --apply to write files. Nothing is ever deleted.

Usage:
  python scripts/restore_workflows.py                 # report only
  python scripts/restore_workflows.py --apply         # restore eligible files
  python scripts/restore_workflows.py --report out.json
"""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REVISION = "c4885eee"

# Heuristic secret patterns: they find likely secrets, they do not prove absence.
SECRET_PATTERNS = {
    "openai_key": re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}"),
    "anthropic_key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "slack_token": re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "telegram_bot_token": re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_\-]{33}\b"),
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "bearer_token": re.compile(r"Bearer\s+[A-Za-z0-9_\-\.=]{24,}"),
    "password_value": re.compile(
        r'"(?:password|passwd|secret|api[_-]?key|access[_-]?token)"\s*:\s*"(?!\s*=|\s*\{\{)[^"\s]{8,}"',
        re.IGNORECASE,
    ),
}


def scan_secrets(text: str) -> Counter:
    return Counter({name: len(p.findall(text)) for name, p in SECRET_PATTERNS.items() if p.search(text)})


def wiring_ok(data: Dict) -> bool:
    nodes = [n for n in data.get("nodes", []) if isinstance(n, dict)]
    names = {n.get("name") for n in nodes}
    connections = data.get("connections")
    if not isinstance(connections, dict):
        return False
    for source, outputs in connections.items():
        if source not in names:
            return False
        for branch_list in (outputs or {}).values() if isinstance(outputs, dict) else []:
            for branch in branch_list or []:
                for link in branch or []:
                    if isinstance(link, dict) and link.get("node") not in names:
                        return False
    return True


def noop_count(data: Dict) -> int:
    return sum(
        1 for n in data.get("nodes", []) if isinstance(n, dict) and n.get("type") == "n8n-nodes-base.noOp"
    )


class GitBlobReader:
    """Reads many blobs from one revision through a single `git cat-file --batch`."""

    def __init__(self, revision: str):
        self.revision = revision
        self._proc = subprocess.Popen(
            ["git", "cat-file", "--batch"], cwd=REPO_ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    def read(self, path: str) -> Optional[bytes]:
        self._proc.stdin.write(f"{self.revision}:{path}\n".encode())
        self._proc.stdin.flush()
        header = self._proc.stdout.readline().split()
        if len(header) < 3 or header[1] != b"blob":
            return None
        data = self._proc.stdout.read(int(header[2]))
        self._proc.stdout.read(1)  # trailing newline
        return data

    def close(self) -> None:
        self._proc.stdin.close()
        self._proc.wait()


def decide(current_raw: bytes, old_raw: Optional[bytes]) -> Tuple[str, Dict, Optional[bytes]]:
    """Return (decision, details, bytes to write). decision: restore | keep_current | review."""
    if old_raw is None:
        return "keep_current", {"reason": "not present at good revision"}, None
    try:
        old = json.loads(old_raw.decode("utf-8"))
        current = json.loads(current_raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "keep_current", {"reason": "old version is not valid JSON"}, None
    if not isinstance(old, dict) or not isinstance(old.get("nodes"), list) or not isinstance(
        old.get("connections"), dict
    ):
        return "keep_current", {"reason": "old version has no nodes/connections"}, None
    if old_raw == current_raw:
        return "keep_current", {"reason": "identical"}, None
    if not wiring_ok(old):
        return "keep_current", {"reason": "old version also has broken connections"}, None
    if noop_count(old) > noop_count(current):
        return "keep_current", {"reason": "old version has more noOp placeholders"}, None

    new_secrets = scan_secrets(old_raw.decode("utf-8")) - scan_secrets(current_raw.decode("utf-8"))
    if new_secrets:
        return "review", {"reason": "possible secrets in old version", "secrets": dict(new_secrets)}, None

    if isinstance(old.get("name"), str) and old["name"].strip():
        return "restore", {"reason": "old version is wired, no extra placeholders, no new secrets"}, old_raw
    # Many old exports have a missing or empty name: keep the current one (the catalog needs it)
    fallback = current.get("name") if isinstance(current.get("name"), str) else ""
    restored = {**old, "name": fallback.strip() or "Untitled workflow"}
    restored = {"name": restored.pop("name"), **restored}  # name first, like n8n exports
    payload = (json.dumps(restored, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return "restore", {"reason": "old version is wired (name taken from current file)"}, payload


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--revision", default=DEFAULT_REVISION)
    parser.add_argument("--apply", action="store_true", help="write restored files")
    parser.add_argument("--report", type=Path, help="write a JSON report")
    args = parser.parse_args(argv)

    reader = GitBlobReader(args.revision)
    decisions: Dict[str, Dict] = {}
    try:
        for path in sorted((REPO_ROOT / "workflows").rglob("*.json")):
            rel = path.relative_to(REPO_ROOT).as_posix()
            current_raw = path.read_bytes()
            decision, details, payload = decide(current_raw, reader.read(rel))
            decisions[rel] = {"decision": decision, **details}
            if decision == "restore" and args.apply and payload is not None:
                path.write_bytes(payload)
    finally:
        reader.close()

    totals = Counter(d["decision"] for d in decisions.values())
    reasons = Counter(d["reason"] for d in decisions.values())
    secret_kinds = Counter()
    for d in decisions.values():
        secret_kinds.update(d.get("secrets", {}).keys())

    mode = "APPLIED" if args.apply else "DRY RUN (use --apply to write)"
    print(f"{mode} — revision {args.revision}, {len(decisions)} files")
    for key in ("restore", "review", "keep_current"):
        print(f"  {key:13} {totals.get(key, 0)}")
    print("Reasons:")
    for reason, count in reasons.most_common():
        print(f"  {count:5}  {reason}")
    if secret_kinds:
        print("Files needing review, by secret pattern:", dict(secret_kinds))

    if args.report:
        args.report.write_text(json.dumps(decisions, indent=2), encoding="utf-8")
        print(f"Report written to {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
