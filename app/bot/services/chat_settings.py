"""Per-chat settings persistence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChatSettings


@dataclass
class ChatSettingsDTO:
    chat_id: str
    chat_title: str | None
    chat_type: str
    moderation_enabled: bool
    digest_enabled: bool
    digest_hour_utc: int
    notify_moderators: bool
    is_active: bool


def _to_dto(row: ChatSettings) -> ChatSettingsDTO:
    return ChatSettingsDTO(
        chat_id=row.chat_id,
        chat_title=row.chat_title,
        chat_type=row.chat_type,
        moderation_enabled=row.moderation_enabled,
        digest_enabled=row.digest_enabled,
        digest_hour_utc=row.digest_hour_utc,
        notify_moderators=row.notify_moderators,
        is_active=row.is_active,
    )


def get_or_create(
    db: Session,
    chat_id: str,
    *,
    chat_title: str | None = None,
    chat_type: str = "private",
    user_id: str | None = None,
) -> ChatSettingsDTO:
    """Fetch chat settings or create with defaults."""
    row = db.get(ChatSettings, chat_id)
    if row is None:
        row = ChatSettings(
            chat_id=chat_id,
            chat_title=chat_title,
            chat_type=chat_type,
            added_by_user_id=user_id,
        )
        db.add(row)
        db.flush()
    elif chat_title and row.chat_title != chat_title:
        row.chat_title = chat_title
        row.updated_at = datetime.now(timezone.utc)
    return _to_dto(row)


def is_moderation_enabled(db: Session, chat_id: str) -> bool:
    row = db.get(ChatSettings, chat_id)
    if row is None:
        return True
    return row.is_active and row.moderation_enabled


def toggle_setting(db: Session, chat_id: str, field: str) -> ChatSettingsDTO:
    """Toggle moderation_enabled | digest_enabled | notify_moderators."""
    row = db.get(ChatSettings, chat_id)
    if row is None:
        raise ValueError(f"Chat {chat_id} not found")

    allowed = {"moderation_enabled", "digest_enabled", "notify_moderators"}
    if field not in allowed:
        raise ValueError(f"Unknown field: {field}")

    current = getattr(row, field)
    setattr(row, field, not current)
    row.updated_at = datetime.now(timezone.utc)
    db.flush()
    return _to_dto(row)


def list_active_chats(db: Session) -> list[ChatSettingsDTO]:
    rows = db.execute(
        select(ChatSettings).where(ChatSettings.is_active.is_(True))
    ).scalars().all()
    return [_to_dto(r) for r in rows]