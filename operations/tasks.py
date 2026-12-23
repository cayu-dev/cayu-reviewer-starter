"""The queue of reviews: one for each commit, and what the earlier ones of a pull request said."""

from __future__ import annotations

import hashlib
from itertools import count
from typing import Any

from cayu import CayuApp
from cayu.tasks import Task, TaskCreate, TaskOrder, TaskQuery

from configuration.reviewer import is_sample
from domain.review import saved_review
from operations.approvals import is_live, last_proposal, was_refused

REVIEW = "reviewer-review"


def is_current(review_id: str) -> bool:
    """Whether a review belongs to what is reviewed now: the made-up shop, or the real repositories."""

    return review_id.startswith("sample-") == is_sample()


def _pull_prefix(repository: str, number: int) -> str:
    """A review of the made-up pull request is named apart, whatever its repository is called."""

    kind = "sample" if is_sample() else "review"
    return f"{kind}-{hashlib.sha256(f'{repository.lower()}#{number}'.encode()).hexdigest()[:16]}-"


async def _newest(app: CayuApp, repository: str, number: int, commit: str) -> tuple[Task | None, str]:
    """The newest review of a commit, the only one that says where the commit stands, and the id the
    next would take."""

    newest = None
    for attempt in count(1):
        task_id = f"{_pull_prefix(repository, number)}{commit[:12]}-{attempt}"
        task = await app.task_store.load_task(task_id)
        if task is None:
            return newest, task_id
        newest = task
    raise AssertionError("unreachable")


async def queue_review(
    app: CayuApp,
    repository: str,
    number: int,
    commit: str,
    *,
    again: bool = False,
    instead_of: str | None = None,
) -> str | None:
    """Queue the review of a commit, unless it has one; the new task's id.

    One that was skipped (the pull request was a draft, say) doesn't count. One that failed counts
    until a person asks `again`, or every look would pay for it anew. A commit gets one posted
    review, so there is no other while that one is posted, declined or still to be decided. The
    review `instead_of` was taken back, and doesn't count either."""

    newest, task_id = await _newest(app, repository, number, commit)
    if newest is not None and newest.id != instead_of:
        if await _counts(app, newest) or not (again or (newest.result or {}).get("skipped")):
            return None
    await app.task_store.create_task(
        TaskCreate(
            task_id=task_id,
            type=REVIEW,
            title=f"Review {repository} {number} at {commit[:7]}",
            input={"repository": repository, "number": number, "commit": commit},
            restartable=True,
        )
    )
    return task_id


async def _counts(app: CayuApp, task: Task) -> bool:
    """Whether a commit has this review, or will. Not when it came to nothing, when a part failed and
    nothing was to be posted, or when its shape can't be read and nobody can decide about it any more,
    or when GitHub refused it."""

    if task.completed_at is None:
        return True
    _, outcome = await last_proposal(app, task.id)
    if is_live(outcome):
        return True
    review = saved_review(task.result)
    if review is None or (outcome and was_refused(outcome)):
        return False
    return review["to_post"] or not review["errors"]


async def was_replaced(app: CayuApp, task: Task) -> bool:
    """Whether its commit was given a newer review."""

    repository, number, commit = (task.input[name] for name in ("repository", "number", "commit"))
    newest, _ = await _newest(app, repository, number, commit)
    return newest is not None and newest.id != task.id


async def has_review(app: CayuApp, repository: str, number: int, commit: str) -> bool:
    """Whether a commit was reviewed, or will be."""

    newest, _ = await _newest(app, repository, number, commit)
    return newest is not None and await _counts(app, newest)


async def earlier_reviews(app: CayuApp, repository: str, number: int) -> dict[str, dict[str, Any]]:
    """The reviews this pull request had by their task's id, newest first, posted or not. Only the
    newest of each commit: GitHub's marker names the commit, so an older one would pass for posted too."""

    query = TaskQuery(
        type=REVIEW, q=_pull_prefix(repository, number), order_by=TaskOrder.CREATED_AT_DESC, limit=1000
    )
    tasks = await app.task_store.list_tasks(query)
    found, commits = {}, set()
    for task in tasks:
        if task.input["commit"] in commits or not (task.result or {}).get("review"):
            continue
        commits.add(task.input["commit"])
        if review := saved_review(task.result):
            found[task.id] = review
    return found
