"""An app on a pretend GitHub and a scripted model."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

from cayu import CayuApp
from cayu.approvals import HumanReviewContext, ToolApprovalDecision, ToolApprovalRequest
from cayu.budgets import ModelPrice, PriceBook
from cayu.evals import ScriptedModelProvider, scripted_structured_output
from cayu.providers import (
    GatewayPricesUnavailable,
    GatewayProvider,
    ModelProvider,
    ModelRequest,
    ModelStreamEvent,
)
from cayu.sessions import InMemorySessionStore
from cayu.tasks import (
    InMemoryTaskStore,
    Task,
    TaskOrder,
    TaskQuery,
    run_task_worker_until_idle,
)

from app import build_app
from operations.approvals import last_proposal
from operations.tasks import REVIEW
from operations.watchers import ASK, LOOK
from operations.workers import handler_for
from sample.answers import asked
from sample.github import PretendGitHub

REPOSITORY = "example/api"
STANDS = {"stands": True, "reason": "Nothing prevents it."}


def finding(code: str, *, path: str = "app.py", line: str = "R1", **said: str) -> dict[str, str]:
    return {
        "kind": "bug",
        "path": path,
        "line": line,
        "code": code,
        "title": "Wrong",
        "why": "Because.",
        "how": "Run it.",
    } | said


def model(find: Callable[[str], list[dict[str, str]]], verdict: Any = STANDS) -> ScriptedModelProvider:
    """A model that answers "what is wrong?" with `find` and "is this true?" with `verdict`."""

    def respond(request: Any) -> Any:
        question = asked(request)
        if question.startswith("Someone says"):
            return scripted_structured_output(verdict(question) if callable(verdict) else verdict)
        return scripted_structured_output({"findings": find(question)})

    return ScriptedModelProvider(response_factory=respond)


def spending(tokens: int, *, judging: int = 0, name: str = "openai") -> ScriptedModelProvider:
    """A model that finds a problem and lets it stand, for that many tokens each. With `judging`, it finds
    another one too, and looks at that second one for so many."""

    def respond(request: Any) -> Any:
        question = asked(request)
        judges = question.startswith("Someone says")
        used = judging if judges and "about line R1 " in question else tokens
        found = [finding("TWO"), *([finding("one")] if judging else [])]
        usage = {"input_tokens": used, "output_tokens": 0, "total_tokens": used}
        *said, last = scripted_structured_output(STANDS if judges else {"findings": found})
        return [*said, ModelStreamEvent.completed({**last.payload, "usage": usage})]

    return ScriptedModelProvider(response_factory=respond, name=name)


class PricedGateway(GatewayProvider):
    """A Cayu Gateway that alone knows what its model costs, with a scripted model behind it."""

    def __init__(self, model_id: str, scripted: ScriptedModelProvider) -> None:
        super().__init__(base_url="https://gateway.example.com/v1", api_key="unused")
        self._model_id, self._scripted = model_id, scripted
        self.says_prices = True

    async def _price_book(self, *, retry: bool) -> PriceBook:
        if not self.says_prices:
            raise GatewayPricesUnavailable("The Gateway didn't answer.")
        price = ModelPrice.fixed(
            provider_name=self.name, model=self._model_id, input_per_million=1, output_per_million=1
        )
        return PriceBook(prices=(price,))

    async def price_book(self) -> PriceBook:
        return await self._price_book(retry=True)

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelStreamEvent]:
        async for event in self._scripted.stream(request):
            yield event


def questions(provider: ScriptedModelProvider) -> list[str]:
    return [asked(request) for request in provider.requests]


def make_app(github: PretendGitHub, provider: ModelProvider | None, old: CayuApp | None = None) -> CayuApp:
    """`old` gives its stores to the new app, as when a new version of the agent is deployed."""

    stores = {
        "session_store": old.session_store if old else InMemorySessionStore(),
        "task_store": old.task_store if old else InMemoryTaskStore(),
    }
    return build_app(provider=provider, github=github, **stores)


async def work(app: CayuApp, github: PretendGitHub | None) -> None:
    """What the worker does until nothing is left to do."""

    query = TaskQuery(types=(LOOK, ASK, REVIEW))
    await run_task_worker_until_idle(
        app, app.task_store, handler_for(app, github), worker_id="test", query=query
    )


async def reviews(app: CayuApp) -> list[Task]:
    return await app.task_store.list_tasks(TaskQuery(type=REVIEW, order_by=TaskOrder.CREATED_AT_ASC))


async def shown(app: CayuApp, review_id: str) -> Any:
    """What a person sees in the Inbox before they decide."""

    _, waiting = await last_proposal(app, review_id)
    assert waiting is not None
    reader = HumanReviewContext(recipient="person", purpose="approvals")
    return await app.inspect_human_review(waiting.session_id, context=reader)


async def decide(
    app: CayuApp, review_id: str, decision: ToolApprovalDecision, reason: str | None = None
) -> None:
    _, waiting = await last_proposal(app, review_id)
    assert waiting is not None
    request = ToolApprovalRequest(
        session_id=waiting.session_id,
        approval_id=waiting.approval_id,
        tool_round_id=waiting.tool_round_id,
        tool_call_id=waiting.tool_call_id,
        decision=decision,
        reason=reason,
        review_reference=(await shown(app, review_id)).reference,
    )
    async for _ in app.resolve_tool_approval(request):
        pass
