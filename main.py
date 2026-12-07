"""Command-line entry point for the e-commerce multi-agent support system.

    python main.py --demo                       run scripted example conversations
    python main.py --customer CUST-1            start a new chat session as a customer
    python main.py --customer CUST-1 --session <id>   resume an earlier session
    python main.py --customer CUST-1 -m "Where is ORD-1001?"   send one message and exit
    python main.py --customer CUST-1 --history  show past conversations across sessions
    python main.py --demo --trace               also print the agent trace

Conversation history is stored in PostgreSQL when DATABASE_URL is set, otherwise in memory.
"""

import argparse
import logging
import os
import sys

from ecommerce_agents import (
    CustomerRequest,
    SupervisorAgent,
    build_conversation_store,
    build_llms,
    seed_store,
)
from ecommerce_agents.memory import ConversationStore

DEMO_REQUESTS = [
    ("CUST-1", "Where is my order ORD-1001?"),
    ("CUST-1", "When will it arrive?"),  # follow-up: order ID comes from session context
    ("CUST-1", "What are my orders?"),
    ("CUST-1", "I want a refund for ORD-1002, the beans were stale."),
    ("CUST-1", "My TV in ORD-1003 arrived damaged. I want a refund!"),
    ("CUST-2", "Please refund ORD-1004"),
    ("CUST-2", "Cancel my order ORD-1005 and give me a refund"),
    ("CUST-2", "Where is ORD-1001?"),  # belongs to another customer
    ("CUST-1", "I was charged twice for ORD-1001, this is fraud"),
    ("CUST-1", "Hello there"),
]


def print_response(response, show_trace: bool) -> None:
    print(f"Agent: {response.reply}")
    if show_trace:
        print("  --- trace ---")
        for line in response.trace:
            print(f"  {line}")


def run_demo(supervisor: SupervisorAgent, memory: ConversationStore, show_trace: bool) -> None:
    sessions: dict[str, str] = {}  # one session per demo customer
    for customer_id, message in DEMO_REQUESTS:
        if customer_id not in sessions:
            sessions[customer_id] = memory.create_session(customer_id).session_id
        print("=" * 78)
        print(f"{customer_id}: {message}")
        request = CustomerRequest(customer_id, message, sessions[customer_id])
        print_response(supervisor.handle(request), show_trace)
    print("=" * 78)
    for customer_id, session_id in sessions.items():
        print(f"{customer_id} session: {session_id}")


def open_session(memory: ConversationStore, customer_id: str, session_id: str | None) -> str:
    """Return an existing session ID owned by the customer, or create a new session."""
    if session_id:
        session = memory.get_session(session_id)
        if session is None or session.customer_id != customer_id:
            sys.exit(f"Session {session_id} not found for {customer_id}.")
        return session_id
    return memory.create_session(customer_id).session_id


def run_once(supervisor: SupervisorAgent, memory: ConversationStore, customer_id: str,
             session_id: str | None, message: str, show_trace: bool) -> None:
    """Send one message, print the reply and exit."""
    message = message.strip()
    if not message:
        sys.exit("--message must not be empty.")
    session_id = open_session(memory, customer_id, session_id)
    print(f"{customer_id}: {message}")
    print_response(supervisor.handle(CustomerRequest(customer_id, message, session_id)),
                   show_trace)
    if os.getenv("DATABASE_URL"):
        print(f"Session: {session_id} (follow up with --session {session_id})")
    else:
        print("Session not kept: set DATABASE_URL to follow up with --session.")


def run_interactive(supervisor: SupervisorAgent, memory: ConversationStore, customer_id: str,
                    session_id: str | None, show_trace: bool) -> None:
    if session_id:
        open_session(memory, customer_id, session_id)
        print(f"Resuming session {session_id}. Earlier messages:")
        for m in memory.session_messages(session_id, limit=10):
            print(f"  [{m.role}] {m.content}")
    else:
        session_id = open_session(memory, customer_id, None)
        print(f"New session {session_id}")

    print(f"Chatting as {customer_id}. Type 'quit' to exit.")
    while True:
        try:
            message = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if message.lower() in {"quit", "exit"}:
            break
        if message:
            request = CustomerRequest(customer_id, message, session_id)
            print_response(supervisor.handle(request), show_trace)
    print(f"Session saved. Resume with: --customer {customer_id} --session {session_id}")


def show_history(memory: ConversationStore, customer_id: str) -> None:
    sessions = memory.list_sessions(customer_id)
    if not sessions:
        print(f"No conversations found for {customer_id}.")
        return
    for session in reversed(sessions):  # oldest first
        print("=" * 78)
        print(f"Session {session.session_id}  started {session.created_at:%Y-%m-%d %H:%M}  "
              f"context={session.context}")
        for m in memory.session_messages(session.session_id, limit=1000):
            print(f"  {m.created_at:%H:%M:%S} [{m.role}] {m.content}")
    print("=" * 78)


def main() -> None:
    parser = argparse.ArgumentParser(description="E-commerce supervisor/worker support agents")
    parser.add_argument("--demo", action="store_true", help="run scripted example requests")
    parser.add_argument("--customer", default="CUST-1", help="customer ID for interactive mode")
    parser.add_argument("--session", help="resume an existing session ID")
    parser.add_argument("--message", "-m",
                        help="send one customer message, print the reply and exit")
    parser.add_argument("--history", action="store_true",
                        help="print the customer's conversations across all sessions")
    parser.add_argument("--trace", action="store_true", help="show the agent trace")
    args = parser.parse_args()
    if args.message is not None and (args.demo or args.history):
        parser.error("--message cannot be combined with --demo or --history")

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    try:
        memory = build_conversation_store()
    except Exception as exc:
        sys.exit(f"Could not connect to PostgreSQL (DATABASE_URL): {exc}")

    if args.history:
        show_history(memory, args.customer)
        return

    try:
        llms = build_llms()
    except ValueError as exc:  # bad *_MODEL value
        sys.exit(f"Invalid model setting: {exc}")
    print("Models: " + ", ".join(f"{agent}={model}" for agent, model in llms.describe().items()))
    print(f"Memory: {'PostgreSQL' if os.getenv('DATABASE_URL') else 'in-memory (set DATABASE_URL to persist)'}")
    supervisor = SupervisorAgent(seed_store(), llms, memory)

    if args.demo:
        run_demo(supervisor, memory, args.trace)
    elif args.message is not None:
        run_once(supervisor, memory, args.customer, args.session, args.message, args.trace)
    else:
        run_interactive(supervisor, memory, args.customer, args.session, args.trace)


if __name__ == "__main__":
    main()
