"""Business types and rules. Pure Python: no I/O, no framework, no SQL."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Dict, Optional, Tuple


class TriggerType(str, Enum):
    ALL = "all"
    MANUAL = "Manual"
    WEBHOOK = "Webhook"
    SCHEDULED = "Scheduled"
    COMPLEX = "Complex"


class Complexity(str, Enum):
    ALL = "all"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


# --------------------------------------------------------------------------- errors


class CatalogError(Exception):
    """Expected error whose message is safe to show to a client."""

    public_message = "Request could not be processed"


class InvalidFilename(CatalogError):
    public_message = "Invalid filename format"


class WorkflowNotFound(CatalogError):
    public_message = "Workflow not found"


# --------------------------------------------------------------------------- filenames

# Allow-list, not a deny-list: anything outside these characters is rejected,
# which rules out '/', '\\', '..', '%', NUL and every other traversal trick.
_FILENAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,200}\.json$")


def is_valid_filename(filename: str) -> bool:
    return bool(_FILENAME_RE.fullmatch(filename or ""))


def validate_filename(filename: str) -> str:
    """Return ``filename`` unchanged if it is a safe workflow file name."""
    if not is_valid_filename(filename):
        raise InvalidFilename(filename)
    return filename


# --------------------------------------------------------------------------- search

MAX_QUERY_LENGTH = 200
MAX_QUERY_TERMS = 12
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def build_fts_query(text: str) -> Optional[str]:
    """Turn free text into a safe SQLite FTS5 MATCH expression (None if empty).

    Every word becomes a quoted prefix term (``"tele"*``) and terms are ANDed.
    Only word characters survive, so user input can never inject FTS5 syntax
    (NEAR, OR, NOT, column filters, unbalanced quotes) or raise a syntax error.
    """
    tokens = _TOKEN_RE.findall((text or "")[:MAX_QUERY_LENGTH].lower())
    tokens = tokens[:MAX_QUERY_TERMS]
    if not tokens:
        return None
    return " ".join(f'"{token}"*' for token in tokens)


@dataclass(frozen=True)
class SearchQuery:
    text: str = ""
    trigger: TriggerType = TriggerType.ALL
    complexity: Complexity = Complexity.ALL
    active_only: bool = False
    limit: int = 20
    offset: int = 0


# --------------------------------------------------------------------------- entities


@dataclass(frozen=True)
class WorkflowRecord:
    """Everything the index stores about one workflow file."""

    filename: str
    relative_path: str  # path below the workflows directory, e.g. "Telegram/0001_x.json"
    folder: str
    name: str
    workflow_id: str
    active: bool
    description: str
    trigger_type: str
    complexity: str
    node_count: int
    integrations: Tuple[str, ...]
    tags: Tuple[str, ...]
    created_at: Optional[str]
    updated_at: Optional[str]
    file_hash: str
    file_size: int


@dataclass(frozen=True)
class WorkflowSummary:
    """What a search returns for one workflow."""

    id: int
    filename: str
    relative_path: str
    name: str
    active: bool
    description: str
    trigger_type: str
    complexity: str
    node_count: int
    integrations: Tuple[str, ...]
    tags: Tuple[str, ...]
    created_at: Optional[str]
    updated_at: Optional[str]
    file_hash: str


@dataclass(frozen=True)
class SearchPage:
    items: Tuple[WorkflowSummary, ...]
    total: int


@dataclass(frozen=True)
class CatalogStats:
    total: int
    active: int
    inactive: int
    triggers: Dict[str, int]
    complexity: Dict[str, int]
    total_nodes: int
    unique_integrations: int
    last_indexed: str


# --------------------------------------------------------------------------- categories

SERVICE_CATEGORIES: Dict[str, Tuple[str, ...]] = {
    "messaging": (
        "Telegram",
        "Discord",
        "Slack",
        "WhatsApp",
        "Mattermost",
        "Microsoft Teams",
        "Rocket.Chat",
    ),
    "email": ("Gmail", "Mailjet", "Email (IMAP)", "Email (SMTP)", "Outlook"),
    "cloud_storage": (
        "Google Drive",
        "Google Docs",
        "Google Sheets",
        "Dropbox",
        "OneDrive",
        "Box",
    ),
    "database": ("PostgreSQL", "MySQL", "MongoDB", "Redis", "Airtable", "Notion"),
    "project_management": ("Jira", "GitHub", "GitLab", "Trello", "Asana", "Monday.com"),
    "ai_ml": ("OpenAI", "Anthropic", "Hugging Face", "CalcsLive"),
    "social_media": ("LinkedIn", "Twitter/X", "Facebook", "Instagram"),
    "ecommerce": ("Shopify", "Stripe", "PayPal"),
    "analytics": ("Google Analytics", "Mixpanel"),
    "calendar_tasks": ("Google Calendar", "Google Tasks", "Cal.com", "Calendly"),
    "forms": ("Typeform", "Google Forms", "Form Trigger"),
    "development": (
        "Webhook",
        "HTTP Request",
        "GraphQL",
        "Server-Sent Events",
        "YouTube",
    ),
}
