-- Conversation memory schema. Safe to run repeatedly.

CREATE TABLE IF NOT EXISTS chat_sessions (
    session_id      UUID PRIMARY KEY,
    customer_id     TEXT        NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_active_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    context         JSONB       NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_chat_sessions_customer
    ON chat_sessions (customer_id, last_active_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    message_id   BIGSERIAL PRIMARY KEY,
    session_id   UUID        NOT NULL REFERENCES chat_sessions (session_id) ON DELETE CASCADE,
    customer_id  TEXT        NOT NULL,
    role         TEXT        NOT NULL CHECK (role IN ('customer', 'agent')),
    content      TEXT        NOT NULL,
    intents      TEXT[]      NOT NULL DEFAULT '{}',
    order_id     TEXT,
    escalated    BOOLEAN     NOT NULL DEFAULT false,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_session
    ON chat_messages (session_id, message_id);

CREATE INDEX IF NOT EXISTS idx_chat_messages_customer
    ON chat_messages (customer_id, message_id);
