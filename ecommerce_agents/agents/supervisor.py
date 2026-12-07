"""Supervisor agent: classifies the request, delegates to workers, reviews their output."""

import json
import logging
import re

from ..data_store import DataStore
from ..llm import AgentLLMs, LLMClient
from ..memory import ConversationStore, SessionInfo, Turn
from ..models import (
    CustomerRequest,
    Intent,
    ReviewResult,
    SupervisorResponse,
    Task,
    WorkerResult,
)
from .base import WorkerAgent
from .complaint_agent import ComplaintAgent
from .order_agent import OrderQueryAgent
from .refund_agent import AUTO_APPROVE_LIMIT, RefundAgent

logger = logging.getLogger(__name__)

ORDER_ID_RE = re.compile(r"\bORD-\d+\b", re.IGNORECASE)
# Words that refer back to an order mentioned earlier ("refund it", "that order").
# The remembered order is only reused when one of these appears, so a vague
# "I want a refund" never acts on an order the customer didn't point to.
ORDER_REFERENCE_RE = re.compile(r"\b(it|this|that|same|the order)\b", re.IGNORECASE)
HISTORY_TURNS_FOR_LLM = 6

INTENT_KEYWORDS = {
    Intent.REFUND_REQUEST: ["refund", "money back", "reimburse", "return", "cancel my order",
                            "cancel order", "chargeback"],
    Intent.COMPLAINT: ["complain", "complaint", "terrible", "awful", "angry", "furious",
                       "broken", "damaged", "defective", "rude", "worst", "unacceptable",
                       "disappointed", "never arrived", "wrong item", "unsafe", "fraud",
                       "charged twice"],
    Intent.ORDER_QUERY: ["where is", "where's", "track", "status", "when will", "shipped yet",
                         "delivery date", "my orders", "order details"],
}

CLASSIFY_PROMPT = (
    "Classify the customer's e-commerce support message. Possible intents: "
    "order_query (status, tracking, order details), refund_request (refund, return, "
    "cancellation), complaint (dissatisfaction, damaged items, poor service). A message "
    "may have several intents. Reply with JSON: {\"intents\": [\"...\"]}. "
    "Use [] if none apply."
)

# Phrases a support reply must never contain (unauthorised commitments).
FORBIDDEN_PHRASES = ["guarantee", "100% refund", "legal advice", "we admit fault",
                     "compensation of"]

HANDOFF_NOTE = "A human support specialist has also been notified and will follow up with you."


class Reviewer:
    """Quality gate the supervisor applies to every worker result."""

    def review(self, result: WorkerResult) -> ReviewResult:
        issues: list[str] = []
        text = result.message.lower()

        if not result.message.strip():
            issues.append("empty reply")

        missing = [f for f in result.required_facts if f.lower() not in text]
        if missing:
            issues.append(f"reply is missing required facts: {', '.join(missing)}")

        found = [p for p in FORBIDDEN_PHRASES if p in text]
        if found:
            issues.append(f"reply contains forbidden phrases: {', '.join(found)}")

        if result.intent == Intent.REFUND_REQUEST and result.success:
            amount = result.data.get("amount", 0.0)
            refundable = result.data.get("refundable_amount", 0.0)
            if amount <= 0 or amount > refundable:
                issues.append(f"refund amount {amount} is outside the refundable range")
            if amount > AUTO_APPROVE_LIMIT and not result.needs_escalation:
                issues.append("large refund was not escalated for approval")

        return ReviewResult(approved=not issues, issues=issues)


class SupervisorAgent:
    def __init__(
        self,
        store: DataStore,
        llms: AgentLLMs | LLMClient | None = None,
        memory: ConversationStore | None = None,
    ) -> None:
        # A single client is shared by every agent; AgentLLMs assigns one per agent.
        if not isinstance(llms, AgentLLMs):
            llms = AgentLLMs.same(llms)
        self.llms = llms
        self.llm = llms.supervisor
        self.memory = memory
        self.reviewer = Reviewer()
        self.workers: dict[Intent, WorkerAgent] = {
            Intent.ORDER_QUERY: OrderQueryAgent(store, llms.order_query),
            Intent.REFUND_REQUEST: RefundAgent(store, llms.refund),
            Intent.COMPLAINT: ComplaintAgent(store, llms.complaint),
        }

    def handle(self, request: CustomerRequest) -> SupervisorResponse:
        trace: list[str] = []
        session = self._load_session(request)
        context = dict(session.context) if session else {}
        history = self._history_for_llm(session)

        order_ids = [m.upper() for m in ORDER_ID_RE.findall(request.message)]
        order_id = order_ids[0] if order_ids else None
        remembered = context.get("last_order_id")
        if order_id is None and remembered and ORDER_REFERENCE_RE.search(request.message):
            order_id = remembered
            trace.append(f"Supervisor: using {order_id} from session context")

        intents = self.classify(request.message, order_id is not None, history)
        classifier = self.llm.name if self.llm else "keywords"
        trace.append(f"Supervisor ({classifier}): intents={[i.value for i in intents]}, "
                     f"order_id={order_id}")

        results: list[WorkerResult] = []
        escalated = False
        if not intents:
            reply = ("I can help with order status, refunds and complaints. "
                     "Could you tell me a bit more, ideally with your order ID (e.g. ORD-1001)?")
        else:
            for intent in intents:
                result, needs_human = self._run_with_review(
                    Task(intent=intent, request=request, order_id=order_id), trace
                )
                results.append(result)
                escalated = escalated or needs_human
            reply = "\n\n".join(r.message for r in results)
            if escalated:
                reply += "\n\n" + HANDOFF_NOTE

        if session:
            # Remember the order only if a worker confirmed it belongs to this customer.
            if order_id and any(r.success for r in results):
                context["last_order_id"] = order_id
            context["last_intents"] = [i.value for i in intents]
            self._save_turn(session, request, reply, intents, order_id, escalated, context,
                            trace)

        return SupervisorResponse(reply=reply, results=results, escalated=escalated,
                                  trace=trace, session_id=session.session_id if session else None)

    def _load_session(self, request: CustomerRequest) -> SessionInfo | None:
        if not self.memory or not request.session_id:
            return None
        session = self.memory.get_session(request.session_id)
        # Same error for "missing" and "someone else's" so session IDs can't be probed.
        if session is None or session.customer_id != request.customer_id:
            raise ValueError(f"Session {request.session_id} not found for this customer")
        return session

    def _history_for_llm(self, session: SessionInfo | None) -> list[str]:
        if not (self.llm and self.memory and session):
            return []
        messages = self.memory.session_messages(session.session_id,
                                                limit=HISTORY_TURNS_FOR_LLM * 2)
        return [f"{m.role.capitalize()}: {m.content}" for m in messages]

    def _save_turn(self, session, request, reply, intents, order_id, escalated, context,
                   trace) -> None:
        turn = Turn(
            session_id=session.session_id,
            customer_id=request.customer_id,
            customer_message=request.message,
            agent_reply=reply,
            intents=[i.value for i in intents],
            order_id=order_id,
            escalated=escalated,
            context=context,
        )
        try:
            self.memory.save_turn(turn)
            trace.append("Supervisor: saved turn to conversation memory")
        except Exception as exc:
            # Workers may already have issued refunds or tickets, so the customer still
            # gets the reply; the missing history is logged for follow-up.
            logger.error("Failed to save turn for session %s: %s", session.session_id, exc)
            trace.append(f"Supervisor: could not save turn to conversation memory ({exc})")

    def _run_with_review(self, task: Task, trace: list[str]) -> tuple[WorkerResult, bool]:
        worker = self.workers[task.intent]
        model = getattr(worker.llm, "name", "rule-based") if worker.llm else "rule-based"
        trace.append(f"Supervisor: delegating to {worker.name} ({model})")
        # Workers run once: their logic has side effects (refunds, tickets), so a
        # rejected reply is fixed by falling back to the draft, never by re-running.
        result = worker.handle(task)
        trace.append(f"{worker.name}: success={result.success}, data={result.data}")

        review = self.reviewer.review(result)
        if not review.approved and result.draft and result.draft != result.message:
            trace.append(f"Reviewer: rejected rephrased reply ({'; '.join(review.issues)}); "
                         "retrying with the worker's draft")
            result.message = result.draft
            review = self.reviewer.review(result)

        if review.approved:
            trace.append(f"Reviewer: approved {worker.name} output")
            return result, result.needs_escalation

        trace.append(f"Reviewer: rejected {worker.name} output ({'; '.join(review.issues)}); "
                     "escalating to a human")
        fallback = WorkerResult(
            worker=worker.name,
            intent=task.intent,
            success=False,
            message="I wasn't able to finalise this part of your request automatically.",
            data=result.data,
        )
        return fallback, True

    def classify(self, message: str, has_order_id: bool,
                 history: list[str] | None = None) -> list[Intent]:
        if self.llm:
            intents = self._classify_with_llm(message, history or [])
            if intents is not None:
                return intents
        return self._classify_with_keywords(message, has_order_id)

    def _classify_with_llm(self, message: str, history: list[str]) -> list[Intent] | None:
        prompt = message
        if history:
            prompt = ("Conversation so far:\n" + "\n".join(history)
                      + f"\n\nClassify only this latest customer message:\n{message}")
        try:
            raw = json.loads(self.llm.complete(CLASSIFY_PROMPT, prompt, json_mode=True))
            valid = {i.value for i in Intent} - {Intent.UNKNOWN.value}
            return [Intent(v) for v in dict.fromkeys(raw.get("intents", [])) if v in valid]
        except Exception as exc:
            logger.warning("LLM classification failed (%s); using keyword rules.", exc)
            return None

    @staticmethod
    def _classify_with_keywords(message: str, has_order_id: bool) -> list[Intent]:
        text = message.lower()
        # Fixed order: complaints are acknowledged first, then refund, then status.
        priority = [Intent.COMPLAINT, Intent.REFUND_REQUEST, Intent.ORDER_QUERY]
        intents = [i for i in priority if any(k in text for k in INTENT_KEYWORDS[i])]
        if not intents and (has_order_id or "order" in text):
            intents = [Intent.ORDER_QUERY]
        return intents
