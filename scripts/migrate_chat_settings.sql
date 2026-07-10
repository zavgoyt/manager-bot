-- Run on existing DB: docker compose exec postgres psql -U moderator -d community_moderator -f /path
-- Or: Get-Content scripts/migrate_chat_settings.sql | docker compose exec -T postgres psql -U moderator -d community_moderator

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