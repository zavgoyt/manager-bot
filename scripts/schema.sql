-- Community AI Moderator — PostgreSQL + pgvector schema
-- Requires: CREATE EXTENSION vector;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─── Users ───────────────────────────────────────────────────────────────────

CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    platform        VARCHAR(32)  NOT NULL CHECK (platform IN ('telegram', 'discord', 'slack')),
    external_id     VARCHAR(128) NOT NULL,
    username        VARCHAR(256),
    display_name    VARCHAR(256),
    is_moderator    BOOLEAN      NOT NULL DEFAULT FALSE,
    warning_count   INTEGER      NOT NULL DEFAULT 0,
    is_banned       BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (platform, external_id)
);

CREATE INDEX idx_users_platform_external ON users (platform, external_id);

-- ─── Messages ──────────────────────────────────────────────────────────────────

CREATE TABLE messages (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    platform        VARCHAR(32)  NOT NULL,
    external_id     VARCHAR(128) NOT NULL,
    chat_id         VARCHAR(128) NOT NULL,
    user_id         UUID         REFERENCES users(id) ON DELETE SET NULL,
    content         TEXT         NOT NULL,
    reply_to_id     UUID         REFERENCES messages(id) ON DELETE SET NULL,
    embedding       vector(768),  -- OpenRouter openai/text-embedding-3-small (768d)
    cluster_id      INTEGER,      -- assigned during nightly clustering
    is_flagged      BOOLEAN      NOT NULL DEFAULT FALSE,
    flag_reason     VARCHAR(32)  CHECK (flag_reason IN ('none','toxicity','spam','scam','offtopic','flood')),
    confidence_score REAL,
    is_deleted      BOOLEAN      NOT NULL DEFAULT FALSE,
    is_technical    BOOLEAN,
    topic           VARCHAR(128),
    created_at      TIMESTAMPTZ  NOT NULL,
    processed_at    TIMESTAMPTZ,
    UNIQUE (platform, external_id)
);

CREATE INDEX idx_messages_chat_created   ON messages (chat_id, created_at DESC);
CREATE INDEX idx_messages_cluster        ON messages (cluster_id) WHERE cluster_id IS NOT NULL;
CREATE INDEX idx_messages_flagged        ON messages (is_flagged) WHERE is_flagged = TRUE;
CREATE INDEX idx_messages_embedding      ON messages USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

-- ─── Violation examples (few-shot vector DB for moderation) ──────────────────

CREATE TABLE violation_examples (
    id              SERIAL PRIMARY KEY,
    category        VARCHAR(32)  NOT NULL CHECK (category IN ('toxicity','spam','scam','flood')),
    content         TEXT         NOT NULL,
    embedding       vector(768)  NOT NULL,
    source          VARCHAR(64)  DEFAULT 'manual',
    is_active       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_violation_embedding ON violation_examples
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 50);

-- ─── Moderation logs ─────────────────────────────────────────────────────────

CREATE TABLE moderation_logs (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    message_id      UUID         NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    action          VARCHAR(32)  NOT NULL CHECK (action IN ('none','delete','warn_user','flag_for_human','hide')),
    flag_reason     VARCHAR(32)  NOT NULL,
    confidence_score REAL         NOT NULL,
    matched_example_id INTEGER   REFERENCES violation_examples(id),
    similarity_score REAL,
    reviewer_id     UUID         REFERENCES users(id),
    is_auto         BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_moderation_logs_message ON moderation_logs (message_id);

-- ─── Digests ─────────────────────────────────────────────────────────────────

CREATE TABLE digests (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    chat_id         VARCHAR(128) NOT NULL,
    period_start    TIMESTAMPTZ  NOT NULL,
    period_end      TIMESTAMPTZ  NOT NULL,
    cluster_count   INTEGER      NOT NULL DEFAULT 0,
    message_count   INTEGER      NOT NULL DEFAULT 0,
    content_md      TEXT,        -- generated Markdown report
    status          VARCHAR(32)  NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','processing','completed','failed')),
    error_message   TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMPTZ
);

CREATE INDEX idx_digests_chat_period ON digests (chat_id, period_start DESC);

-- ─── Per-chat bot settings (Telegram groups) ─────────────────────────────────

CREATE TABLE chat_settings (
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

-- ─── Helper: cosine similarity search for violations ─────────────────────────

CREATE OR REPLACE FUNCTION find_similar_violations(
    query_embedding vector(768),
    similarity_threshold REAL DEFAULT 0.85,
    max_results INTEGER DEFAULT 5
)
RETURNS TABLE (
    example_id INTEGER,
    category VARCHAR(32),
    content TEXT,
    similarity REAL
) AS $$
BEGIN
    RETURN QUERY
    SELECT
        v.id,
        v.category,
        v.content,
        (1 - (v.embedding <=> query_embedding))::REAL AS similarity
    FROM violation_examples v
    WHERE v.is_active = TRUE
      AND (1 - (v.embedding <=> query_embedding)) >= similarity_threshold
    ORDER BY v.embedding <=> query_embedding
    LIMIT max_results;
END;
$$ LANGUAGE plpgsql;

-- ─── Seed violation examples (replace embeddings after first model load) ───────

INSERT INTO violation_examples (category, content, embedding) VALUES
    ('spam',    'Подписывайтесь на мой канал @crypto_signals FREE MONEY!!!',  array_fill(0, ARRAY[768])::vector),
    ('scam',    'Перейди по ссылке и введи seed-фразу кошелька для верификации', array_fill(0, ARRAY[768])::vector),
    ('toxicity','Ты полный идиот, удали свой код и уходи',                    array_fill(0, ARRAY[768])::vector),
    ('flood',   'ааааааааааааааааааааааааааааааааааааааааааааааааа',           array_fill(0, ARRAY[768])::vector);