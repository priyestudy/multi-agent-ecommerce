"""Shared data models used by the supervisor and worker agents."""

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any


class Intent(str, Enum):
    ORDER_QUERY = "order_query"
    REFUND_REQUEST = "refund_request"
    COMPLAINT = "complaint"
    UNKNOWN = "unknown"


class OrderStatus(str, Enum):
    PROCESSING = "processing"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


@dataclass
class OrderItem:
    sku: str
    name: str
    quantity: int
    unit_price: float

    @property
    def subtotal(self) -> float:
        return round(self.quantity * self.unit_price, 2)


@dataclass
class Order:
    order_id: str
    customer_id: str
    items: list[OrderItem]
    status: OrderStatus
    order_date: date
    delivery_date: date | None = None
    tracking_number: str | None = None
    refunded_amount: float = 0.0

    @property
    def total(self) -> float:
        return round(sum(item.subtotal for item in self.items), 2)

    @property
    def refundable_amount(self) -> float:
        return round(max(self.total - self.refunded_amount, 0.0), 2)


@dataclass
class CustomerRequest:
    customer_id: str
    message: str
    session_id: str | None = None  # set to remember context between messages


@dataclass
class Task:
    """A unit of work the supervisor hands to a worker."""

    intent: Intent
    request: CustomerRequest
    order_id: str | None = None


@dataclass
class WorkerResult:
    worker: str
    intent: Intent
    success: bool
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    # Deterministic reply before any LLM rephrasing; the reviewer falls back to it.
    draft: str = ""
    # Facts that must survive any rephrasing (order IDs, amounts, ticket IDs).
    required_facts: list[str] = field(default_factory=list)
    needs_escalation: bool = False


@dataclass
class ReviewResult:
    approved: bool
    issues: list[str] = field(default_factory=list)


@dataclass
class SupervisorResponse:
    reply: str
    results: list[WorkerResult]
    escalated: bool
    trace: list[str]
    session_id: str | None = None
