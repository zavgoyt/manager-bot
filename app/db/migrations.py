"""Lightweight idempotent schema patches for existing deployments."""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.db.session import _get_sync_engine

logger = logging.getLogger(__name__)

CHAT_SETTINGS_DDL = """
CREATE TABLE IF NOT EXISTS chat_settings (
    chat_id             VARCHAR(128) PRIMARY KEY,
    chat_title          VARCHAR(256),
    chat_type           VARCHAR(32)  NOT NULL DEFAULT 'group',
    moderation_enabled  BOOLEAN      NOT NULL DEFAULT TRUE,
    digest_enabled      BOOLEAN      NOT NULL DEFAULT TRUE,
    digest_hour_utc     INTEGER      NOT NULL DEFAULT 23 CHECK (digest_hour_utc BETWEEN 0 AND 23),
    notify_moderators   BOOLEAN      NOT NULL DEFAULT TRUE,
    added_by_user_id    VARCHAR(128),
    is_active           BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
"""


def ensure_chat_settings_table() -> None:
    """Create chat_settings if missing (older DB volumes predate the table)."""
    engine = _get_sync_engine()
    with engine.begin() as conn:
        conn.execute(text(CHAT_SETTINGS_DDL))
    logger.info("chat_settings table ensured")