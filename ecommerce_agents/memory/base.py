"""Conversation memory: interface shared by the in-memory and PostgreSQL stores."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


@dataclass
class Message:
    session_id: str
    customer_id: str
    role: str  # "customer" | "agent"
    content: str
    created_at: datetime
    intents: list[str] = field(default_factory=list)
    order_id: str | None = None
    escalated: bool = False


@dataclass
class SessionInfo:
    session_id: str
    customer_id: str
    created_at: datetime
    last_active_at: datetime
    # Structured state carried between turns, e.g. {"last_order_id": "ORD-1002"}.
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class Turn:
    """One customer message and the agent's reply, saved together."""

    session_id: str
    customer_id: str
    customer_message: str
    agent_reply: str
    intents: list[str]
    order_id: str | None
    escalated: bool
    context: dict[str, Any]  # session context after this turn


class ConversationStore(Protocol):
    def create_session(self, customer_id: str) -> SessionInfo: ...

    def get_session(self, session_id: str) -> SessionInfo | None: ...

    def save_turn(self, turn: Turn) -> None:
        """Store both messages and the updated session context atomically."""

    def session_messages(self, session_id: str, limit: int = 20) -> list[Message]:
        """Most recent messages of one session, oldest first."""

    def customer_messages(self, customer_id: str, limit: int = 50) -> list[Message]:
        """Most recent messages of a customer across all sessions, oldest first."""

    def list_sessions(self, customer_id: str) -> list[SessionInfo]:
        """A customer's sessions, newest first."""
