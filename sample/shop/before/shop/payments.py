"""The payment provider."""

import provider


class AlreadyRefunded(Exception):
    """The provider did the refund this key names earlier. The customer got the money, once."""


def refund(payment_id: str, amount_cents: int, key: str) -> None:
    """Send money back to the customer.

    A key names one refund. Sending it again moves no money and raises AlreadyRefunded, so a
    caller that isn't sure whether its first call arrived sends the same key again.
    The provider doesn't know our orders: it refunds what it is asked to.
    """

    answer = provider.post("/refunds", payment=payment_id, amount=amount_cents, key=key)
    if answer.status == 409:
        raise AlreadyRefunded(key)
    answer.raise_for_status()
