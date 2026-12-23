"""Orders, and giving money back for them."""

from dataclasses import dataclass, field

from shop import payments


@dataclass
class Order:
    id: str
    payment_id: str
    total_cents: int
    #: What was given back, by the id of the request that asked for it.
    refunds: dict[str, int] = field(default_factory=dict)

    @property
    def refunded_cents(self) -> int:
        return sum(self.refunds.values())


def refund_order(order: Order, request_id: str) -> None:
    """Give the whole order back."""

    if order.refunds:
        raise ValueError("This order was refunded.")
    payments.refund(order.payment_id, order.total_cents, key=f"{order.id}:{request_id}")
    order.refunds[request_id] = order.total_cents
