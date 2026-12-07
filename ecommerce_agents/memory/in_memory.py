"""Conversation store kept in process memory. History is lost when the program exits."""

import copy
import uuid
from datetime import datetime, timezone

from .base import Message, SessionInfo, Turn


class InMemoryConversationStore:
    def __init__(self) -> None:
        self._sessions: dict[str, SessionInfo] = {}
        self._messages: list[Message] = []

    def create_session(self, customer_id: str) -> SessionInfo:
        now = datetime.now(timezone.utc)
        session = SessionInfo(str(uuid.uuid4()), customer_id, now, now, {})
        self._sessions[session.session_id] = session
        return copy.deepcopy(session)

    def get_session(self, session_id: str) -> SessionInfo | None:
        session = self._sessions.get(session_id)
        return copy.deepcopy(session) if session else None

    def save_turn(self, turn: Turn) -> None:
        session = self._sessions.get(turn.session_id)
        if session is None:
            raise KeyError(f"unknown session {turn.session_id}")
        now = datetime.now(timezone.utc)
        self._messages.append(Message(turn.session_id, turn.customer_id, "customer",
                                      turn.customer_message, now, turn.intents, turn.order_id))
        self._messages.append(Message(turn.session_id, turn.customer_id, "agent",
                                      turn.agent_reply, now, turn.intents, turn.order_id,
                                      turn.escalated))
        session.context = copy.deepcopy(turn.context)
        session.last_active_at = now

    def session_messages(self, session_id: str, limit: int = 20) -> list[Message]:
        return [m for m in self._messages if m.session_id == session_id][-limit:]

    def customer_messages(self, customer_id: str, limit: int = 50) -> list[Message]:
        return [m for m in self._messages if m.customer_id == customer_id][-limit:]

    def list_sessions(self, customer_id: str) -> list[SessionInfo]:
        sessions = [copy.deepcopy(s) for s in self._sessions.values()
                    if s.customer_id == customer_id]
        return sorted(sessions, key=lambda s: s.last_active_at, reverse=True)
