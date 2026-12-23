"""The queue of reviews: one for each commit, and what the earlier ones of a pull request said."""

from __future__ import annotations

import hashlib
from itertools import count
from typing import Any

from cayu import CayuApp
from cayu.tasks import Task, TaskCreate, TaskOrder, TaskQuery

from configuration.reviewer import is_sample
from domain.review import saved_review
from operations.approvals import is_live, last_proposal

REVIEW = "reviewer-review"


def is_current(review_id: str) -> bool:
    """Whether a review belongs to what is reviewed now: the made-up shop, or the real repositories."""

    return review_id.startswith("sample-") == is_sample()


def _pull_prefix(repository: str, number: int) -> str:
    """A review of the made-up pull request is named apart, whatever its repository is called."""

    kind = "sample" if is_sample() else "review"
    return f"{kind}-{hashlib.sha256(f'{repository.lower()}#{number}'.encode()).hexdigest()[:16]}-"


async def queue_review(
    app: CayuApp, repository: str, number: int, commit: str, *, again: bool = False
) -> str | None:
    """Queue the review of a commit, unless it has one; the new task's id.

    One that was skipped (the pull request was a draft, say) doesn't count. One that failed counts
    until a person asks `again`, or every look would pay for it anew. A commit gets one posted
    review, so there is no other while that one is posted, declined or still to be decided."""

    for attempt in count(1):
        task_id = f"{_pull_prefix(repository, number)}{commit[:12]}-{attempt}"
        task = await app.task_store.load_task(task_id)
        if task is None:
            request = {"repository": repository, "number": number, "commit": commit}
            await app.task_store.create_task(
                TaskCreate(
                    task_id=task_id,
                    type=REVIEW,
                    title=f"Review {repository} {number} at {commit[:7]}",
                    input=request,
                    restartable=True,
                )
            )
            return task_id
        if await _counts(app, task) or not (again or (task.result or {}).get("skipped")):
            return None
    raise AssertionError("unreachable")


async def _counts(app: CayuApp, task: Task) -> bool:
    """Whether a commit has this review, or will. Not when it came to nothing, when a part failed and
    nothing was to be posted, or when its shape can't be read and nobody can decide about it any more."""

    if task.completed_at is None:
        return True
    review = saved_review(task.result)
    if review is None:
        return is_live((await last_proposal(app, task.id))[1])
    return review["to_post"] or not review["errors"]


async def has_review(app: CayuApp, repository: str, number: int, commit: str) -> bool:
    """Whether a commit was reviewed, or will be."""

    query = TaskQuery(type=REVIEW, q=f"{_pull_prefix(repository, number)}{commit[:12]}-", limit=1000)
    tasks = await app.task_store.list_tasks(query)
    return any([await _counts(app, task) for task in tasks])


async def earlier_reviews(app: CayuApp, repository: str, number: int) -> dict[str, dict[str, Any]]:
    """The reviews this pull request had by their task's id, newest first, posted or not."""

    query = TaskQuery(
        type=REVIEW, q=_pull_prefix(repository, number), order_by=TaskOrder.CREATED_AT_DESC, limit=1000
    )
    tasks = await app.task_store.list_tasks(query)
    return {task.id: review for task in tasks if (review := saved_review(task.result))}
