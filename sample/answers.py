"""Prepared answers to the sample pull request, for the tests, the evals and the recorded example.
They were written by hand: no model said this."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from cayu.evals import ScriptedModelProvider, scripted_structured_output
from cayu.providers import ModelRequest, ModelStreamEvent
from cayu.runtime import ExecutionProfileBehaviorIdentity

BUG = {
    "kind": "bug",
    "path": "shop/orders.py",
    "line": "R24",
    "code": "    if amount_cents <= 0 or amount_cents > order.total_cents:",
    "title": "An order can be refunded for more than it cost",
    "why": (
        "The check compares each refund with the order's total and ignores what was given back before. "
        "The payment provider doesn't know our orders and refunds what it is asked to."
    ),
    "how": (
        "Refund 60.00 of a 100.00 order twice, from two forms. Both pass the check, and the customer gets 120.00 back."
    ),
}
ODDITY = {
    "kind": "bug",
    "path": "shop/orders.py",
    "line": "R29",
    "code": "        pass",
    "title": "A failed refund is recorded as done",
    "why": "The error from the payment provider is ignored, and the order is then marked as refunded.",
    "how": "Make payments.refund raise AlreadyRefunded. The refund is recorded although the call failed.",
}
BUG_STANDS = {
    "stands": True,
    "reason": (
        "refund_order never reads order.refunded_cents, payments.refund has no limit of its own, and each "
        "form has a new request_id."
    ),
}
ODDITY_FALLS = {
    "stands": False,
    "reason": (
        "payments.refund raises AlreadyRefunded only when this same request was paid earlier, so recording "
        "it is right."
    ),
}


class PreparedModel(ScriptedModelProvider):
    """Answers each of the agent's two questions about the sample."""

    def __init__(self) -> None:
        super().__init__(response_factory=answer)

    @property
    def execution_profile_identity(self) -> ExecutionProfileBehaviorIdentity:
        # A reply function is opaque; this names it the same way in every process.
        return ExecutionProfileBehaviorIdentity(
            name="reviewer.sample.prepared-model", behavior_version="1", implementation_version="1"
        )


def asked(request: ModelRequest) -> str:
    """The text of the question the agent put to the model."""

    return "\n".join(
        part.text for message in request.messages if message.role == "user" for part in message.content
        if getattr(part, "text", None)
    )  # fmt: skip


def answer(request: ModelRequest) -> Sequence[ModelStreamEvent]:
    question = asked(request)
    result: dict[str, Any]
    if BUG["title"] in question:
        result = BUG_STANDS
    elif ODDITY["title"] in question:
        result = ODDITY_FALLS
    else:
        result = {"findings": [BUG, ODDITY] if BUG["code"] in question else []}
    return scripted_structured_output(result)
