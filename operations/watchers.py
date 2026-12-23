"""Noticing pull requests to review: on a schedule, from GitHub's events, or because a person asked."""

from __future__ import annotations

import json
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from typing import Any

from cayu import CayuApp
from cayu.approvals import ToolCallProposalStatus
from cayu.connections import ConnectionClient
from cayu.connectors.github import GitHubClient, GitHubError
from cayu.server.cloud_webhooks import CloudWebhookDelivery
from cayu.sessions import SessionStatusConflict
from cayu.tasks import Task, TaskCreate, TaskQuery, TaskStatus, TaskTypeSpec

from configuration.reviewer import (
    MEMBERS_ONLY,
    configured_repository,
    is_sample,
    monthly_budget,
    repositories,
)
from domain.review import saved_review
from integrations.github import NOT_CONNECTED
from operations.approvals import (
    is_answered,
    is_waiting,
    last_proposal,
    propose,
    was_budget_spent,
    was_never_asked,
    was_refused,
    withdraw,
)
from operations.review import model_problem
from operations.tasks import REVIEW, earlier_reviews, has_review, is_current, queue_review, was_replaced

LOOK = "reviewer-look"
ASK = "reviewer-ask"
_EVENTS = tuple(
    f"pull_request.{action}" for action in ("opened", "synchronize", "reopened", "ready_for_review")
)
_TIME = "%Y-%m-%dT%H:%M:%SZ"


async def look(app: CayuApp, client: ConnectionClient | None) -> dict[str, Any]:
    """Queue a review for each pull request that changed since the last look. When none did, this
    costs one GitHub request for each repository and calls no model."""

    last = await last_look(app)
    before = last.result["looked_at"] if last and last.result else {}
    found: dict[str, Any] = {"looked_at": {}, "queued": [], "gaps": [], "waiting": [], "stopped": None}
    found["sample"] = is_sample()
    no_model = model_problem(app)
    if no_model:
        found["gaps"].append(no_model)
    for repository in repositories():
        since = "" if is_sample() else before.get(repository)
        if no_model:
            # It keeps its place here too: once there is a model, the next look finds them all.
            if since is not None:
                found["looked_at"][repository] = since
            continue
        try:
            if client is None:
                raise ValueError(NOT_CONNECTED)
            newest, changed = await _changed(GitHubClient(client).read_only_view(), repository, since)
        except (GitHubError, ValueError) as error:
            # It keeps its place, so the next look misses nothing.
            found["gaps"].append(f"{repository}: {error}")
            newest, changed = since, []
        if newest is not None:
            found["looked_at"][repository] = newest
        for pull in changed:
            queued = await queue_review(app, repository, pull["number"], pull["head"]["sha"])
            if queued:
                found["queued"].append(queued)
    github = None if client is None else GitHubClient(client).read_only_view()
    found["waiting"] = await _follow_up(app, github, last, found)
    return found


async def _changed(
    github: GitHubClient, repository: str, since: str | None
) -> tuple[str, list[dict[str, Any]]]:
    """The newest change GitHub knows of, and the open pull requests changed since `since`. The
    first look at a repository only notes where to start: it may have hundreds of old ones."""

    query = {"state": "open", "sort": "updated", "direction": "desc"}
    newest, changed = since, []
    async with aclosing(github.paginate(f"/repos/{repository}/pulls", query=query)) as pulls:
        async for pull in pulls:
            if since is None:
                start = datetime.strptime(pull["updated_at"], _TIME) + timedelta(seconds=1)
                return start.strftime(_TIME), []
            # Not "or the same": GitHub's times are whole seconds, and two may share one.
            if pull["updated_at"] < since:
                break
            newest = max(newest or "", pull["updated_at"])
            if not pull.get("draft") and _is_wanted(pull):
                changed.append(pull)
    return newest or "", changed


def _is_wanted(pull: dict[str, Any]) -> bool:
    return not MEMBERS_ONLY or pull.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR")


async def outsiders(app: CayuApp, client: ConnectionClient | None) -> tuple[list[dict[str, Any]], list[str]]:
    """With MEMBERS_ONLY, the open pull requests whose newest commit waits for a person to start its
    review, and what couldn't be read. It asks GitHub each time a person opens the page, and no model."""

    if not MEMBERS_ONLY:
        return [], []
    if client is None:
        return [], [NOT_CONNECTED]
    github, found, gaps = GitHubClient(client).read_only_view(), [], []
    query = {"state": "open", "sort": "updated", "direction": "desc"}
    for repository in repositories():
        try:
            page = await github.list(f"/repos/{repository}/pulls", query=query)
        except GitHubError as error:
            gaps.append(f"{repository}: {error}")
            continue
        if not page.complete:
            gaps.append(f"{repository}: only the {len(page.items)} pull requests that changed last were read")
        for pull in page.items:
            number = pull["number"]
            if pull.get("draft") or _is_wanted(pull):
                continue
            if not await has_review(app, repository, number, pull["head"]["sha"]):
                author = (pull.get("user") or {}).get("login") or "ghost"
                about = {"title": pull["title"], "author": author, "url": pull["html_url"]}
                found.append({"repository": repository, "number": number, **about})
    return found, gaps


async def last_look(app: CayuApp) -> Task | None:
    looks = await app.task_store.latest_tasks(TaskQuery(type=LOOK, status=TaskStatus.COMPLETED))
    # One of a paused schedule ends without looking, and what was seen in the made-up shop says
    # nothing about real repositories, even one of the same name.
    ours = (task for task in looks if (task.result or {}).get("sample") is is_sample())
    return next((task for task in ours if "looked_at" in (task.result or {})), None)


async def _follow_up(
    app: CayuApp, github: GitHubClient | None, last: Task | None, found: dict[str, Any]
) -> list[str]:
    """The reviews still waiting to be posted. One whose post failed, or whose question ended
    without an answer, is proposed again while it is still about its pull request's newest commit.
    After a push, the review of the new commit covers its changes again instead, unless that
    review was made while this one could still be answered, and so left its findings out. Once the budget
    stops a question, one more is tried when the budget or the day changes, not on every look. One GitHub
    refused is never asked again."""

    waiting = list((last.result or {}).get("waiting", ())) if last else []
    query = TaskQuery(type=REVIEW, status=TaskStatus.COMPLETED)
    offset, recent = 0, True
    while recent:
        page = await app.task_store.latest_tasks(query.model_copy(update={"offset": offset}))
        recent = len(page) == query.limit
        offset += query.limit
        for task in page:
            if last and task.completed_at and task.completed_at < last.created_at:
                recent = False
                break
            if not is_current(task.id):
                continue
            result = task.result or {}
            if result.get("read_again"):  # GitHub failed in the middle of it.
                await queue_review(app, *(task.input[name] for name in ("repository", "number", "commit")))
            review = saved_review(result)
            if review and review["to_post"] and task.id not in waiting:
                waiting.append(task.id)
    today = f"{datetime.now(UTC).date()} {monthly_budget()}"
    stopped = (last.result or {}).get("stopped") if last else None
    if stopped and stopped["on"] == today:
        found["stopped"] = stopped
    still = []
    for review_id in waiting:
        next_id, outcome = await last_proposal(app, review_id)
        if outcome and is_answered(outcome):
            continue
        if github is not None and not found["stopped"] and not (outcome and is_waiting(outcome)):
            task = await app.task_store.load_task(review_id)
            if (
                task is None
                or saved_review(task.result) is None
                or configured_repository(task.input["repository"]) is None
                or await was_replaced(app, task)
            ):
                await withdraw(app, outcome)
                continue
            repository, number, commit = (task.input[name] for name in ("repository", "number", "commit"))
            try:
                pull = await github.get(f"/repos/{repository}/pulls/{number}")
                # What an older review found is only missing when the newest one left it out. That is the head's,
                # if it has one: a push may have been taken back.
                made = await earlier_reviews(app, repository, number)
                heads = (item for item in made.items() if item[1]["commit"] == pull["head"]["sha"])
                newest = next(heads, next(iter(made.items()), None))
                left_out = newest is not None and review_id in newest[1]["counts_on"]
                refused = outcome is not None and was_refused(outcome)
                if pull["state"] != "open" or not (left_out or (pull["head"]["sha"] == commit and not refused)):
                    await withdraw(app, outcome)
                    continue
                if pull.get("draft"):
                    still.append(review_id)
                    continue
                if refused:
                    # Until the newest commit has a review, that one will cover it.
                    reviewed = newest is not None and newest[1]["commit"] == pull["head"]["sha"]
                    if newest and reviewed and not await _start_over(app, newest[0], found):
                        still.append(review_id)
                    continue
                problem = await propose(app, review_id, task.result or {})
            except GitHubError as error:
                problem = str(error)
            if problem:  # A later look tries again.
                _, outcome = await last_proposal(app, review_id)
                refused = outcome and outcome.session_id == next_id and was_never_asked(outcome)
                if outcome and refused and await was_budget_spent(app, outcome):
                    found["stopped"] = {"on": today, "why": problem}
                else:
                    found["gaps"].append(f"{review_id} waits to be posted: {problem}")
        still.append(review_id)
    if found["stopped"]:
        found["gaps"].append(f"Reviews wait to be proposed: {found['stopped']['why']}")
    return still


async def _start_over(app: CayuApp, review_id: str, found: dict[str, Any]) -> bool:
    """Review all of a commit again, in place of `review_id`, which left out what GitHub refused in an
    older review. If it still waits, it is taken back first. If it was posted or declined, its commit gets
    no other, and the next push's review covers what is missing. False: try again later."""

    _, outcome = await last_proposal(app, review_id)
    if outcome and is_answered(outcome):
        return True
    if outcome and outcome.status is ToolCallProposalStatus.PENDING_APPROVAL:
        why = "GitHub refused an older review that this one goes on from, so all of the commit is reviewed again."
        try:
            await app.close_session(outcome.session_id, reason=why, waiting_on=outcome.approval_id)
        except SessionStatusConflict:
            return False  # Someone answered just now.
    elif outcome and is_waiting(outcome):
        return False  # It is being posted.
    task = await app.task_store.load_task(review_id)
    assert task is not None
    repository, number, commit = (task.input[name] for name in ("repository", "number", "commit"))
    if queued := await queue_review(app, repository, number, commit, instead_of=review_id):
        found["queued"].append(queued)
    return True


def asked_for(request: dict[str, Any]) -> TaskCreate:
    """The task for `ask`: a repository and a number, and whether GitHub said so (`event`)."""

    title = f"Find what to review in {request['repository']} {request['number']}"
    return TaskCreate(type=ASK, title=title, input=request, restartable=True)


async def ask(app: CayuApp, client: ConnectionClient | None, task: Task) -> dict[str, Any]:
    """Queue the review of one pull request, because GitHub or a person named it."""

    repository = configured_repository(task.input["repository"])
    if repository is None:
        return {"queued": None, "reason": f"{task.input['repository']} isn't in REVIEWER_REPOSITORIES."}
    if client is None:
        return {"queued": None, "reason": NOT_CONNECTED}
    if problem := model_problem(app):
        return {"queued": None, "reason": problem}
    number = task.input["number"]
    try:
        pull = await GitHubClient(client).read_only_view().get(f"/repos/{repository}/pulls/{number}")
    except GitHubError as error:
        return {"queued": None, "reason": str(error)}
    if pull["state"] != "open" or pull.get("draft"):
        return {"queued": None, "reason": "The pull request is closed or a draft."}
    again = not task.input.get("event", False)
    if not again and not _is_wanted(pull):
        return {"queued": None, "reason": "Its author isn't one of the repository's people, so a person starts its review."}
    queued = await queue_review(app, repository, number, pull["head"]["sha"], again=again)
    return {"queued": queued, "reason": None if queued else "This commit was reviewed, or is being reviewed."}


def _from_event(delivery: CloudWebhookDelivery) -> TaskCreate:
    """Only the repository and number are taken from an event. Raising here drops it."""

    event = json.loads(delivery.body)
    repository = configured_repository(event["repository"]["full_name"])
    if is_sample() or repository is None:
        raise ValueError("The repository isn't in REVIEWER_REPOSITORIES.")
    asked = {"repository": repository, "number": int(event["pull_request"]["number"]), "event": True}
    return asked_for(asked)


def receive_events(app: CayuApp) -> None:
    """Declare the GitHub connection, take its events on Cayu Cloud, and let a person queue a
    review with `cayu task create reviewer-ask`."""

    app.require_connection(
        "github",
        connectors=("github-app",),
        scopes=("contents:read", "metadata:read", "pull_requests:write"),
        description="Reads pull requests and posts the reviews you approve.",
    )
    app.on_connection_event("github", events=_EVENTS, task=_from_event)
    app.register_task_type(
        TaskTypeSpec(
            name=ASK,
            description="Review one pull request now.",
            input_schema={
                "type": "object",
                "properties": {"repository": {"type": "string"}, "number": {"type": "integer", "minimum": 1}},
                "required": ["repository", "number"],
                "additionalProperties": False,
            },
        )
    )
