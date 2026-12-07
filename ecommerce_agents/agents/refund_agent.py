"""Worker that evaluates refund requests against the refund policy."""

import re
from datetime import date

from ..models import Intent, OrderStatus, Task, WorkerResult
from .base import WorkerAgent

REFUND_WINDOW_DAYS = 30
AUTO_APPROVE_LIMIT = 500.00  # refunds above this need a human to approve

AMOUNT_RE = re.compile(r"\$\s?(\d+(?:\.\d{1,2})?)")


class RefundAgent(WorkerAgent):
    name = "RefundAgent"
    intent = Intent.REFUND_REQUEST

    def process(self, task: Task) -> WorkerResult:
        order, error = self._load_owned_order(task)
        if error:
            return error

        if order is None:
            orders = self.store.orders_for_customer(task.request.customer_id)
            listing = self._list_orders(orders) if orders else "  (no orders found)"
            return self._fail(
                "Which order would you like a refund for? Your recent orders:\n" + listing
            )

        oid = order.order_id

        if self.store.pending_refund_for(oid):
            return self._fail(
                f"A refund for order {oid} is already awaiting approval. "
                "We'll email you once it's reviewed.",
                required=[oid],
            )
        if order.refundable_amount <= 0:
            return self._fail(f"Order {oid} has already been fully refunded.", required=[oid])
        if order.status == OrderStatus.CANCELLED:
            return self._fail(f"Order {oid} was cancelled, so there is nothing to refund.",
                              required=[oid])
        if order.status == OrderStatus.SHIPPED:
            return self._fail(
                f"Order {oid} is on its way. Once it's delivered you can request a refund "
                f"within {REFUND_WINDOW_DAYS} days.",
                required=[oid],
            )
        if order.status == OrderStatus.DELIVERED:
            days = (date.today() - order.delivery_date).days if order.delivery_date else 0
            if days > REFUND_WINDOW_DAYS:
                return self._fail(
                    f"Order {oid} was delivered {days} days ago, which is outside our "
                    f"{REFUND_WINDOW_DAYS}-day refund window.",
                    required=[oid],
                )

        amount = self._requested_amount(task.request.message, order.refundable_amount)
        reason = task.request.message.strip()[:200]

        if amount > AUTO_APPROVE_LIMIT:
            record = self.store.create_refund(order, amount, "pending_approval", reason)
            return WorkerResult(
                worker=self.name,
                intent=self.intent,
                success=True,
                message=(
                    f"Your refund request {record.refund_id} for ${amount:.2f} on order {oid} "
                    "has been submitted. Because of the amount, a specialist will review it "
                    "within 1-2 business days."
                ),
                data={"refund_id": record.refund_id, "amount": amount,
                      "refundable_amount": order.refundable_amount,
                      "status": record.status},
                required_facts=[record.refund_id, f"{amount:.2f}", oid],
                needs_escalation=True,
            )

        refundable_before = order.refundable_amount
        record = self.store.create_refund(order, amount, "approved", reason)
        if order.refundable_amount > 0:
            action = "partially refunded"
        elif order.status == OrderStatus.PROCESSING:
            action = "cancelled and refunded"
            order.status = OrderStatus.CANCELLED
        else:
            action = "refunded"
        return WorkerResult(
            worker=self.name,
            intent=self.intent,
            success=True,
            message=(
                f"Order {oid} has been {action}. Refund {record.refund_id} for ${amount:.2f} "
                "will reach your original payment method in 5-7 business days."
            ),
            data={"refund_id": record.refund_id, "amount": amount,
                  "refundable_amount": refundable_before, "status": record.status},
            required_facts=[record.refund_id, f"{amount:.2f}", oid],
        )

    @staticmethod
    def _requested_amount(message: str, refundable: float) -> float:
        """Use an explicit $ amount from the message if present, capped at what's refundable."""
        match = AMOUNT_RE.search(message)
        if match:
            return round(min(float(match.group(1)), refundable), 2)
        return refundable
