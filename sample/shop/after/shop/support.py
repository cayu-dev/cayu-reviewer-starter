"""What the support team's page calls."""

from shop.orders import Order, refund_order


def refund_button(order: Order, form: dict[str, str]) -> str:
    # The page puts a new request_id in every form it shows, and sends the same form again after
    # a timeout.
    refund_order(order, int(form["amount_cents"]), form["request_id"])
    return f"Refunded {order.refunded_cents / 100:.2f}"
