"""Base class shared by all worker agents."""

import logging
from abc import ABC, abstractmethod

from ..data_store import DataStore
from ..llm import LLMClient
from ..models import Intent, Order, Task, WorkerResult

logger = logging.getLogger(__name__)

POLISH_PROMPT = (
    "You are a customer support writer for an e-commerce store. Rewrite the draft reply "
    "so it is warm, clear and concise. Keep every fact exactly as written: order IDs, "
    "amounts, dates, ticket IDs, refund IDs and tracking numbers. Do not add promises, "
    "policies or facts that are not in the draft. Return only the rewritten reply."
)


class WorkerAgent(ABC):
    name: str = "worker"
    intent: Intent = Intent.UNKNOWN

    def __init__(self, store: DataStore, llm: LLMClient | None = None) -> None:
        self.store = store
        self.llm = llm

    def handle(self, task: Task) -> WorkerResult:
        result = self.process(task)
        result.draft = result.message
        if self.llm and result.message:
            result.message = self._polish(result.message)
        return result

    @abstractmethod
    def process(self, task: Task) -> WorkerResult:
        """Run the worker's deterministic business logic."""

    # Helpers shared by workers
    def _polish(self, draft: str) -> str:
        try:
            rewritten = self.llm.complete(POLISH_PROMPT, draft).strip()
            return rewritten or draft
        except Exception as exc:  # LLM failures must never break the workflow
            logger.warning("%s: LLM polish failed (%s); using draft.", self.name, exc)
            return draft

    def _load_owned_order(self, task: Task) -> tuple[Order | None, WorkerResult | None]:
        """Fetch the order and confirm it belongs to the requesting customer."""
        if not task.order_id:
            return None, None
        order = self.store.get_order(task.order_id)
        # Same message for "missing" and "not yours" so order IDs can't be probed.
        if order is None or order.customer_id != task.request.customer_id:
            return None, self._fail(
                f"I couldn't find order {task.order_id} on your account. "
                "Please check the order ID and try again.",
                required=[task.order_id],
            )
        return order, None

    def _fail(self, message: str, required: list[str] | None = None) -> WorkerResult:
        return WorkerResult(
            worker=self.name,
            intent=self.intent,
            success=False,
            message=message,
            required_facts=required or [],
        )

    @staticmethod
    def _list_orders(orders: list[Order]) -> str:
        return "\n".join(
            f"  - {o.order_id} ({o.order_date:%b %d}): {o.status.value}, ${o.total:.2f}"
            for o in orders
        )
