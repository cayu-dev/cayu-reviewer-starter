"""THE AGENT'S OWN. The Reviews page's routes: what was reviewed, and reviewing one now."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from cayu import CayuApp
from cayu.approvals import ToolCallProposalOutcome
from cayu.server.app_errors import AppErrorRoute, Invalid
from cayu.server.etag import tagged_json
from cayu.server.operator_sign_in import may_change_dependency
from cayu.tasks import Task, TaskQuery, TaskStatus
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from configuration.reviewer import (
    configured_repository,
    is_sample,
    repositories,
)
from domain.review import saved_review
from integrations.github import connect
from operations.approvals import (
    is_live,
    last_proposal,
    was_never_asked,
    was_refused,
    why_not_asked,
)
from operations.review import model_problem
from operations.tasks import REVIEW, is_current
from operations.watchers import ASK, LOOK, asked_for, last_look, outsiders
from sample.example import example

#: The page shows this many, newest first; Activity lists every one.
SHOWN = 20


class Asked(BaseModel):
    repository: str
    number: int = Field(ge=1)


def build_reviews_router(app: CayuApp, *, person: Any) -> APIRouter:
    router = APIRouter(route_class=AppErrorRoute)

    @router.get("/reviews")
    async def reviews(request: Request, response: Response, signed_in: Any = Depends(person)) -> Any:
        return tagged_json(request, response, await latest(app))

    @router.get("/reviews/outsiders")
    async def from_outside(signed_in: Any = Depends(person)) -> dict[str, Any]:
        """Pull requests that wait for a person to start their review (MEMBERS_ONLY)."""

        pulls, gaps = await outsiders(app, connect())
        return {"pulls": pulls, "gaps": gaps}

    @router.post("/reviews/ask", dependencies=[Depends(may_change_dependency(person))])
    async def ask(asked: Asked) -> dict[str, str]:
        """Queue the review of one pull request. Asking twice reviews its commit once."""

        repository = configured_repository(asked.repository.strip())
        if repository is None:
            raise Invalid(f"The agent isn't given {asked.repository}. Add it to REVIEWER_REPOSITORIES first.")
        request = {"repository": repository, "number": asked.number}
        task = await app.create_task(asked_for(request))
        return {"task_id": task.id}

    return router


async def latest(app: CayuApp) -> dict[str, Any]:
    tasks = app.task_store
    done = await tasks.latest_tasks(TaskQuery(type=REVIEW, limit=SHOWN))
    look = await tasks.latest_task(TaskQuery(type=LOOK))
    asked = await tasks.latest_tasks(TaskQuery(type=ASK, limit=SHOWN))
    looked = await last_look(app)
    refused = next((task for task in asked if not task.input.get("event")), None)
    no_model = model_problem(app)
    recorded = example() if is_sample() and no_model else None
    shown = [await _shown(app, task, looked) for task in _worth_showing(done)]
    # What waits for a person comes first; the rest stays newest first.
    shown.sort(key=lambda item: (item["posting"] or {}).get("status") != "pending_approval")
    return {
        "sample": is_sample(),
        "repositories": list(repositories()),
        "no_model": no_model,
        "working": await _working(app),
        "looked": look is not None,
        # What the newest look couldn't read, and why the last review asked for wasn't made.
        "gaps": _gaps(look, no_model),
        "refused": _refusal(refused),
        "reviews": shown,
        # Never beside a real review, so that nobody takes one for the other.
        "example": None if shown or saved_review(recorded) is None else recorded,
    }


def _worth_showing(done: list[Task]) -> Iterator[Task]:
    """Leaves out the made-up shop's once there are real repositories, and what was skipped for a
    good reason. One GitHub couldn't be read for is shown until it was tried again."""

    seen = set()
    for task in done:  # Newest first.
        if not is_current(task.id):
            continue
        commit = tuple(task.input[name] for name in ("repository", "number", "commit"))
        result = task.result or {}
        if not result.get("skipped") or (result.get("read_again") and commit not in seen):
            yield task
        seen.add(commit)


async def _shown(app: CayuApp, task: Task, looked: Task | None) -> dict[str, Any]:
    """A review as its page shows it, with where its posting stands now."""

    empty = dict.fromkeys(("title", "author", "url", "problem", "review", "not_asked"))
    result = empty | (task.result or {"problem": _error(task)})
    if result.get("read_again"):
        result = result | {"problem": f"{result['skipped']} The next look tries again."}
    posting = None
    if result["review"] and not saved_review(result):
        old = "It was saved before the agent changed, and can't be shown."
        _, outcome = await last_proposal(app, task.id)
        if is_live(outcome):  # Its posting goes on without us, with the text the person saw.
            posting = await _posting(app, outcome, None)
        else:
            old += " Ask for it again."
        result = result | {"problem": old, "review": None}
    elif result["review"] and not result["review"]["to_post"]:
        posting = {"status": "nothing_to_post", "reason": None, "url": None}
    elif result["review"]:
        _, outcome = await last_proposal(app, task.id)
        posting = await _posting(app, outcome, result["not_asked"])
        since = looked and task.completed_at and looked.created_at > task.completed_at
        moved_on = not is_live(outcome) and posting["status"] != "refused"
        if since and moved_on and task.id not in (looked.result or {}).get("waiting", ()):
            posting["status"] = "let_go"
    return {
        **{name: task.input[name] for name in ("repository", "number", "commit")},
        **{name: result[name] for name in ("title", "author", "problem", "review")},
        "url": None if is_sample() else result["url"],
        "id": task.id,
        "posting": posting,
    }


async def _posting(
    app: CayuApp, outcome: ToolCallProposalOutcome | None, not_asked: str | None
) -> dict[str, Any]:
    if outcome is None:
        return {"status": "not_asked", "reason": not_asked, "url": None}
    if was_never_asked(outcome):
        return {"status": "not_asked", "reason": await why_not_asked(app, outcome), "url": None}
    posted = outcome.result.structured if outcome.result is not None else None
    url = None if is_sample() else (posted or {}).get("url")
    status, reason = outcome.status.value, outcome.reason
    if status == "failed" and reason is None and outcome.result is not None:
        reason = outcome.result.content
    if not is_live(outcome) and outcome.approval_refusal:
        status = "outdated"
    elif was_refused(outcome):
        status = "refused"
    elif outcome.abandoned and status == "unsettled":
        status = "lost"
    return {"status": status, "reason": reason, "url": url}


def _error(task: Task) -> str:
    return str((task.error or {}).get("message") or f"The review was {task.status.value}.")


def _gaps(look: Task | None, no_model: str | None) -> list[str]:
    if look is None:
        return []
    if look.status is not TaskStatus.COMPLETED:
        return [f"The last look for pull requests failed: {_error(look)}"]
    return [gap for gap in (look.result or {}).get("gaps", []) if gap != no_model]


def _refusal(asked: Task | None) -> str | None:
    if asked is None:
        return None
    reason = (asked.result or {}).get("reason") if asked.status is TaskStatus.COMPLETED else _error(asked)
    return f"{asked.input['repository']} {asked.input['number']}: {reason}" if reason else None


async def _working(app: CayuApp) -> bool:
    for status in (TaskStatus.RUNNING, TaskStatus.CLAIMED, TaskStatus.PENDING):
        # One whose worker died is not running any more, though it keeps its status for a while.
        query = TaskQuery(types=(ASK, REVIEW), status=status, fenced_after_worker_loss=False, limit=1)
        if await app.task_store.list_tasks(query):
            return True
    return False
