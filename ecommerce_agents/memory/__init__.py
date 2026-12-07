"""Conversation memory: per-session context, persisted in PostgreSQL when configured."""

import os

from .base import ConversationStore, Message, SessionInfo, Turn
from .in_memory import InMemoryConversationStore


def build_conversation_store() -> ConversationStore:
    """Use PostgreSQL when DATABASE_URL is set, otherwise keep history in memory."""
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        return InMemoryConversationStore()
    from .postgres import PostgresConversationStore

    return PostgresConversationStore(dsn)


__all__ = [
    "ConversationStore",
    "Message",
    "SessionInfo",
    "Turn",
    "InMemoryConversationStore",
    "build_conversation_store",
]
