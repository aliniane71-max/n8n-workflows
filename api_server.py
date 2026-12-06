#!/usr/bin/env python3
"""Compatibility entry point: ``uvicorn api_server:app`` keeps working.

The application lives in the ``catalog`` package (see ARCHITECTURE.md).
Prefer ``python -m catalog serve`` or ``uvicorn catalog.api.app:create_app --factory``.
"""

from catalog.api.app import create_app

app = create_app()

if __name__ == "__main__":
    from catalog.cli import main

    raise SystemExit(main(["serve"]))
