"""Asking a person before a review is posted, and asking again when that came to nothing."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from itertools import count
from typing import Any

from cayu import CayuApp
from cayu.approvals import ToolCallProposalOutcome, ToolCallProposalStatus
from cayu.events import Event, EventType

from agents.agent import AGENT
from domain.review import compose, headline
from tools.post_review import PostReview


async def last_proposal(app: CayuApp, review_id: str) -> tuple[str, ToolCallProposalOutcome | None]:
    """Where a review's posting stands, and the session id its next proposal would take."""

    outcome = None
    for attempt in count(1):
        session_id = f"{review_id}-post" if attempt == 1 else f"{review_id}-post-{attempt}"
        found = await app.read_tool_call_proposal(session_id)
        if found is None:
            return session_id, outcome
        outcome = found
    raise AssertionError("unreachable")


def was_never_asked(outcome: ToolCallProposalOutcome) -> bool:
    """Whether Cayu stopped before it asked anyone, as it does once the budget is spent."""

    return outcome.status is ToolCallProposalStatus.UNSETTLED and outcome.approval_id is None


async def was_budget_spent(app: CayuApp, outcome: ToolCallProposalOutcome) -> bool:
    """Whether nobody was asked because the budget is used up, which only a new day or budget
    changes. Cayu also stops when it can't price what was spent, and that can pass in a minute."""

    events = await app.session_store.load_events(outcome.session_id)
    checks = [event.payload for event in events if event.type == EventType.BUDGET_LIMIT_REACHED]
    return any(Decimal(check["actual"]) >= Decimal(check["maximum"]) for check in checks)


async def why_not_asked(app: CayuApp, outcome: ToolCallProposalOutcome) -> str:
    events = await app.session_store.load_events(outcome.session_id)
    return limit_message(events) or outcome.reason or "Cayu stopped before it asked."


def limit_message(events: Iterable[Event]) -> str | None:
    """What a session that stopped on a limit, such as the budget, says about it."""

    said = [event.payload.get("message") for event in events if event.type == EventType.SESSION_LIMIT_REACHED]
    return said[-1] if said else None


def is_waiting(outcome: ToolCallProposalOutcome) -> bool:
    """Whether a person has yet to answer, or did and the review is being posted. Not when nobody
    can approve it any more, because the agent changed since it asked, or when its worker was lost
    for good while posting: those are asked again, and the review's marker keeps it single."""

    if outcome.status is ToolCallProposalStatus.PENDING_APPROVAL:
        return outcome.approval_refusal is None
    if was_never_asked(outcome):
        return False
    return outcome.status is ToolCallProposalStatus.UNSETTLED and not outcome.abandoned


def is_answered(outcome: ToolCallProposalOutcome) -> bool:
    return outcome.status in (ToolCallProposalStatus.COMPLETED, ToolCallProposalStatus.DENIED)


def was_refused(outcome: ToolCallProposalOutcome) -> bool:
    """Whether GitHub said no to the review, and not only for the moment (tools/post_review.py)."""

    said = outcome.result.structured if outcome.result is not None else None
    return outcome.status is ToolCallProposalStatus.FAILED and bool((said or {}).get("refused"))


def is_live(outcome: ToolCallProposalOutcome | None) -> bool:
    """Whether its author has the review, or a person decided or can still decide about it."""

    return outcome is not None and (is_answered(outcome) or is_waiting(outcome))


async def withdraw(app: CayuApp, outcome: ToolCallProposalOutcome | None) -> None:
    """Take a question nobody can approve out of the Inbox."""

    if outcome is not None and outcome.approval_refusal is not None:
        await app.close_session(
            outcome.session_id, reason="The agent changed since it asked, so it asks again."
        )


async def propose(app: CayuApp, review_id: str, result: dict[str, Any]) -> str | None:
    """Ask for the review to be posted, unless that was asked and answered, still waits, or was
    refused by GitHub for good. A post that failed otherwise, or a question that ended without an
    answer, is asked again. Returns why it couldn't be asked: nobody should approve what can't be
    done."""

    session_id, outcome = await last_proposal(app, review_id)
    if is_live(outcome):
        return None
    if outcome is not None and was_refused(outcome):
        return None
    tool = app.get_agent(AGENT.name).tools[PostReview.spec.name].tool
    assert isinstance(tool, PostReview)
    if problem := await tool.connection_problem():
        return problem
    await withdraw(app, outcome)
    arguments = {name: result[name] for name in ("repository", "number", "commit")} | compose(
        result["review"]
    )
    title = (
        f"Post a review on {result['repository']} {result['number']} at {result['commit'][:7]}: "
        f"{headline(result['review'])}"
    )
    outcome = await app.propose_tool_call(
        AGENT.name, PostReview.spec.name, arguments, session_id=session_id, title=title
    )
    return await why_not_asked(app, outcome) if was_never_asked(outcome) else None
