CREATE TABLE IF NOT EXISTS user_conversations (
    user_id          TEXT        PRIMARY KEY,
    conversation_id  TEXT        NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_user_conversations_updated
    ON user_conversations (updated_at DESC);
