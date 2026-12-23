"""One review of one commit: find problems, have each one disputed, ask a person to post the rest.

Its result is the task's result, which the web page and the next review read, so the agent needs no
database of its own."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from cayu import CayuApp, Message, RunRequest
from cayu.connections import ConnectionClient
from cayu.connectors.github import (
    GitHubClient,
    GitHubError,
    PullRequestFacts,
    PullState,
    read_pull,
)
from cayu.context import StructuredOutputSpec
from cayu.providers import ProviderNotConfigured
from cayu.sessions import RunOnceSessionNotFinished, RunOutcome, run_once
from cayu.tasks import Task

from agents.agent import AGENT
from configuration.providers import validate_run_configuration
from configuration.reviewer import POST_WHEN_CLEAN, configured_repository
from domain.change import ChangedFile, changed_since, locate, render, surroundings
from domain.review import FINDING, KINDS, was_reported
from integrations.github import posted_review, read_files, read_text
from operations.approvals import is_live, last_proposal, limit_message, propose
from operations.tasks import earlier_reviews, is_current
from prompts.agent import DISPROVE, FIND

_TEXT = {"type": "string", "minLength": 1}
TOO_LONG = "too long for the model"


def _object(**properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def findings_spec() -> StructuredOutputSpec:
    text = dict.fromkeys(FINDING, _TEXT)
    finding = _object(kind={"type": "string", "enum": list(KINDS)}, **text)
    return StructuredOutputSpec(
        name="findings", json_schema=_object(findings={"type": "array", "items": finding})
    )


def verdict_spec() -> StructuredOutputSpec:
    return StructuredOutputSpec(name="verdict", json_schema=_object(stands={"type": "boolean"}, reason=_TEXT))


def model_problem(app: CayuApp) -> str | None:
    """Which setting is missing before the agent can ask a model anything."""

    try:
        validate_run_configuration(app, AGENT.name)
    except ProviderNotConfigured as missing:
        return f"No model is set up: {missing}."
    return None


async def review_pull(app: CayuApp, client: ConnectionClient, task: Task) -> dict[str, Any]:
    try:
        return await _review_pull(app, GitHubClient(client).read_only_view(), task)
    except GitHubError as error:
        return read_again(task, f"GitHub couldn't be read: {error}")


def read_again(task: Task, why: str) -> dict[str, Any]:
    """No review now; the next look queues it again (operations/watchers.py)."""

    return {**_no_review(task), "skipped": why, "read_again": True}


def _no_review(task: Task) -> dict[str, Any]:
    empty = ("title", "author", "url", "skipped", "problem", "review", "not_asked")
    return {**task.input, **dict.fromkeys(empty), "read_again": False}


async def _review_pull(app: CayuApp, github: GitHubClient, task: Task) -> dict[str, Any]:
    repository, number, commit = (task.input[name] for name in ("repository", "number", "commit"))
    if not is_current(task.id):
        return _no_review(task) | {"skipped": "It was queued while other repositories were set."}
    if configured_repository(repository) is None:
        return _no_review(task) | {"skipped": f"{repository} isn't in REVIEWER_REPOSITORIES any more."}
    # The files come first: GitHub lists those of the newest commit, and the pull request, read
    # after them, says whether that is still the commit under review.
    files, _ = listed = await read_files(github, repository, number)
    pull = await read_pull(github, repository, number, comments=False, checks=False, mergeable_wait_seconds=0)
    result = _no_review(task) | {"title": pull.title, "author": pull.author, "url": pull.url}
    if pull.state is not PullState.OPEN:
        return result | {"skipped": "The pull request was closed."}
    if pull.draft:
        return result | {"skipped": "The pull request is a draft."}
    if pull.head_sha != commit:
        return result | {"skipped": "A newer commit was pushed, which gets its own review."}
    if (await last_proposal(app, task.id))[1] is None:
        # What was posted is read from GitHub: it outlasts the reviews saved here, in any shape.
        try:
            posted = await posted_review(github, repository, number, commit)
        except ValueError as error:  # The token has no login, so nothing could be posted either.
            return read_again(task, f"The agent can't sign in to GitHub: {error}")
        if posted is not None:
            return result | {"problem": "This commit has a posted review already. The next push gets a new one."}
    review, problem = await _review(app, github, task, pull, listed)
    result |= {"review": review, "problem": problem}
    if review and review["to_post"]:
        result["not_asked"] = await propose(app, task.id, result)
    return result


async def _review(
    app: CayuApp,
    github: GitHubClient,
    task: Task,
    pull: PullRequestFacts,
    listed: tuple[list[ChangedFile], list[str]],
) -> tuple[dict[str, Any] | None, str | None]:
    files, gaps = listed
    earlier = await _earlier(app, github, pull)
    # One that left out the findings of a review not among these covers less than it says.
    last = next((old for old in earlier.values() if earlier.keys() >= set(old["counts_on"])), None)
    seen: dict[str, str] = last["files"] if last else {}
    fresh = []
    for file in files:
        if seen.get(file.path) == file.version:
            # Said in the last review; it is no news in this one.
            gaps = [gap for gap in gaps if not (file.unread and gap.startswith(f"{file.path} ("))]
            continue
        if last and file.path in seen and file.hunks:
            before = await read_text(github, pull.repository, file.path, last["commit"])
            now = await read_text(github, pull.repository, file.path, pull.head_sha)
            # Beside the worker, which must keep saying that it is alive however long the file is.
            file = await asyncio.to_thread(changed_since, file, before, now)
        if file.hunks:
            fresh.append(file)
    review: dict[str, Any] = {
        **{"commit": pull.head_sha, "since": last and last["commit"], "nothing_new": not fresh},
        **{"findings": [], "dropped": [], "gaps": gaps, "errors": [], "counts_on": list(earlier)},
    }
    known = [finding for old in earlier.values() for finding in old["findings"]]
    unread: set[str] = set()  # Left out of `files` below, so the next review takes them up.
    if fresh:
        claims, failed = await _find(app, task, pull, fresh, files, last, known)
        if len(failed) == len(fresh):
            return None, next(iter(failed.values()))
        for path, why in failed.items():
            unread.add(path)
            # The gaps are posted. What went wrong inside is for the page.
            gaps.append(f"{path} ({why if why == TOO_LONG else 'it could not be reviewed this time'})")
            review["errors"].append(f"{path}: {why}")
        for claim in claims:
            await _judge(app, task, pull, fresh, files, known, claim, review, unread)
    review["gaps"] = list(dict.fromkeys(gaps))
    # Decided once: changing the constant later says nothing about this review.
    review["to_post"] = bool(fresh) and bool(review["findings"] or POST_WHEN_CLEAN)
    review["files"] = {file.path: file.version for file in files if file.path not in unread}
    return review, None


async def _earlier(app: CayuApp, github: GitHubClient, pull: PullRequestFacts) -> dict[str, dict[str, Any]]:
    """The reviews this one goes on from, newest first. One whose posting came to nothing isn't
    among them, so its changes are covered again."""

    found = {}
    for review_id, old in (await earlier_reviews(app, pull.repository, pull.number)).items():
        if old["commit"] == pull.head_sha:
            continue  # A part of it failed, and a person asked for all of it again.
        _, outcome = await last_proposal(app, review_id)
        if (
            not old["to_post"]
            or is_live(outcome)
            # GitHub may have kept a review and only its answer was lost.
            or (
                outcome
                and await posted_review(github, pull.repository, pull.number, old["commit"]) is not None
            )
        ):
            found[review_id] = old
    return found


async def _find(
    app: CayuApp, task: Task, pull: PullRequestFacts, files: Sequence[ChangedFile], every: Sequence[ChangedFile],
    last: dict[str, Any] | None, known: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, str]]:  # fmt: skip
    """What one session finds in `files`, and the files it couldn't review, each with the reason.
    A change too long for the model is halved, by file, until each part fits."""

    prompt = find_prompt(pull.title, pull.body or "", files, every=every, last=last, known=known)
    output, problem, too_long = await _ask(app, task, pull, "find", prompt, findings_spec())
    if output is not None:
        return output["findings"], {}
    if too_long and len(files) > 1:
        half = len(files) // 2
        first, first_failed = await _find(app, task, pull, files[:half], every, last, known)
        second, second_failed = await _find(app, task, pull, files[half:], every, last, known)
        return first + second, first_failed | second_failed
    return [], {file.path: TOO_LONG if too_long else problem or "" for file in files}


async def _judge(
    app: CayuApp, task: Task, pull: PullRequestFacts, files: Sequence[ChangedFile],
    whole: Sequence[ChangedFile], known: list[dict[str, Any]], claim: dict[str, Any], review: dict[str, Any], unread: set[str],
) -> None:  # fmt: skip
    """Put a claim among the review's findings, or among those dropped with the reason.
    `files` hold what this review covers, and `whole` everything the pull request changes."""

    line = locate(files, claim["path"], claim["line"], claim["code"])
    if line is None:
        review["dropped"].append(claim | {"reason": "It names a line that isn't in what this review covers."})
        return
    file = next(file for file in files if file.path == claim["path"])
    # Its twin may be in a part this push left alone.
    near, repeats = surroundings(next(one for one in whole if one.path == file.path), line)
    finding = claim | {"line": line.label, "side": line.side, "number": line.number, "code": line.text}
    finding["near"] = near
    if any(one | finding == one for one in review["findings"] + review["dropped"]):
        return  # The same claim twice in one answer.
    if was_reported(finding, known, repeats=repeats):
        review["dropped"].append(finding | {"reason": "It was reported in an earlier review."})
        return
    part = replace(file, hunks=tuple(hunk for hunk in file.hunks if line in hunk))
    prompt = disprove_prompt(finding, part, every=whole)
    output, problem, _ = await _ask(app, task, pull, "disprove", prompt, verdict_spec())
    if output is None:
        unread.add(file.path)
        review["gaps"].append(f"{file.path} (a possible problem couldn't be checked)")
        review["errors"].append(f"{file.path}: {problem}")
        review["dropped"].append(finding | {"reason": "It couldn't be checked."})
    elif output["stands"]:
        review["findings"].append(finding | {"reason": output["reason"]})
    else:
        review["dropped"].append(finding | {"reason": output["reason"]})


# ---------------------------------------------------------------- the model's two questions


def _quoted(text: str) -> str:
    """Someone else's words, each line marked, so that none passes for ours."""

    return "\n".join(f"> {line}" for line in text.splitlines()) or ">"


def find_prompt(
    title: str,
    body: str,
    files: Sequence[ChangedFile],
    *,
    every: Sequence[ChangedFile],
    last: dict[str, Any] | None = None,
    known: Sequence[dict[str, Any]] = (),
) -> str:
    parts = [FIND, "The pull request in its author's words:", _quoted(f"{title}\n\n{body}")]
    if last:
        parts.append(
            "An earlier commit was reviewed. A * after a label marks a line that changed since then, or "
            "stands where one was removed. In a file with such marks the rest is only there to help you "
            "read: report what the marked lines cause, on a marked line."
        )
    if known:
        listed = "\n".join(f"{finding['path']}: {finding['title']}" for finding in known)
        parts += ["These were reported already. Don't report them again, in any words:", _quoted(listed)]
    return "\n\n".join([*parts, *_other_files(files, every), "The change:", render(files)])


def _other_files(shown: Sequence[ChangedFile], every: Sequence[ChangedFile]) -> list[str]:
    """What else the pull request changes. Without it nobody could say that a change has no test."""

    paths = {file.path for file in shown}
    others = [f"{file.path} ({file.status})" for file in every if file.path not in paths]
    if not others:
        return ["The pull request changes no other file."]
    said = "The pull request changes these files too. They aren't shown here; read_code reads them:"
    return [said, _quoted("\n".join(others))]


def disprove_prompt(claim: dict[str, Any], part: ChangedFile, *, every: Sequence[ChangedFile]) -> str:
    said = f"{claim['title']}\n\n{claim['why']}\n\nHow to see it: {claim['how']}"
    where = f"The claim, about line {claim['line']} of {part.path!r}:"
    code = ["The code it is about:", render([part])]
    return "\n\n".join([DISPROVE, where, _quoted(said), *_other_files([part], every), *code])


def session_request(
    session_id: str | None, repository: str, commit: str, prompt: str, spec: StructuredOutputSpec
) -> RunRequest:
    return RunRequest(
        agent_name=AGENT.name,
        session_id=session_id,
        messages=[Message.text("user", f"{prompt}\n\nThe repository under review is {repository}.")],
        structured_output=spec,
        # What read_code may read (tools/read_code.py). The model can't change it.
        metadata={"repository": repository, "commit": commit},
    )


async def _ask(
    app: CayuApp, task: Task, pull: PullRequestFacts, name: str, prompt: str, spec: StructuredOutputSpec
) -> tuple[Any, str | None, bool]:
    """The model's answer, or why there is none and whether the prompt was too long for it."""

    # Named after what is asked and under which guidance, so a task that starts over finds the
    # answers it had, and none from before guidance.md changed.
    asked = f"{app.get_agent(AGENT.name).spec.system_prompt}\n{prompt}"
    base = f"{task.id}-{name}-{hashlib.sha256(asked.encode()).hexdigest()[:12]}"
    outcome: RunOutcome | None = None
    for restart in range(task.restart_count + 1):
        session_id = base if restart == 0 else f"{base}-{restart + 1}"
        try:
            outcome = await run_once(
                app, session_request(session_id, pull.repository, pull.head_sha, prompt, spec)
            )
        except RunOnceSessionNotFinished:
            continue  # The worker was lost in the middle of it; ask again under the next name.
        if outcome.ok:
            break
    if outcome is None:
        return None, "the review was interrupted", False
    if outcome.ok and outcome.structured_output is not None:
        return outcome.structured_output.output, None, False
    too_long = any(event.payload.get("context_overflow") is True for event in outcome.events)
    reason = (
        outcome.error or limit_message(outcome.events) or f"the model's session ended {outcome.status.value}"
    )
    return None, reason, too_long
