"""Command line: build the index, serve the API, print stats.

    python -m catalog index            # build database/workflows.db
    python -m catalog serve --port 8000
    python -m catalog stats
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from typing import List, Optional

from .config import Settings


def _index(settings: Settings) -> int:
    from .adapters.indexer import build_index

    report = build_index(settings.workflows_dir, settings.db_path)
    print(f"Indexed {report.indexed} workflows into {settings.db_path} ({len(report.errors)} skipped)")
    for relative, reason in report.errors:
        print(f"  skipped {relative}: {reason}")
    return 0 if report.indexed else 1


def _stats(settings: Settings) -> int:
    from .adapters.sqlite_repository import SQLiteWorkflowRepository

    stats = SQLiteWorkflowRepository(settings.db_path).stats()
    print(json.dumps(stats.__dict__, indent=2, ensure_ascii=False))
    return 0


def _serve(settings: Settings, args: argparse.Namespace) -> int:
    import uvicorn

    if args.reindex:
        _index(settings)
    uvicorn.run(
        "catalog.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        workers=None if args.reload else args.workers,
        reload=args.reload,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
        access_log=False,  # the app logs each request with its request id
        log_level=settings.log_level.lower(),
    )
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m catalog", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("index", help="build the search index")
    sub.add_parser("stats", help="print index statistics")
    serve = sub.add_parser("serve", help="run the HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument(
        "--workers",
        type=int,
        default=int(os.environ.get("WEB_CONCURRENCY", "1") or 1),
        help="worker processes (default: $WEB_CONCURRENCY or 1)",
    )
    serve.add_argument("--reload", action="store_true", help="development auto-reload")
    serve.add_argument("--reindex", action="store_true", help="rebuild the index before serving")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    logging.basicConfig(level=getattr(logging, settings.log_level, logging.INFO), format="%(levelname)s %(message)s")
    if args.command == "index":
        return _index(settings)
    if args.command == "stats":
        return _stats(settings)
    return _serve(settings, args)


if __name__ == "__main__":
    sys.exit(main())
