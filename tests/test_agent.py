"""Reviewing pull requests from end to end, on a pretend GitHub and a scripted model."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from cayu.approvals import ToolApprovalDecision, ToolCallProposalStatus
from cayu.connectors.github import Marker, with_marker
from cayu.connectors.github.testing import reply
from cayu.evals import ScriptedModelProvider, scripted_structured_output
from cayu.providers import ModelContextOverflowError, ModelStreamEvent
from cayu.tasks import TaskCreate, TaskQuery

from configuration.reviewer import repositories
from domain.review import compose, headline
from integrations.github import post_review_once
from operations.approvals import is_answered, is_waiting, last_proposal, was_never_asked, was_refused
from operations.review import findings_spec, review_pull
from operations.tasks import queue_review
from operations.watchers import ASK, LOOK, _from_event, outsiders
from policies.budgets import build_budget_policy
from sample.answers import asked
from sample.github import PretendGitHub
from tests.helpers import (
    REPOSITORY,
    PricedGateway,
    decide,
    finding,
    make_app,
    model,
    questions,
    reviews,
    shown,
    spending,
    work,
)
from tools.post_review import PostReview

BASE = {"app.py": "one\ntwo\nthree\n", "other.py": "alpha\n"}
CHANGED = BASE | {"app.py": "one\nTWO\nthree\n"}


@pytest.fixture
def github(monkeypatch):
    monkeypatch.setenv("REVIEWER_REPOSITORIES", REPOSITORY)
    fake = PretendGitHub()
    fake.add_repository(REPOSITORY)
    return fake


async def _look(app, github):
    await app.task_store.create_task(TaskCreate(type=LOOK, restartable=True))
    await work(app, github)


async def _ask(app, github, number=1):
    await app.task_store.create_task(TaskCreate(type=ASK, input={"repository": REPOSITORY, "number": number}))
    await work(app, github)


async def _seen(app, review_id):
    return " ".join(field.text for field in (await shown(app, review_id)).fields)


def _run(app, exercise):
    async def main():
        async with app:
            return await exercise()

    return asyncio.run(main())


def test_without_a_model_nothing_is_queued_or_missed(github, monkeypatch):
    monkeypatch.delenv("CAYU_PROVIDER", raising=False)
    app = make_app(github, None)

    async def exercise():
        await _look(app, github)
        [task] = await app.task_store.latest_tasks()
        assert "CAYU_PROVIDER" in task.result["gaps"][0]
        assert task.result["looked_at"] == {} and await reviews(app) == []

    _run(app, exercise)
    assert github.requests == []


def test_an_idle_look_costs_one_request_and_old_pull_requests_are_left_alone(github):
    github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Old")
    provider = model(lambda question: [])
    app = make_app(github, provider)

    async def exercise():
        await _look(app, github)
        github.requests.clear()
        await _look(app, github)
        assert await reviews(app) == []

    _run(app, exercise)
    assert len(github.requests) == 1 and provider.requests == []


def test_a_new_pull_request_is_reviewed_once_and_a_push_only_for_what_changed(github):
    both = [finding("TWO"), finding("ALPHA", path="other.py")]
    provider = model(lambda question: both if "ALPHA" in question else both[:1])
    app = make_app(github, provider)

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        await _ask(app, github)
        assert len(await reviews(app)) == 1
        github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n"})
        await _ask(app, github)
        return [task.result["review"] for task in await reviews(app)]

    first, second = _run(app, exercise)
    assert [found["code"] for found in first["findings"]] == ["TWO"]
    assert [found["code"] for found in second["findings"]] == ["ALPHA"]
    question = questions(provider)[2]
    assert "other.py" in question and "R2 + TWO" not in question  # Only what the push changed.
    assert "app.py: Wrong" in question  # And what was said already.


def test_a_look_finds_what_changed_since_the_last_one_and_leaves_drafts(github):
    github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Old")
    app = make_app(github, model(lambda question: []))

    async def exercise():
        await _look(app, github)
        later = datetime.now(UTC) + timedelta(minutes=5)
        github.open_pull(REPOSITORY, 2, BASE, CHANGED, title="New").updated_at = later
        github.open_pull(REPOSITORY, 3, BASE, CHANGED, title="Draft", draft=True).updated_at = later
        github.fail("GET", f"/repos/{REPOSITORY}/pulls", status=404)
        await _look(app, github)
        unread = await app.task_store.latest_task(TaskQuery(type=LOOK))
        await _look(app, github)
        return unread.result, [task.input["number"] for task in await reviews(app)]

    unread, reviewed = _run(app, exercise)
    assert unread["gaps"] and unread["looked_at"] and reviewed == [2]


def test_a_review_that_starts_over_asks_nothing_twice(github):
    provider = model(lambda question: [finding("TWO")])
    app = make_app(github, provider)

    async def exercise():
        pull = github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        task = await app.task_store.load_task(await queue_review(app, REPOSITORY, 1, pull.head_sha))
        first = await review_pull(app, github, task)  # And the worker is lost before it is saved.
        assert await review_pull(app, github, task) == first
        assert (await last_proposal(app, task.id))[0].endswith("-post-2")  # So one was asked.

    _run(app, exercise)
    assert len(provider.requests) == 2


def test_a_push_that_changes_no_line_of_the_pull_request_calls_no_model(github):
    provider = model(lambda q: [])
    app = make_app(github, provider)

    async def exercise():
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        # The base branch was merged in: the head moves, the pull request's own change doesn't.
        before = github.repository(REPOSITORY).issues[1].head_sha
        github.repository(REPOSITORY).issues[1].head_sha = github.add_commit(REPOSITORY, "f" * 40).sha
        assert before != "f" * 40
        await _ask(app, github)
        last = (await reviews(app))[-1]
        _, asked = await last_proposal(app, last.id)
        return last.result["review"], asked

    review, asked = _run(app, exercise)
    assert review["nothing_new"] and asked is None and len(provider.requests) == 1


def test_an_answer_ends_it_and_a_failed_post_is_asked_again(github):
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        github.open_pull(REPOSITORY, 2, BASE, CHANGED, title="Other")
        await _ask(app, github, 1)
        await _ask(app, github, 2)
        first, second = await reviews(app)
        await decide(app, second.id, ToolApprovalDecision.DENY, "Not useful.")
        github.fail("POST", f"/repos/{REPOSITORY}/pulls/1/reviews", status=502)
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        assert not github.posted
        await _look(app, github)
        _, again = await last_proposal(app, first.id)
        assert again.status == "pending_approval" and again.session_id.endswith("-post-2")
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        await _look(app, github)
        next_id, done = await last_proposal(app, first.id)
        assert done.status == "completed" and next_id.endswith("-post-3")
        _, denied = await last_proposal(app, second.id)
        assert denied.status == "denied" and denied.session_id.endswith("-post")

    _run(app, exercise)
    assert [posted["number"] for posted in github.posted] == [1]


def test_nobody_is_asked_while_github_refuses_the_agent(github):
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(PostReview, "connection_problem", AsyncMock(return_value="Refused."))
            await _ask(app, github)
            [task] = await reviews(app)
            assert task.result["not_asked"] == "Refused."
            assert (await last_proposal(app, task.id))[1] is None
            await _look(app, github)
            look = await app.task_store.latest_task(TaskQuery(type=LOOK))
            assert "Refused." in look.result["gaps"][0]
        await _look(app, github)
        assert (await last_proposal(app, task.id))[1].status == "pending_approval"

    _run(app, exercise)


@pytest.mark.parametrize(("login", "problem"), [(200, False), (401, True), (403, True), (502, True)])
def test_the_tool_signs_in_to_know_whether_it_can_post(login, problem):
    class Token:  # A plain connection client: who it is comes from GET /user.
        async def request(self, *_, **__):
            return reply(login, {"login": "example-bot"})

    assert bool(asyncio.run(PostReview(Token()).connection_problem())) is problem


def test_a_review_github_interrupts_is_done_at_the_next_look(github):
    app = make_app(github, model(lambda q: []))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        github.fail("GET", f"/repos/{REPOSITORY}/pulls/1/files", status=404)
        await _ask(app, github)
        await _look(app, github)
        return [bool(task.result["review"]) for task in await reviews(app)]

    assert _run(app, exercise) == [False, True]


def test_an_approval_being_carried_out_is_left_alone():
    status = ToolCallProposalStatus

    def waits(status, abandoned=False, refusal=None, asked="approval"):
        given = {"abandoned": abandoned, "approval_refusal": refusal, "approval_id": asked}
        return is_waiting(SimpleNamespace(status=status, **given))

    assert {s for s in status if waits(s)} == {status.PENDING_APPROVAL, status.UNSETTLED}
    assert not waits(status.UNSETTLED, abandoned=True)
    assert not waits(status.UNSETTLED, asked=None)
    assert not waits(status.PENDING_APPROVAL, refusal="The tool changed.")
    assert {s for s in status if is_answered(SimpleNamespace(status=s))} == {status.COMPLETED, status.DENIED}


def _new_version(monkeypatch):
    identity = PostReview.spec.execution_profile_identity.model_copy(update={"behavior_version": "a later one"})
    spec = PostReview.spec.model_copy(update={"execution_profile_identity": identity})
    monkeypatch.setattr(PostReview, "spec", spec)


def test_a_question_a_new_version_cannot_carry_out_is_withdrawn_and_asked_again(github, monkeypatch):
    old = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        await _look(old, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(old, github)
        [task] = await reviews(old)
        _new_version(monkeypatch)
        app = make_app(github, model(lambda q: []), old)
        _, refused = await last_proposal(app, task.id)
        assert refused.status == "pending_approval" and refused.approval_refusal
        await _look(app, github)
        assert (await app.read_tool_call_proposal(refused.session_id)).status == "closed"
        _, again = await last_proposal(app, task.id)
        assert again.session_id.endswith("-post-2") and again.approval_refusal is None
        await decide(app, task.id, ToolApprovalDecision.APPROVE)

    _run(old, exercise)
    assert len(github.posted) == 1


def test_a_post_whose_worker_was_lost_for_good_is_asked_again(github, monkeypatch):
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        [task] = await reviews(app)
        read = app.read_tool_call_proposal
        lost = {"status": ToolCallProposalStatus.UNSETTLED, "abandoned": True}

        async def after_the_loss(session_id):
            found = await read(session_id)
            return found.model_copy(update=lost) if session_id == f"{task.id}-post" else found

        monkeypatch.setattr(app, "read_tool_call_proposal", after_the_loss)
        await _look(app, github)
        _, again = await last_proposal(app, task.id)
        assert again.status == "pending_approval" and again.session_id.endswith("-post-2")

    _run(app, exercise)


def test_after_a_push_a_dead_review_is_not_asked_again_but_its_changes_are_reviewed_again(github):
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        [first] = await reviews(app)
        github.fail("POST", f"/repos/{REPOSITORY}/pulls/1/reviews", status=502)
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n"})
        await _look(app, github)
        await _ask(app, github)
        assert (await last_proposal(app, first.id))[0].endswith("-post-2")  # Not asked again.
        return (await reviews(app))[1].result["review"]

    second = _run(app, exercise)
    assert second["since"] is None and [found["code"] for found in second["findings"]] == ["TWO"]


def test_a_review_github_kept_though_its_answer_was_lost_counts(github):
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        await _look(app, github)
        commit = github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change").head_sha
        await _ask(app, github)
        [first] = await reviews(app)
        github.fail("POST", f"/repos/{REPOSITORY}/pulls/1/reviews", status=502)
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        body = with_marker("Said.", Marker(f"reviewer:{commit}"))
        github.add_review(REPOSITORY, 1, await github.client().login(), state="COMMENTED", body=body)
        github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n"})
        await _ask(app, github)
        return commit, (await reviews(app))[1].result["review"]

    commit, second = _run(app, exercise)
    assert second["since"] == commit and second["findings"] == []


def test_a_dead_review_a_later_one_counted_on_is_asked_again(github):
    app = make_app(github, model(lambda q: [finding("TWO")] if "ALPHA" not in q else []))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n"})
        await _ask(app, github)  # Leaves out the first finding: it waits for a person.
        first, second = await reviews(app)
        assert second.result["review"]["counts_on"] == [first.id]
        github.fail("POST", f"/repos/{REPOSITORY}/pulls/1/reviews", status=502)
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        await _look(app, github)
        assert (await last_proposal(app, first.id))[1].status == "pending_approval"

    _run(app, exercise)


def _refuse(github, status=422, **said):
    github.fail("POST", f"/repos/{REPOSITORY}/pulls/1/reviews", status=status, **said)


@pytest.mark.parametrize(
    ("status", "headers", "final"),
    [(422, None, True), (403, None, True), (404, None, True), (401, None, False), (502, None, False),
     (403, {"retry-after": "3600"}, False), (429, {"retry-after": "3600"}, False)],
)  # fmt: skip
def test_a_post_github_refuses_for_good_is_not_asked_again_but_a_person_can_start_over(
    github, status, headers, final
):
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        [first] = await reviews(app)
        _refuse(github, status, headers=headers)
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        for _ in range(3):
            await _look(app, github)
        _, last = await last_proposal(app, first.id)
        assert was_refused(last) is final
        look = await app.task_store.latest_task(TaskQuery(type=LOOK))
        if not final:
            assert last.status == "pending_approval" and look.result["waiting"] == [first.id]
            return
        assert last.session_id.endswith("-post") and look.result["waiting"] == []
        assert len(await reviews(app)) == 1  # And no look pays for another review by itself.
        await _ask(app, github)
        _, second = await reviews(app)
        await decide(app, second.id, ToolApprovalDecision.APPROVE)

    _run(app, exercise)
    assert len(github.posted) == (1 if final else 0)


def test_a_full_review_github_interrupts_is_done_at_the_next_look(github):
    """The one before it was no review of that commit any more, so it must not stand in the way."""

    app = make_app(github, model(lambda q: [finding("TWO")] if "TWO" in q.split("The change:")[-1] else []))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n"})
        await _ask(app, github)
        first, _ = await reviews(app)
        _refuse(github)
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        github.fail("GET", f"/repos/{REPOSITORY}/pulls/1/files", status=404)
        await _look(app, github)
        assert (await reviews(app))[-1].result["read_again"]
        await _look(app, github)
        last = (await reviews(app))[-1]
        assert [found["code"] for found in last.result["review"]["findings"]] == ["TWO"]
        assert (await last_proposal(app, last.id))[1].status == "pending_approval"

    _run(app, exercise)


@pytest.mark.parametrize("newer", ["waits", "had nothing to post", "was posted"])
def test_what_a_refused_review_found_is_reviewed_again_when_a_newer_one_left_it_out(github, newer):
    """After a force-push, say, GitHub may refuse the older commit for good."""

    def find(question):
        change = question.split("The change:")[1]
        there = [finding("TWO")] if "TWO" in change else []
        if "ALPHA" in change and newer != "had nothing to post":
            there.append(finding("ALPHA", path="other.py"))
        return there

    app = make_app(github, model(find))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n"})
        await _ask(app, github)
        first, second = await reviews(app)
        assert second.result["review"]["counts_on"] == [first.id]
        assert "TWO" not in [found["code"] for found in second.result["review"]["findings"]]
        if newer == "was posted":
            await decide(app, second.id, ToolApprovalDecision.APPROVE)
        _refuse(github)
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        await _look(app, github)
        await _look(app, github)
        if newer == "was posted":  # A commit gets one review, so the next push's covers it.
            assert len(await reviews(app)) == 2
            github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n", "last.py": "1\n"})
            await _ask(app, github)
        made = await reviews(app)
        assert len(made) == 3 and made[2].result["review"]["since"] is None
        look = await app.task_store.latest_task(TaskQuery(type=LOOK))
        assert first.id not in look.result["waiting"] and second.id not in look.result["waiting"]
        if newer == "waits":
            assert (await last_proposal(app, second.id))[1].status == "closed"
        assert (await last_proposal(app, made[2].id))[1].status == "pending_approval"
        await decide(app, made[2].id, ToolApprovalDecision.APPROVE)

    _run(app, exercise)
    codes = [comment["path"] for posted in github.posted for comment in posted["comments"]]
    # Each is said once.
    assert sorted(codes) == (["app.py"] if newer == "had nothing to post" else ["app.py", "other.py"])


def test_the_review_of_the_commit_it_is_at_counts_also_after_a_push_was_taken_back(github):
    app = make_app(github, model(lambda q: [finding("TWO")] if "TWO" in q.split("The change:")[1] else []))
    second = CHANGED | {"other.py": "ALPHA\n"}

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        github.push(REPOSITORY, 1, second)
        await _ask(app, github)
        github.push(REPOSITORY, 1, second | {"last.py": "1\n"})
        await _ask(app, github)
        first, middle, _ = await reviews(app)
        # Someone takes the last push back, and only then GitHub refuses the first review.
        assert github.push(REPOSITORY, 1, second) == middle.input["commit"]
        _refuse(github)
        await decide(app, first.id, ToolApprovalDecision.APPROVE)
        await _look(app, github)
        again = (await reviews(app))[-1]
        assert again.input["commit"] == middle.input["commit"] and again.id != middle.id
        assert [found["code"] for found in again.result["review"]["findings"]] == ["TWO"]
        await _look(app, github)
        assert len(await reviews(app)) == 4

    _run(app, exercise)


@pytest.mark.parametrize(
    "steps",
    [
        # Two attempts at one commit: the first was refused, and a person started the second.
        "1 refused, again, 2 posted, push",
        "1 refused, again, 2 failed, push",
        # A newer commit's review left out what the first found, since that one waited.
        "push, 1 failed, push",
        "push, 2 posted, 1 refused, look, push",
        "push, 2 posted, 1 failed, look, 1 refused, look, push",
        # The third goes on from the second, and so from the first.
        "push, push, 1 refused, look",
        "push, 1 failed, look, push, 1 refused, look",
        "push, 1 failed, push, look, 1 refused if asked again, look",
        "push, 2 refused, 1 failed, push, look",
        # As an earlier version of the agent saved it, or asked.
        "push, outdated, look, push",
        # A person said no: that is an answer.
        "push, 1 declined, push",
    ],
)
def test_whatever_becomes_of_each_review_every_problem_is_said_once(github, monkeypatch, steps):
    """And no review is paid for again and again. Each push brings one problem, in a file of its own."""

    apps = [make_app(github, model(lambda q: [
        finding(f"WRONG{n}", path=f"{n}.py") for n in range(1, 9) if f"+ WRONG{n}" in q.split("The change:")[-1]
    ]))]  # fmt: skip
    files = dict(BASE)

    async def push():
        number = len(files)
        files[f"{number - 1}.py"] = f"WRONG{number - 1}\n"
        if number == 2:
            github.open_pull(REPOSITORY, 1, BASE, files, title="Change")
        else:
            github.push(REPOSITORY, 1, files)
        event = {"repository": REPOSITORY, "number": 1, "event": True}
        await apps[-1].task_store.create_task(TaskCreate(type=ASK, input=event))
        await work(apps[-1], github)

    async def answer(which, how, *if_asked):
        task = (await reviews(apps[-1]))[int(which) - 1]
        _, waiting = await last_proposal(apps[-1], task.id)
        if if_asked and waiting.status != "pending_approval":
            return
        assert waiting.status == "pending_approval"
        if how in ("refused", "failed"):
            _refuse(github, 422 if how == "refused" else 502)
        decision = ToolApprovalDecision.DENY if how == "declined" else ToolApprovalDecision.APPROVE
        await decide(apps[-1], task.id, decision)

    async def approve_all():
        for number, task in enumerate(await reviews(apps[-1]), 1):
            _, waiting = await last_proposal(apps[-1], task.id)
            if waiting and waiting.status == "pending_approval":
                await answer(number, "posted")

    async def exercise():
        await _look(apps[-1], github)
        await push()
        for step in steps.split(", "):
            if step == "push":
                await push()
            elif step == "look":
                await _look(apps[-1], github)
            elif step == "again":
                await _ask(apps[-1], github)
            elif step == "outdated":
                _new_version(monkeypatch)
                apps.append(make_app(github, apps[0].get_provider("scripted"), apps[-1]))
            else:
                await answer(*step.split())
        for _ in range(2):
            await _look(apps[-1], github)
            await approve_all()
            await push()
        await _look(apps[-1], github)
        await approve_all()
        made = await reviews(apps[-1])
        # Nothing holds on to what went wrong: the last review only read what its push brought.
        assert made[-1].result["review"]["since"] == made[-2].input["commit"]
        for _ in range(2):
            await _look(apps[-1], github)
        assert len(await reviews(apps[-1])) == len(made)
        look = await apps[-1].task_store.latest_task(TaskQuery(type=LOOK))
        assert look.result["waiting"] == []

    _run(apps[0], exercise)
    said = [comment["path"] for posted in github.posted for comment in posted["comments"]]
    declined = {"1.py"} if "declined" in steps else set()
    assert sorted(said) == sorted({f"{number}.py" for number in range(1, len(files) - 1)} - declined)


def test_a_look_without_github_forgets_nothing(github):
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        await _look(app, github)
        await _look(app, None)
        await _look(app, None)
        look = await app.task_store.latest_task(TaskQuery(type=LOOK))
        assert look.result["waiting"] == [(await reviews(app))[0].id] and look.result["looked_at"]

    _run(app, exercise)


@pytest.mark.parametrize("apart", [2, 20])  # Shown together, or the first not shown again.
def test_a_second_bug_that_reads_like_the_first_is_found_and_a_claim_made_twice_is_one(github, apart):
    between = "\n" * apart
    before = f"def a():\n    pass\n{between}def b():\n    pass\n"
    one = f"def a():\n    return None\n{between}def b():\n    pass\n"
    two = f"def a():\n    return None\n{between}def b():\n    return None\n"
    label = f"R{apart + 4}"
    first, second = finding("    return None", line="R2"), finding("    return None", line=label)
    app = make_app(github, model(lambda q: [second, second] if f"{label}*" in q else [first]))

    async def exercise():
        github.open_pull(REPOSITORY, 1, {"app.py": before}, {"app.py": one}, title="Change")
        await _ask(app, github)
        github.push(REPOSITORY, 1, {"app.py": two})
        await _ask(app, github)
        return [[f["line"] for f in task.result["review"]["findings"]] for task in await reviews(app)]

    assert _run(app, exercise) == [["R2"], [label]]


def test_a_repository_taken_out_of_the_settings_is_not_read(github, monkeypatch):
    provider = model(lambda q: [])
    app = make_app(github, provider)

    async def exercise():
        pull = github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await queue_review(app, REPOSITORY, 1, pull.head_sha)
        monkeypatch.setenv("REVIEWER_REPOSITORIES", "example/web")
        await work(app, github)
        assert "any more" in (await reviews(app))[0].result["skipped"]

    _run(app, exercise)
    assert github.requests == [] and provider.requests == []


def test_members_only_lets_a_person_start_the_review_of_what_outsiders_open(github, monkeypatch):
    provider = model(lambda q: [])
    app = make_app(github, provider)

    async def exercise():
        await _look(app, github)
        later = datetime.now(UTC) + timedelta(minutes=5)
        for number, association in ((1, "CONTRIBUTOR"), (2, "MEMBER")):
            pull = github.open_pull(
                REPOSITORY, number, BASE, CHANGED, title="Change", association=association
            )
            pull.updated_at = later
        assert await outsiders(app, github) == ([], [])  # Off: nobody waits, and GitHub isn't asked.
        monkeypatch.setattr("operations.watchers.MEMBERS_ONLY", True)
        await _look(app, github)
        event = {"repository": REPOSITORY, "number": 1, "event": True}
        await app.task_store.create_task(TaskCreate(type=ASK, input=event))
        await work(app, github)
        assert [task.input["number"] for task in await reviews(app)] == [2]
        spent = len(provider.requests)
        [waiting], gaps = await outsiders(app, github)
        assert waiting["number"] == 1 and not gaps and len(provider.requests) == spent
        await _ask(app, github)  # A person starts it.
        assert len(await reviews(app)) == 2 and await outsiders(app, github) == ([], [])
        github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n"})  # The next push waits again.
        assert [pull["number"] for pull in (await outsiders(app, github))[0]] == [1]
        github.fail("GET", f"/repos/{REPOSITORY}/pulls", status=404)
        pulls, gaps = await outsiders(app, github)
        assert not pulls and REPOSITORY in gaps[0]

    _run(app, exercise)


@pytest.mark.parametrize("with_a_test", [True, False])
def test_both_questions_say_what_else_the_pull_request_changes_also_after_a_push(github, with_a_test):
    """Or a team that asks for missing tests in guidance.md gets guesses: nobody could know of the test."""

    more = {"tests/test_app.py": "check()\n"} if with_a_test else {}
    provider = model(lambda q: [finding("TWO")] if "R2  + TWO" in q else [finding("THREE", line="R3")])
    app = make_app(github, provider)

    async def exercise():
        github.open_pull(REPOSITORY, 1, BASE, CHANGED | more, title="Change")
        await _ask(app, github)
        github.push(REPOSITORY, 1, more | BASE | {"app.py": "one\nTWO\nTHREE\n"})  # Not the test.
        await _ask(app, github)

    _run(app, exercise)
    asked_after_push = questions(provider)[-2:]
    assert "THREE" in asked_after_push[0] and asked_after_push[1].startswith("Someone says")
    for question in asked_after_push:
        assert ("> tests/test_app.py (added)" in question) is with_a_test
        assert ("changes no other file" in question) is not with_a_test
        assert f"under review is {REPOSITORY}." in question


def test_a_review_that_found_nothing_is_only_shown_unless_the_owner_wants_it_posted(github, monkeypatch):
    provider = model(lambda q: [])
    app = make_app(github, provider)

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        await _look(app, github)
        github.push(REPOSITORY, 1, CHANGED | {"other.py": "ALPHA\n"})
        await _ask(app, github)
        first, second = await reviews(app)
        # It counts as said: the next review only reads what is new.
        assert second.result["review"]["since"] == first.input["commit"]
        assert [(await last_proposal(app, task.id))[1] for task in (first, second)] == [None, None]
        assert (await app.task_store.latest_task(TaskQuery(type=LOOK))).result["waiting"] == []
        monkeypatch.setattr("operations.review.POST_WHEN_CLEAN", True)
        github.open_pull(REPOSITORY, 2, BASE, CHANGED, title="Other")
        await _ask(app, github, 2)
        assert (await last_proposal(app, (await reviews(app))[2].id))[1].status == "pending_approval"

    _run(app, exercise)


def test_what_went_wrong_inside_is_shown_but_never_posted(github):
    def respond(request):
        question = asked(request)
        if question.startswith("Someone says"):
            if "UNSURE" in question.split("The code it is about:")[1]:
                raise RuntimeError("inside-two")
            return scripted_structured_output({"stands": True, "reason": "Yes."})
        change = question.split("The change:")[1]
        if sum(word in change for word in ("TWO", "ALPHA", "UNSURE")) > 1:
            raise ModelContextOverflowError("Too long.", provider="scripted")
        if "ALPHA" in change:
            raise RuntimeError("inside-one")
        found = [finding("TWO"), finding("UNSURE", path="last.py")]
        return scripted_structured_output({"findings": [one for one in found if one["code"] in change]})

    app = make_app(github, ScriptedModelProvider(response_factory=respond))

    async def exercise():
        after = CHANGED | {"other.py": "ALPHA\n", "last.py": "UNSURE\n"}
        github.open_pull(REPOSITORY, 1, BASE, after, title="Change")
        await _ask(app, github)
        [review] = await reviews(app)
        assert "inside-" not in (await _seen(app, review.id))
        await decide(app, review.id, ToolApprovalDecision.APPROVE)
        return review.result["review"]

    review = _run(app, exercise)
    assert "inside-one" in " ".join(review["errors"]) and "inside-two" in " ".join(review["errors"])
    [posted] = github.posted
    assert "other.py" in posted["body"] and "last.py" in posted["body"]
    assert "inside-" not in json.dumps(posted)


def test_posting_again_finds_the_review_that_is_there(github):
    pull = github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")

    async def twice():
        client = github.client()
        # Someone else's comment with the same marker doesn't count.
        github.add_review(
            REPOSITORY,
            1,
            "mallory",
            state="COMMENTED",
            body=with_marker("Hi", Marker(f"reviewer:{pull.head_sha}")),
        )
        await post_review_once(client, REPOSITORY, 1, pull.head_sha, "Said.", [])
        await post_review_once(client, REPOSITORY, 1, pull.head_sha, "Said.", [])

    asyncio.run(twice())
    assert len(github.posted) == 1


def test_nothing_is_posted_before_a_person_approves_whatever_the_repository(github, monkeypatch):
    monkeypatch.setenv("REVIEWER_REPOSITORIES", f"{REPOSITORY}, example/web")
    github.add_repository("example/web")
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise():
        for repository in (REPOSITORY, "example/web"):
            github.open_pull(repository, 1, BASE, CHANGED, title="Change")
            asked = {"repository": repository, "number": 1}
            await app.task_store.create_task(TaskCreate(type=ASK, input=asked))
        await work(app, github)
        assert github.writes() == []
        first, second = await reviews(app)
        await decide(app, second.id, ToolApprovalDecision.APPROVE)
        return second.input["repository"]

    approved = _run(app, exercise)
    assert [posted["repository"] for posted in github.posted] == [approved]


def test_a_finding_that_was_not_checked_is_not_posted_and_is_said(github):
    def respond(request):
        if asked(request).startswith("Someone says"):
            return [ModelStreamEvent.error("It broke.")]
        claims = [finding("TWO") | {"title": f"Claim {number}"} for number in range(4)]
        return scripted_structured_output({"findings": [*claims, finding("nowhere", line="R99")]})

    app = make_app(github, ScriptedModelProvider(response_factory=respond))

    async def exercise():
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        return (await reviews(app))[0].result["review"]

    review = _run(app, exercise)
    assert review["findings"] == [] and len(review["dropped"]) == 5
    # Four claims in one file are one gap, not four files.
    assert review["gaps"] == ["app.py (a possible problem couldn't be checked)"]
    assert "app.py (" in compose(review)["body"] and headline(review).startswith("Incomplete")
    assert "app.py" not in review["files"]  # So the next review reads it again.


def test_a_review_with_a_part_that_failed_can_be_asked_for_again_and_a_whole_one_not(github):
    broken = [True]

    def respond(request):
        if broken:
            raise ModelContextOverflowError("Too long.", provider="scripted")
        return scripted_structured_output({"findings": []})

    def halves(request):
        change = asked(request).split("The change:")[1]
        both = "TWO" in change and "ALPHA" in change
        return respond(request) if both or "ALPHA" in change else scripted_structured_output({"findings": []})

    provider = ScriptedModelProvider(response_factory=halves)
    app = make_app(github, provider)

    async def exercise():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED | {"other.py": "ALPHA\n"}, title="Change")
        await _look(app, github)
        await _look(app, github)  # No look pays for it again by itself.
        [first] = await reviews(app)
        assert first.result["review"]["gaps"] == ["other.py (too long for the model)"]
        broken.clear()
        await _ask(app, github)
        spent = len(provider.requests)
        await _ask(app, github)
        _, second = await reviews(app)
        assert len(provider.requests) == spent
        # All of it was reviewed, and not only what changed since the same commit.
        assert second.result["review"]["since"] is None and second.result["review"]["gaps"] == []

    _run(app, exercise)


def test_a_commit_with_a_posted_review_gets_no_other_when_the_agent_lost_its_own_records(github):
    app = make_app(github, model(lambda q: [finding("TWO")]))

    async def exercise(app, approve):
        await _ask(app, github)
        [task] = await reviews(app)
        if approve:
            await decide(app, task.id, ToolApprovalDecision.APPROVE)
        return task.result

    github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
    _run(app, lambda: exercise(app, True))
    provider = model(lambda q: [finding("TWO") | {"title": "Something new"}])
    fresh = make_app(github, provider)
    result = _run(fresh, lambda: exercise(fresh, False))
    assert "posted review already" in result["problem"] and result["review"] is None
    assert provider.requests == [] and len(github.posted) == 1


def test_a_change_too_long_for_the_model_is_split_by_file(github):
    def respond(request):
        question = asked(request)
        if question.startswith("Someone says"):
            return scripted_structured_output({"stands": True, "reason": "Yes."})
        if "TWO" in question and "ALPHA" in question.split("The change:")[1]:
            raise ModelContextOverflowError("Too long.", provider="scripted")
        return scripted_structured_output({"findings": [finding("TWO")] if "TWO" in question else []})

    app = make_app(github, ScriptedModelProvider(response_factory=respond))

    async def exercise():
        github.open_pull(REPOSITORY, 1, BASE, CHANGED | {"other.py": "ALPHA\n"}, title="Change")
        await _ask(app, github)
        return (await reviews(app))[0].result["review"]

    review = _run(app, exercise)
    assert [found["code"] for found in review["findings"]] == ["TWO"] and review["gaps"] == []


def test_every_part_of_an_answer_and_of_a_post_names_its_type():
    def untyped(schema):
        if isinstance(schema, dict):
            parts = [schema] if "enum" in schema and "type" not in schema else []
            return parts + [one for part in schema.values() for one in untyped(part)]
        return []

    for schema in (findings_spec().json_schema, PostReview.spec.input_schema):
        assert "enum" in str(schema) and untyped(schema) == []


def test_an_event_only_names_a_configured_pull_request(github):
    def event(repository):
        body = {"repository": {"full_name": repository}, "pull_request": {"number": 7, "title": "ignored"}}
        return SimpleNamespace(body=json.dumps(body).encode())

    assert _from_event(event("Example/API")).input == {"repository": REPOSITORY, "number": 7, "event": True}
    with pytest.raises(ValueError):
        _from_event(event("example/secret"))


def test_the_budget_is_an_amount_or_an_error(monkeypatch):
    assert build_budget_policy("reviewer") is None
    monkeypatch.setenv("REVIEWER_MONTHLY_BUDGET_USD", "50")
    [limit] = build_budget_policy("reviewer").limits
    assert "50" in str(limit)
    for wrong in ("-1", "0", "NaN", "a lot"):
        monkeypatch.setenv("REVIEWER_MONTHLY_BUDGET_USD", wrong)
        with pytest.raises(ValueError):
            build_budget_policy("reviewer")


@pytest.mark.parametrize("name, model_id", [("openai", "gpt-6-astra"), ("anthropic", "claude-opus-5-5")])
def test_with_a_real_model_and_a_budget_a_person_is_still_asked(github, monkeypatch, name, model_id):
    monkeypatch.setenv("REVIEWER_MONTHLY_BUDGET_USD", "100")
    monkeypatch.setenv("CAYU_MODEL", model_id)
    app = make_app(github, spending(10, name=name))

    async def exercise():
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        [task] = await reviews(app)
        assert task.result["review"]["findings"] and not task.result["review"]["gaps"]
        assert (await last_proposal(app, task.id))[1].status == "pending_approval"
        await decide(app, task.id, ToolApprovalDecision.APPROVE)

    _run(app, exercise)
    assert len(github.posted) == 1


def test_a_budget_counts_a_model_only_the_gateway_has_a_price_for(github, monkeypatch):
    monkeypatch.setenv("REVIEWER_MONTHLY_BUDGET_USD", "1")
    monkeypatch.setenv("CAYU_MODEL", "example/only-on-the-gateway")

    def app(tokens):
        return make_app(github, PricedGateway("example/only-on-the-gateway", spending(tokens)))

    async def exercise(app):
        await _ask(app, github)
        [task] = await reviews(app)
        return task, (await last_proposal(app, task.id))[1]

    github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
    within = app(10)
    task, waiting = _run(within, lambda: exercise(within))
    assert task.result["review"]["findings"] and waiting.status == "pending_approval"
    beyond = app(9_000_000)
    task, _ = _run(beyond, lambda: exercise(beyond))
    assert "Budget reached: 9 >= 1 USD" in task.result["problem"]


def test_a_spent_budget_says_so_and_the_review_is_proposed_once_it_is_raised(github, monkeypatch):
    monkeypatch.setenv("REVIEWER_MONTHLY_BUDGET_USD", "1")
    monkeypatch.setenv("CAYU_MODEL", "gpt-6-astra")
    app = make_app(github, spending(10, judging=9_000_000))

    async def spent():
        await _look(app, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        await _ask(app, github)
        [first] = await reviews(app)
        assert "Budget reached" in first.result["not_asked"]
        for _ in range(3):
            await _look(app, github)
        look = await app.task_store.latest_task(TaskQuery(type=LOOK))
        assert look.result["waiting"] == [first.id] and "Budget reached" in look.result["gaps"][-1]
        # Three looks tried once more, not three times.
        assert (await last_proposal(app, first.id))[0].endswith("-post-3")
        github.open_pull(REPOSITORY, 2, BASE, CHANGED, title="Another")
        await _ask(app, github, 2)
        assert "Budget reached" in (await reviews(app))[1].result["problem"]
        return first.id

    first = _run(app, spent)
    monkeypatch.setenv("REVIEWER_MONTHLY_BUDGET_USD", "1000")
    raised = make_app(github, spending(10), app)

    async def after():
        await _look(raised, github)
        assert (await last_proposal(raised, first))[1].status == "pending_approval"

    _run(raised, after)


def test_a_budget_that_could_not_be_checked_is_checked_again_on_the_next_look(github, monkeypatch):
    monkeypatch.setenv("REVIEWER_MONTHLY_BUDGET_USD", "1")
    monkeypatch.setenv("CAYU_MODEL", "example/only-on-the-gateway")
    first = make_app(github, PricedGateway("example/only-on-the-gateway", spending(10)))

    async def review():
        await _look(first, github)
        github.open_pull(REPOSITORY, 1, BASE, CHANGED, title="Change")
        with monkeypatch.context() as patch:
            patch.setattr("operations.review.propose", AsyncMock(return_value="The worker is stopping."))
            await _ask(first, github)
        return (await reviews(first))[0].id

    review_id = _run(first, review)
    # A restarted worker knows no prices until the Gateway answers, so it can't tell what was spent.
    gateway = PricedGateway("example/only-on-the-gateway", spending(10))
    gateway.says_prices = False
    restarted = make_app(github, gateway, first)

    async def look_twice():
        await _look(restarted, github)
        look = await restarted.task_store.latest_task(TaskQuery(type=LOOK))
        assert was_never_asked((await last_proposal(restarted, review_id))[1])
        assert look.result["stopped"] is None and review_id in look.result["gaps"][-1]
        gateway.says_prices = True
        await _look(restarted, github)
        assert (await last_proposal(restarted, review_id))[1].status == "pending_approval"

    _run(restarted, look_twice)


def test_a_repository_is_an_owner_and_a_name_or_an_error(monkeypatch):
    monkeypatch.setenv("REVIEWER_REPOSITORIES", "https://github.com/example/api")
    with pytest.raises(ValueError):
        repositories()
