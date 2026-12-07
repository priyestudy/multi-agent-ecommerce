"""Worker that answers order status and tracking questions."""

from datetime import timedelta

from ..models import Intent, OrderStatus, Task, WorkerResult
from .base import WorkerAgent

SHIPPING_DAYS = 5


class OrderQueryAgent(WorkerAgent):
    name = "OrderQueryAgent"
    intent = Intent.ORDER_QUERY

    def process(self, task: Task) -> WorkerResult:
        order, error = self._load_owned_order(task)
        if error:
            return error

        if order is None:
            orders = self.store.orders_for_customer(task.request.customer_id)
            if not orders:
                return self._fail("I couldn't find any orders on your account.")
            return WorkerResult(
                worker=self.name,
                intent=self.intent,
                success=True,
                message="Here are your recent orders:\n" + self._list_orders(orders)
                + "\nShare an order ID if you'd like details on one of them.",
                data={"order_ids": [o.order_id for o in orders]},
                required_facts=[o.order_id for o in orders],
            )

        items = ", ".join(f"{i.quantity}x {i.name}" for i in order.items)
        lines = [
            f"Order {order.order_id} ({items}, total ${order.total:.2f}) "
            f"is currently {order.status.value}."
        ]
        facts = [order.order_id, f"{order.total:.2f}"]

        if order.status == OrderStatus.PROCESSING:
            lines.append("It is being prepared and should ship within 1-2 business days.")
        elif order.status == OrderStatus.SHIPPED:
            eta = order.order_date + timedelta(days=SHIPPING_DAYS)
            lines.append(f"Estimated delivery: {eta:%B %d, %Y}.")
            facts.append(f"{eta:%B %d, %Y}")
        elif order.status == OrderStatus.DELIVERED and order.delivery_date:
            lines.append(f"It was delivered on {order.delivery_date:%B %d, %Y}.")
            facts.append(f"{order.delivery_date:%B %d, %Y}")

        if order.tracking_number and order.status != OrderStatus.CANCELLED:
            lines.append(f"Tracking number: {order.tracking_number}.")
            facts.append(order.tracking_number)

        return WorkerResult(
            worker=self.name,
            intent=self.intent,
            success=True,
            message=" ".join(lines),
            data={"order_id": order.order_id, "status": order.status.value},
            required_facts=facts,
        )
