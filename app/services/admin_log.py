"""Send structured event logs to the bot admin Telegram chat."""

from __future__ import annotations

import html
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

TELEGRAM_MESSAGE_LIMIT = 4096

CATEGORY_ICONS: dict[str, str] = {
    "message": "📨",
    "moderation": "🛡",
    "digest": "📋",
    "settings": "⚙️",
    "bot": "🤖",
    "api": "🌐",
    "system": "🔧",
    "error": "❌",
}


def is_admin_log_configured() -> bool:
    return bool(
        settings.telegram_admin_log_enabled
        and settings.telegram_bot_token
        and settings.telegram_moderator_chat_id
    )


def _escape(value: Any) -> str:
    if value is None:
        return "—"
    return html.escape(str(value))


def _truncate(text: str, limit: int = 800) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _split_text(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        split_at = remaining.rfind("\n", 0, limit)
        if split_at < limit // 2:
            split_at = limit
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    return chunks


def format_admin_message(
    category: str,
    title: str,
    details: dict[str, Any] | None = None,
) -> str:
    icon = CATEGORY_ICONS.get(category, "📝")
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [f"{icon} <b>{_escape(title)}</b>", f"<i>{ts}</i>"]

    if details:
        lines.append("")
        for key, value in details.items():
            if value is None or value == "":
                continue
            if isinstance(value, bool):
                value = "да" if value else "нет"
            elif isinstance(value, (list, tuple)):
                value = ", ".join(str(v) for v in value)
            else:
                value = _truncate(str(value))
            lines.append(f"<b>{_escape(key)}:</b> {_escape(value)}")

    return "\n".join(lines)


def send_admin_log(
    category: str,
    title: str,
    details: dict[str, Any] | None = None,
) -> None:
    """Post a log entry to TELEGRAM_MODERATOR_CHAT_ID (sync, for Celery)."""
    if not is_admin_log_configured():
        return

    text = format_admin_message(category, title, details)
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"

    for chunk in _split_text(text):
        try:
            httpx.post(
                url,
                json={
                    "chat_id": settings.telegram_moderator_chat_id,
                    "text": chunk,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
                timeout=15.0,
            ).raise_for_status()
        except httpx.HTTPError as exc:
            logger.error("Admin log delivery failed: %s", exc)