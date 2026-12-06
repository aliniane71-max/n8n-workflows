"""Extract searchable metadata from an n8n workflow. Pure functions, no I/O."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

# Node type fragment -> display name. ``None`` marks utility nodes that are not
# integrations. Kept identical to the historical mapping so stats do not move.
SERVICE_MAPPINGS: Dict[str, Optional[str]] = {
    # Messaging & Communication
    "telegram": "Telegram",
    "telegramTrigger": "Telegram",
    "discord": "Discord",
    "slack": "Slack",
    "whatsapp": "WhatsApp",
    "mattermost": "Mattermost",
    "teams": "Microsoft Teams",
    "rocketchat": "Rocket.Chat",
    # Email
    "gmail": "Gmail",
    "mailjet": "Mailjet",
    "emailreadimap": "Email (IMAP)",
    "emailsendsmt": "Email (SMTP)",
    "outlook": "Outlook",
    # Cloud Storage
    "googledrive": "Google Drive",
    "googledocs": "Google Docs",
    "googlesheets": "Google Sheets",
    "dropbox": "Dropbox",
    "onedrive": "OneDrive",
    "box": "Box",
    # Databases
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "airtable": "Airtable",
    "notion": "Notion",
    # Project Management
    "jira": "Jira",
    "github": "GitHub",
    "gitlab": "GitLab",
    "trello": "Trello",
    "asana": "Asana",
    "mondaycom": "Monday.com",
    # AI/ML Services
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "huggingface": "Hugging Face",
    # Social Media
    "linkedin": "LinkedIn",
    "twitter": "Twitter/X",
    "facebook": "Facebook",
    "instagram": "Instagram",
    # E-commerce
    "shopify": "Shopify",
    "stripe": "Stripe",
    "paypal": "PayPal",
    # Analytics
    "googleanalytics": "Google Analytics",
    "mixpanel": "Mixpanel",
    # Calendar & Tasks
    "googlecalendar": "Google Calendar",
    "googletasks": "Google Tasks",
    "cal": "Cal.com",
    "calendly": "Calendly",
    # Forms & Surveys
    "typeform": "Typeform",
    "googleforms": "Google Forms",
    "form": "Form Trigger",
    # Development Tools
    "webhook": "Webhook",
    "httpRequest": "HTTP Request",
    "graphql": "GraphQL",
    "sse": "Server-Sent Events",
    # Utility nodes (not integrations)
    "set": None,
    "function": None,
    "code": None,
    "if": None,
    "switch": None,
    "merge": None,
    "split": None,
    "stickynote": None,
    "stickyNote": None,
    "wait": None,
    "schedule": None,
    "cron": None,
    "manual": None,
    "stopanderror": None,
    "noop": None,
    "noOp": None,
    "error": None,
    "limit": None,
    "aggregate": None,
    "summarize": None,
    "filter": None,
    "sort": None,
    "removeDuplicates": None,
    "dateTime": None,
    "extractFromFile": None,
    "convertToFile": None,
    "readBinaryFile": None,
    "readBinaryFiles": None,
    "executionData": None,
    "executeWorkflow": None,
    "executeCommand": None,
    "respondToWebhook": None,
}

_CUSTOM_NODE_HINTS = (
    ("youtube", "YouTube"),
    ("telegram", "Telegram"),
    ("discord", "Discord"),
    ("calcslive", "CalcsLive"),
)

_SPECIAL_WORDS = {
    "http": "HTTP",
    "api": "API",
}


def _text(value: Any) -> str:
    """Coerce a JSON value to a stripped string (None and non-strings tolerated)."""
    return value.strip() if isinstance(value, str) else ""


def _flag(value: Any) -> bool:
    """Strict boolean: some files store ``"false"`` as a string, and bool("false") is True."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return False


def format_workflow_name(filename: str) -> str:
    """``0001_Telegram_Schedule_Automation.json`` -> ``Telegram Schedule Automation``."""
    parts = filename[:-5].split("_") if filename.endswith(".json") else filename.split("_")
    if len(parts) > 1 and parts[0].isdigit():
        parts = parts[1:]
    return " ".join(_SPECIAL_WORDS.get(p.lower(), p.capitalize()) for p in parts)


def complexity_for(node_count: int) -> str:
    if node_count <= 5:
        return "low"
    if node_count <= 15:
        return "medium"
    return "high"


def _service_for_type(node_type: str) -> Optional[str]:
    if node_type.startswith("n8n-nodes-base."):
        raw = node_type.replace("n8n-nodes-base.", "").lower().replace("trigger", "")
        return SERVICE_MAPPINGS.get(raw, raw.title() if raw else None)
    if node_type.startswith("@n8n/"):
        raw = node_type.split(".")[-1].lower() if "." in node_type else node_type.lower()
        raw = raw.replace("trigger", "")
        return SERVICE_MAPPINGS.get(raw, raw.title() if raw else None)
    if "-" in node_type or "@" in node_type:
        for part in node_type.lower().split("."):
            for hint, service in _CUSTOM_NODE_HINTS:
                if hint in part:
                    return service
    return None


def _service_for_name(node_name: str) -> Optional[str]:
    for key, service in SERVICE_MAPPINGS.items():
        if service and key in node_name:
            # "cal" must not turn calculation nodes into Cal.com
            if key == "cal" and any(t in node_name for t in ("calcslive", "calc", "calculation")):
                continue
            return service
    return None


def analyze_nodes(nodes: Iterable[Dict[str, Any]]) -> Tuple[str, Set[str]]:
    """Return (trigger_type, integrations) for a list of n8n nodes."""
    nodes = [n for n in nodes if isinstance(n, dict)]
    trigger_type = "Manual"
    integrations: Set[str] = set()

    for node in nodes:
        node_type = _text(node.get("type"))
        lowered_type = node_type.lower()
        node_name = _text(node.get("name")).lower()

        if "webhook" in lowered_type or "webhook" in node_name:
            trigger_type = "Webhook"
        elif "cron" in lowered_type or "schedule" in lowered_type:
            trigger_type = "Scheduled"
        elif "trigger" in lowered_type and trigger_type == "Manual":
            if "manual" not in lowered_type:
                trigger_type = "Webhook"

        service = _service_for_type(node_type)
        # A recognised service in the node name wins over the node type
        service = _service_for_name(node_name) or service
        if service and service != "None":
            integrations.add(service)

    if len(nodes) > 10 and len(integrations) > 3:
        trigger_type = "Complex"
    return trigger_type, integrations


def generate_description(
    name: str, node_count: int, trigger_type: str, integrations: List[str]
) -> str:
    """Readable one-line summary used when the workflow has no description."""
    openings = {
        "Webhook": "Webhook-triggered automation that",
        "Scheduled": "Scheduled automation that",
        "Complex": "Complex multi-step automation that",
    }
    desc = openings.get(trigger_type, "Manual workflow that")

    main = integrations[:3]
    if len(main) == 1:
        desc += f" integrates with {main[0]}"
    elif len(main) == 2:
        desc += f" connects {main[0]} and {main[1]}"
    elif len(main) >= 3:
        desc += f" orchestrates {', '.join(main[:-1])}, and {main[-1]}"

    lowered = name.lower()
    purposes = (
        ("create", " to create new records"),
        ("update", " to update existing data"),
        ("sync", " to synchronize data"),
        ("notification", " for notifications and alerts"),
        ("alert", " for notifications and alerts"),
        ("backup", " for data backup operations"),
        ("monitor", " for monitoring and reporting"),
    )
    desc += next((text for word, text in purposes if word in lowered), " for data processing")

    desc += f". Uses {node_count} nodes"
    if len(integrations) > 3:
        desc += f" and integrates with {len(integrations)} services"
    return desc + "."


def normalize_tags(raw_tags: Any) -> Tuple[str, ...]:
    """n8n tags are either strings or ``{"id": .., "name": ..}`` objects."""
    if not isinstance(raw_tags, list):
        return ()
    tags = []
    for tag in raw_tags:
        if isinstance(tag, dict):
            tags.append(str(tag.get("name") or tag.get("id") or "tag"))
        elif tag is not None:
            tags.append(str(tag))
    return tuple(tags)


def summarize_workflow(data: Dict[str, Any], filename: str) -> Dict[str, Any]:
    """Compute every derived field the index needs for one parsed workflow."""
    nodes = data.get("nodes") if isinstance(data.get("nodes"), list) else []
    trigger_type, integration_set = analyze_nodes(nodes)
    integrations = sorted(integration_set)  # sorted: stable output across runs

    name = format_workflow_name(filename)
    json_name = _text(data.get("name"))
    if json_name and json_name != filename[:-5] and not json_name.startswith("My workflow"):
        name = json_name

    description = _text(data.get("description")) or generate_description(
        name, len(nodes), trigger_type, integrations
    )

    return {
        "name": name,
        "workflow_id": str(data.get("id") or ""),
        "active": _flag(data.get("active", False)),
        "description": description,
        "trigger_type": trigger_type,
        "complexity": complexity_for(len(nodes)),
        "node_count": len(nodes),
        "integrations": tuple(integrations),
        "tags": normalize_tags(data.get("tags")),
        "created_at": _text(data.get("createdAt")) or None,
        "updated_at": _text(data.get("updatedAt")) or None,
    }
