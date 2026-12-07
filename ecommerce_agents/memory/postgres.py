"""Conversation store backed by PostgreSQL, so history survives across sessions and restarts.

Requires the `psycopg` package (v3). The connection string comes from DATABASE_URL, e.g.
postgresql://user:password@localhost:5432/ecommerce_agents
"""

import uuid
from pathlib import Path

from .base import Message, SessionInfo, Turn

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

_SESSION_COLUMNS = "session_id::text, customer_id, created_at, last_active_at, context"
_MESSAGE_COLUMNS = ("session_id::text, customer_id, role, content, created_at, intents, "
                    "order_id, escalated")


class PostgresConversationStore:
    def __init__(self, dsn: str) -> None:
        import psycopg  # imported lazily so the dependency stays optional
        from psycopg.types.json import Jsonb

        self._Jsonb = Jsonb
        # autocommit: single statements commit immediately; multi-statement writes use
        # an explicit transaction block.
        self._conn = psycopg.connect(dsn, autocommit=True)
        self.init_schema()

    def init_schema(self) -> None:
        self._conn.execute(SCHEMA_PATH.read_text())

    def close(self) -> None:
        self._conn.close()

    def create_session(self, customer_id: str) -> SessionInfo:
        row = self._conn.execute(
            f"INSERT INTO chat_sessions (session_id, customer_id) VALUES (%s, %s) "
            f"RETURNING {_SESSION_COLUMNS}",
            (uuid.uuid4(), customer_id),
        ).fetchone()
        return SessionInfo(*row)

    def get_session(self, session_id: str) -> SessionInfo | None:
        try:
            sid = uuid.UUID(session_id)
        except ValueError:
            return None
        row = self._conn.execute(
            f"SELECT {_SESSION_COLUMNS} FROM chat_sessions WHERE session_id = %s", (sid,)
        ).fetchone()
        return SessionInfo(*row) if row else None

    def save_turn(self, turn: Turn) -> None:
        insert = ("INSERT INTO chat_messages (session_id, customer_id, role, content, "
                  "intents, order_id, escalated) VALUES (%s, %s, %s, %s, %s, %s, %s)")
        sid = uuid.UUID(turn.session_id)
        with self._conn.transaction():
            updated = self._conn.execute(
                "UPDATE chat_sessions SET context = %s, last_active_at = now() "
                "WHERE session_id = %s AND customer_id = %s",
                (self._Jsonb(turn.context), sid, turn.customer_id),
            )
            if updated.rowcount != 1:
                raise KeyError(f"unknown session {turn.session_id} for {turn.customer_id}")
            self._conn.execute(insert, (sid, turn.customer_id, "customer",
                                        turn.customer_message, turn.intents, turn.order_id,
                                        False))
            self._conn.execute(insert, (sid, turn.customer_id, "agent", turn.agent_reply,
                                        turn.intents, turn.order_id, turn.escalated))

    def session_messages(self, session_id: str, limit: int = 20) -> list[Message]:
        rows = self._conn.execute(
            f"SELECT {_MESSAGE_COLUMNS} FROM chat_messages WHERE session_id = %s "
            "ORDER BY message_id DESC LIMIT %s",
            (uuid.UUID(session_id), limit),
        ).fetchall()
        return [Message(*row) for row in reversed(rows)]

    def customer_messages(self, customer_id: str, limit: int = 50) -> list[Message]:
        rows = self._conn.execute(
            f"SELECT {_MESSAGE_COLUMNS} FROM chat_messages WHERE customer_id = %s "
            "ORDER BY message_id DESC LIMIT %s",
            (customer_id, limit),
        ).fetchall()
        return [Message(*row) for row in reversed(rows)]

    def list_sessions(self, customer_id: str) -> list[SessionInfo]:
        rows = self._conn.execute(
            f"SELECT {_SESSION_COLUMNS} FROM chat_sessions WHERE customer_id = %s "
            "ORDER BY last_active_at DESC",
            (customer_id,),
        ).fetchall()
        return [SessionInfo(*row) for row in rows]
