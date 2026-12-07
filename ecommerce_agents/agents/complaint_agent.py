"""Worker that logs complaints as support tickets and sets their priority."""

from ..models import Intent, Task, WorkerResult
from .base import WorkerAgent

CATEGORY_KEYWORDS = {
    "delivery": ["late", "delay", "never arrived", "not arrived", "lost", "courier",
                 "delivery", "shipping", "wrong address"],
    "product_quality": ["broken", "damaged", "defective", "faulty", "cracked", "doesn't work",
                        "does not work", "poor quality", "wrong item", "missing"],
    "customer_service": ["rude", "unhelpful", "no response", "ignored", "agent", "support"],
    "billing": ["charged twice", "double charged", "overcharged", "billing", "invoice",
                "charge"],
}

HIGH_PRIORITY_KEYWORDS = ["unsafe", "fire", "injured", "injury", "fraud", "lawyer", "legal",
                          "scam", "stolen", "dangerous", "charged twice", "double charged"]
MEDIUM_PRIORITY_KEYWORDS = ["broken", "damaged", "defective", "never arrived", "wrong item",
                            "unacceptable", "angry", "furious", "worst"]

RESPONSE_TIME = {"high": "4 hours", "medium": "24 hours", "low": "48 hours"}


class ComplaintAgent(WorkerAgent):
    name = "ComplaintAgent"
    intent = Intent.COMPLAINT

    def process(self, task: Task) -> WorkerResult:
        order, error = self._load_owned_order(task)
        if error:
            return error

        text = task.request.message.lower()
        category = self._categorize(text)
        priority = self._prioritize(text)

        ticket = self.store.create_ticket(
            customer_id=task.request.customer_id,
            order_id=order.order_id if order else None,
            category=category,
            priority=priority,
            description=task.request.message.strip(),
        )

        about = f" about order {order.order_id}" if order else ""
        message = (
            f"I'm sorry about this experience. I've logged complaint ticket {ticket.ticket_id}"
            f"{about} under '{category.replace('_', ' ')}' with {priority} priority. "
            f"Our team will contact you within {RESPONSE_TIME[priority]}."
        )
        facts = [ticket.ticket_id] + ([order.order_id] if order else [])

        return WorkerResult(
            worker=self.name,
            intent=self.intent,
            success=True,
            message=message,
            data={"ticket_id": ticket.ticket_id, "category": category, "priority": priority},
            required_facts=facts,
            needs_escalation=priority == "high",
        )

    @staticmethod
    def _categorize(text: str) -> str:
        scores = {
            category: sum(keyword in text for keyword in keywords)
            for category, keywords in CATEGORY_KEYWORDS.items()
        }
        best = max(scores, key=scores.get)
        return best if scores[best] > 0 else "general"

    @staticmethod
    def _prioritize(text: str) -> str:
        if any(k in text for k in HIGH_PRIORITY_KEYWORDS):
            return "high"
        if any(k in text for k in MEDIUM_PRIORITY_KEYWORDS):
            return "medium"
        return "low"
