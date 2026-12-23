"""The recorded example the agent shows while no model is set up. Record it again after changing the
sample, its answers or the review's shape:

    uv run --no-sync python -m sample.example
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore

NOTE = "No model was asked: the answers below were written by hand."


def _path() -> Path:
    return Path(__file__).with_name("example.json")


def example() -> dict[str, Any]:
    return json.loads(_path().read_text("utf-8"))


async def record() -> dict[str, Any]:
    """The review of the sample, made by the agent's own code from the prepared answers."""

    from app import build_app
    from operations.review import review_pull
    from operations.tasks import queue_review
    from sample.answers import PreparedModel
    from sample.github import SAMPLE_NUMBER, SAMPLE_REPOSITORY, sample_github

    github = sample_github()
    sessions, tasks = InMemorySessionStore(), InMemoryTaskStore()
    async with build_app(
        provider=PreparedModel(), session_store=sessions, task_store=tasks, github=github
    ) as app:
        [pull] = await github.client().get(f"/repos/{SAMPLE_REPOSITORY}/pulls")
        review_id = await queue_review(app, SAMPLE_REPOSITORY, SAMPLE_NUMBER, pull["head"]["sha"])
        task = await app.task_store.load_task(review_id or "")
        assert task is not None
        return {"note": NOTE, **await review_pull(app, github, task)}


if __name__ == "__main__":
    _path().write_text(json.dumps(asyncio.run(record()), indent=2) + "\n", "utf-8")
