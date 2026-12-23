"""GENERATED. `/app/task-series`: the Agent's recurring work, as its task store keeps it.

A task series (`TaskStore.save_task_series`, or `reconcile_task_series` for the series the
Agent's configuration names) queues one task for each occurrence of its timetable. The
TaskSeries block in the web app shows them:

- `GET /app/task-series`: every stored series, by id, with its timetable, whether it is
  paused, its next occurrence and the task queued for it, and its last run and how it ended;
- `POST /app/task-series/{series_id}/pause` and `.../resume`: what `cayu task series pause`
  and `resume` do, for a role that may change things.

A series spans every task it queues, so these routes are for an Agent whose people are its
operators, who see every task on the Developer dashboard; Cayu's own `/api/task-series`
refuses a person whose task reads are scoped. The list carries an ETag (`cayu.server.etag`),
so a read of unchanged series costs a 304 with no body.

What a read costs: the store's list of series, then for each one a read of its next task,
a search of its own occurrences, newest first, for its last run, which usually ends on the
first page, a read for each retry of the occurrences shown, and a read of the series again
to check it didn't move on meanwhile.
"""

from __future__ import annotations

from typing import Literal

from cayu import CayuApp
from cayu.server.etag import tagged_json
from cayu.server.operator_sign_in import may_change_dependency
from cayu.tasks import (
    Task,
    TaskOrder,
    TaskQuery,
    TaskSeriesState,
    TaskStatus,
    TaskStore,
    task_occurrence,
)
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from integrations.http.generated.whoami import Person, PersonDependency

# Series read at a time: the most one `TaskStore.list_task_series` call returns.
SERIES_PAGE = 1000
# Occurrences read at a time while looking for a series' last run: the newest two are the
# occurrence queued now and the run before it. Occurrences withdrawn when the timetable
# changed can come between them, and the search reads on page by page.
OCCURRENCE_PAGE = 2
# What a series' store records on an occurrence it withdrew before it ran, when the
# timetable or the task changed (`save_task_series(requeue=True)`, `reconcile_task_series`).
WITHDRAWN = "task_series_occurrence_withdrawn"

_ENDED = {
    TaskStatus.COMPLETED,
    TaskStatus.FAILED,
    TaskStatus.CANCELLED,
    TaskStatus.DEPENDENCY_SKIPPED,
}

# How an occurrence ended. `skipped`: it started past its grace in a series that skips late
# occurrences, or a dependency was skipped; `not_run`: its series was paused or deleted
# before it ran (`series_task_handler` completes it without running the work).
Outcome = Literal["completed", "failed", "cancelled", "skipped", "not_run"]


class Occurrence(BaseModel):
    # The task first queued for the occurrence; a retry has its own.
    task_id: str
    # When it was due: its time on the timetable, or the time a person moved it to.
    at: str
    # The status of its newest attempt.
    status: str
    attempts: int
    started_at: str | None
    ended_at: str | None
    # None while it hasn't ended.
    outcome: Outcome | None


class TaskSeriesView(BaseModel):
    id: str
    title: str
    task_type: str
    # Exactly one of `cron` (read in `timezone`) and `every_seconds`.
    cron: str | None
    every_seconds: int | None
    timezone: str
    paused: bool
    # Occurrences the series jumped over because nothing queued them in time.
    missed_occurrences: int
    last_missed_at: str | None
    updated_at: str
    # The occurrence queued now, while it hasn't ended.
    next: Occurrence | None
    # The newest occurrence before it, followed through its retries.
    last: Occurrence | None


def series_store(app: CayuApp) -> TaskStore | None:
    """The Agent's task store, if it keeps task series."""

    store = app.task_store
    return store if store is not None and store.supports_task_series else None


async def list_series(app: CayuApp) -> list[TaskSeriesView]:
    """Every stored series, in `series_id` order; none when the store keeps no series."""

    store = series_store(app)
    if store is None:
        return []
    states: list[TaskSeriesState] = []
    while True:
        page = await store.list_task_series(limit=SERIES_PAGE, offset=len(states))
        states.extend(page)
        if len(page) < SERIES_PAGE:
            break
    return [await series_view(store, state) for state in states]


async def series_view(store: TaskStore, state: TaskSeriesState) -> TaskSeriesView:
    """``state``'s row. Its reads aren't one snapshot: when the series moved on while they
    ran (an occurrence ended and the next was queued), the row is read again from the
    series as it is now, so a newly queued occurrence never shows as the last run."""

    while True:
        view = await _series_row(store, state)
        now = await store.load_task_series(state.series.series_id)
        if now is None or (now.revision, now.next_task_id) == (
            state.revision,
            state.next_task_id,
        ):
            return view
        state = now


async def _series_row(store: TaskStore, state: TaskSeriesState) -> TaskSeriesView:
    series = state.series
    recurrence = series.recurrence
    queued = (
        None
        if state.next_task_id is None
        else await store.load_task(state.next_task_id)
    )
    upcoming = None if queued is None else await _occurrence(store, queued)
    if upcoming is not None and upcoming.outcome is not None:
        # It has ended and nothing is queued after it: it is the last run.
        upcoming = None
    return TaskSeriesView(
        id=series.series_id,
        title=series.task.title or series.task.type,
        task_type=series.task.type,
        cron=recurrence.cron,
        every_seconds=recurrence.every_seconds,
        timezone=recurrence.timezone,
        paused=state.paused,
        missed_occurrences=state.missed_occurrences,
        last_missed_at=(
            None if state.last_missed_at is None else state.last_missed_at.isoformat()
        ),
        updated_at=state.updated_at.isoformat(),
        next=upcoming,
        last=await _last_run(
            store, state, after=None if upcoming is None else upcoming.task_id
        ),
    )


async def _last_run(
    store: TaskStore, state: TaskSeriesState, *, after: str | None
) -> Occurrence | None:
    """The newest occurrence other than ``after`` (the one queued now) that was not
    withdrawn before it started."""

    series_id = state.series.series_id
    offset = 0
    while True:
        page = await store.list_tasks(
            TaskQuery(
                # An occurrence's id is `<series>@<time>` (`occurrence_task_id`). Not
                # narrowed by the task type: a series' template may have changed since.
                q=f"{series_id}@",
                order_by=TaskOrder.CREATED_AT_DESC,
                limit=OCCURRENCE_PAGE,
                offset=offset,
            )
        )
        for task in page:
            found = task_occurrence(task)
            if found is None or found[0] != series_id or task.id == after:
                continue
            if task.retry_series is not None and task.retry_series.attempt > 1:
                continue
            if (
                task.status is TaskStatus.CANCELLED
                and (task.error or {}).get("code") == WITHDRAWN
            ):
                continue
            return await _occurrence(store, task)
        if len(page) < OCCURRENCE_PAGE:
            return None
        offset += OCCURRENCE_PAGE


async def _occurrence(store: TaskStore, first: Task) -> Occurrence | None:
    found = task_occurrence(first)
    if found is None:
        return None
    latest = first
    # A failed attempt of a series with a retry policy is retried as a task of its own.
    while latest.retry_series is not None and latest.retry_series.successor_task_id:
        successor = await store.load_task(latest.retry_series.successor_task_id)
        if successor is None:
            break
        latest = successor
    return Occurrence(
        task_id=first.id,
        at=(first.available_at or found[1]).isoformat(),
        status=latest.status.value,
        attempts=1 if latest.retry_series is None else latest.retry_series.attempt,
        started_at=None if first.started_at is None else first.started_at.isoformat(),
        ended_at=(
            latest.completed_at.isoformat()
            if latest.status in _ENDED and latest.completed_at is not None
            else None
        ),
        outcome=_outcome(latest),
    )


def _outcome(task: Task) -> Outcome | None:
    if task.status not in _ENDED:
        return None
    result = task.result or {}
    if result.get("series_paused") is True:
        return "not_run"
    if (
        result.get("series_skipped") is True
        or task.status is TaskStatus.DEPENDENCY_SKIPPED
    ):
        return "skipped"
    if task.status is TaskStatus.COMPLETED:
        return "completed"
    return "failed" if task.status is TaskStatus.FAILED else "cancelled"


def router(app: CayuApp, *, person: PersonDependency) -> APIRouter:
    """The task series routes, relative to /app: every operator reads them, and a role
    that may change things pauses and resumes a series."""

    routes = APIRouter()
    changer = may_change_dependency(person)

    @routes.get("/task-series")
    async def get_task_series(
        request: Request,
        response: Response,
        signed_in: Person = Depends(person),  # noqa: B008
    ) -> list[TaskSeriesView]:
        # Unchanged series cost a 304 with no body.
        return tagged_json(request, response, await list_series(app))

    async def set_paused(series_id: str, paused: bool) -> TaskSeriesView:
        store = series_store(app)
        if store is None:
            raise HTTPException(404, "This Agent's task store keeps no task series.")
        try:
            state = await store.set_task_series_paused(series_id, paused)
        except KeyError:
            raise HTTPException(404, f"No task series {series_id}.") from None
        return await series_view(store, state)

    @routes.post("/task-series/{series_id:path}/pause")
    async def pause_task_series(
        series_id: str,
        signed_in: Person = Depends(changer),  # noqa: B008
    ) -> TaskSeriesView:
        """Pause a series: an occurrence that ends queues nothing more."""

        return await set_paused(series_id, True)

    @routes.post("/task-series/{series_id:path}/resume")
    async def resume_task_series(
        series_id: str,
        signed_in: Person = Depends(changer),  # noqa: B008
    ) -> TaskSeriesView:
        """Resume a series; its next occurrence is queued if nothing is."""

        return await set_paused(series_id, False)

    return routes
