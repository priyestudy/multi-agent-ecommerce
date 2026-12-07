"""In-memory data store that stands in for the platform's order, refund and ticket systems."""

import itertools
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .models import Order, OrderItem, OrderStatus


@dataclass
class RefundRecord:
    refund_id: str
    order_id: str
    customer_id: str
    amount: float
    status: str  # "approved" | "pending_approval"
    reason: str
    created_at: datetime


@dataclass
class ComplaintTicket:
    ticket_id: str
    customer_id: str
    order_id: str | None
    category: str
    priority: str
    description: str
    created_at: datetime
    status: str = "open"


class DataStore:
    def __init__(self) -> None:
        self.orders: dict[str, Order] = {}
        self.refunds: list[RefundRecord] = []
        self.tickets: list[ComplaintTicket] = []
        self._refund_seq = itertools.count(1001)
        self._ticket_seq = itertools.count(5001)

    # Orders
    def add_order(self, order: Order) -> None:
        self.orders[order.order_id] = order

    def get_order(self, order_id: str) -> Order | None:
        return self.orders.get(order_id.upper())

    def orders_for_customer(self, customer_id: str) -> list[Order]:
        orders = [o for o in self.orders.values() if o.customer_id == customer_id]
        return sorted(orders, key=lambda o: o.order_date, reverse=True)

    # Refunds
    def create_refund(
        self, order: Order, amount: float, status: str, reason: str
    ) -> RefundRecord:
        record = RefundRecord(
            refund_id=f"RF-{next(self._refund_seq)}",
            order_id=order.order_id,
            customer_id=order.customer_id,
            amount=round(amount, 2),
            status=status,
            reason=reason,
            created_at=datetime.now(),
        )
        self.refunds.append(record)
        if status == "approved":
            order.refunded_amount = round(order.refunded_amount + amount, 2)
        return record

    def pending_refund_for(self, order_id: str) -> RefundRecord | None:
        for record in self.refunds:
            if record.order_id == order_id and record.status == "pending_approval":
                return record
        return None

    # Complaints
    def create_ticket(
        self,
        customer_id: str,
        order_id: str | None,
        category: str,
        priority: str,
        description: str,
    ) -> ComplaintTicket:
        ticket = ComplaintTicket(
            ticket_id=f"TCK-{next(self._ticket_seq)}",
            customer_id=customer_id,
            order_id=order_id,
            category=category,
            priority=priority,
            description=description,
            created_at=datetime.now(),
        )
        self.tickets.append(ticket)
        return ticket


def seed_store() -> DataStore:
    """Create a store with sample data. Dates are relative to today so the demo stays valid."""
    today = date.today()
    store = DataStore()

    store.add_order(Order(
        order_id="ORD-1001",
        customer_id="CUST-1",
        items=[OrderItem("SKU-HP-01", "Wireless Headphones", 1, 89.99)],
        status=OrderStatus.SHIPPED,
        order_date=today - timedelta(days=3),
        tracking_number="1Z999AA10123456784",
    ))
    store.add_order(Order(
        order_id="ORD-1002",
        customer_id="CUST-1",
        items=[
            OrderItem("SKU-MUG-02", "Ceramic Coffee Mug", 2, 12.50),
            OrderItem("SKU-BEAN-07", "Arabica Beans 1kg", 1, 24.00),
        ],
        status=OrderStatus.DELIVERED,
        order_date=today - timedelta(days=12),
        delivery_date=today - timedelta(days=8),
        tracking_number="1Z999AA10123456785",
    ))
    store.add_order(Order(
        order_id="ORD-1003",
        customer_id="CUST-1",
        items=[OrderItem("SKU-TV-55", "55-inch 4K TV", 1, 649.00)],
        status=OrderStatus.DELIVERED,
        order_date=today - timedelta(days=10),
        delivery_date=today - timedelta(days=5),
        tracking_number="1Z999AA10123456786",
    ))
    store.add_order(Order(
        order_id="ORD-1004",
        customer_id="CUST-2",
        items=[OrderItem("SKU-SHOE-42", "Running Shoes", 1, 120.00)],
        status=OrderStatus.DELIVERED,
        order_date=today - timedelta(days=60),
        delivery_date=today - timedelta(days=55),
    ))
    store.add_order(Order(
        order_id="ORD-1005",
        customer_id="CUST-2",
        items=[OrderItem("SKU-LAMP-03", "Desk Lamp", 1, 35.00)],
        status=OrderStatus.PROCESSING,
        order_date=today - timedelta(days=1),
    ))
    return store
