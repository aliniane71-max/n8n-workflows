"""n8n workflow catalog: index, search and serve a collection of n8n workflow files.

Layers (dependencies only point inwards):

    api/        HTTP interface (FastAPI). Knows the service, never SQL or files.
    service.py  Use cases + caching. Knows ports (interfaces), never adapters.
    adapters/   SQLite index, filesystem, category files. Implement the ports.
    domain.py   Business types and rules. Pure Python, no I/O.
    analysis.py / diagram.py  Pure functions on workflow JSON.
"""

__version__ = "3.0.0"
