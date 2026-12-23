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


def refund_order(order: Order, amount_cents: int, request_id: str) -> None:
    """Give back part of the order, or all of it. An order can be refunded in several parts."""

    if amount_cents <= 0 or amount_cents > order.total_cents:
        raise ValueError("A refund is at least 1 cent and at most what the customer paid.")
    try:
        payments.refund(order.payment_id, amount_cents, key=f"{order.id}:{request_id}")
    except payments.AlreadyRefunded:
        pass
    order.refunds[request_id] = amount_cents
