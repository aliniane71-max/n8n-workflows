#!/usr/bin/env python3
"""Server launcher kept for compatibility. Same flags as before.

    python run.py                 # http://127.0.0.1:8000
    python run.py --reindex       # rebuild the index first
    python run.py --dev           # auto-reload
    python run.py --skip-index    # never build the index at startup (CI)

Equivalent to ``python -m catalog serve`` (see catalog/cli.py).
"""

import argparse
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="n8n workflow catalog server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--reindex", action="store_true", help="rebuild the index before serving")
    parser.add_argument("--dev", action="store_true", help="development mode with auto-reload")
    parser.add_argument("--skip-index", action="store_true", help="do not build a missing index")
    args = parser.parse_args()

    if args.skip_index or os.environ.get("CI", "").lower() in ("1", "true", "yes"):
        os.environ.setdefault("AUTO_INDEX", "false")

    from catalog.cli import main as cli_main

    argv = ["serve", "--host", args.host, "--port", str(args.port), "--workers", str(args.workers)]
    if args.reindex:
        argv.append("--reindex")
    if args.dev:
        argv.append("--reload")
    return cli_main(argv)


if __name__ == "__main__":
    sys.exit(main())
