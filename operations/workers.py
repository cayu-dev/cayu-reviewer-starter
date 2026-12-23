"""`cayu worker reviewer`: looks for pull requests on a schedule and reviews them, one at a time."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from cayu import CayuApp
from cayu.connections import ConnectionClient
from cayu.tasks import (
    Task,
    TaskCreate,
    TaskMisfirePolicy,
    TaskQuery,
    TaskRecurrence,
    TaskSeries,
    complete_managed_task,
    run_task_worker,
    run_task_worker_until_idle,
    series_task_handler,
    worker_until_idle_requested,
)
from cayu.tasks.cloud_worker_exits import cloud_worker_id

from configuration.reviewer import SCHEDULE, TIMEZONE
from integrations.github import NOT_CONNECTED, connect
from operations.review import read_again, review_pull
from operations.tasks import REVIEW
from operations.watchers import ASK, LOOK, ask, look


def handler_for(app: CayuApp, client: ConnectionClient | None) -> Any:
    async def handle(app: CayuApp, task: Task, worker_id: str) -> None:
        if task.type == LOOK:
            result = await look(app, client)
            for gap in result["gaps"]:
                print(f"reviewer: {gap}", flush=True)
        elif task.type == ASK:
            result = await ask(app, client, task)
        elif client is None:
            result = read_again(task, NOT_CONNECTED)
        else:
            result = await review_pull(app, client, task)
        await complete_managed_task(app.task_store, task, worker_id, result)

    return series_task_handler(app.task_store, handle)


async def ensure_schedule(app: CayuApp) -> None:
    """Save the schedule of looks, or move it when SCHEDULE or TIMEZONE changed."""

    task = TaskCreate(type=LOOK, title="Look for changed pull requests", restartable=True)
    state = await app.task_store.load_task_series(LOOK)
    start_at = state.series.recurrence.start_at if state else datetime.now(UTC)
    series = TaskSeries(
        series_id=LOOK,
        recurrence=TaskRecurrence(cron=SCHEDULE, timezone=TIMEZONE, start_at=start_at),
        task=task,
        # However many looks were missed while nothing ran, one late look finds everything.
        misfire_policy=TaskMisfirePolicy.FIRE_ONCE,
    )
    if state is None:
        # The first look is now, so that a new agent shows something before its first quarter hour.
        await app.task_store.create_task(task)
    if state is None or state.series != series:
        await app.task_store.save_task_series(series, requeue=True)


async def run_worker(app: CayuApp, stop: Any) -> Any:
    """On Cayu Cloud it returns when idle and is woken for the next look or event."""

    await ensure_schedule(app)
    handler = handler_for(app, connect())
    options = {
        "worker_id": await cloud_worker_id(f"reviewer-{uuid4().hex[:12]}"),
        "query": TaskQuery(types=(LOOK, ASK, REVIEW)),
    }
    if worker_until_idle_requested():
        return await run_task_worker_until_idle(app, app.task_store, handler, **options)
    return await run_task_worker(
        app,
        app.task_store,
        handler,
        stop=stop,
        # This is the only worker (pyproject.toml), so a task whose worker was killed is free to
        # start over. It reuses every answer the model gave before (operations/review.py).
        reconcile_abandoned_after_s=120,
        restart_abandoned=True,
        **options,
    )
