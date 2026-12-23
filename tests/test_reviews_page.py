"""The Reviews page's routes."""

import asyncio
import time

import pytest
from cayu.approvals import ToolApprovalDecision, ToolCallProposalStatus
from cayu.connectors.github import Marker, with_marker
from cayu.server import AuthenticatedAccess, ServerConfig, create_server
from cayu.tasks import TaskCreate, TaskQuery, complete_managed_task
from fastapi import FastAPI
from fastapi.testclient import TestClient

from integrations.http import build_router
from operations.review import review_pull
from operations.tasks import REVIEW, queue_review
from operations.watchers import ASK, LOOK
from operations.workers import ensure_schedule
from sample.answers import BUG, PreparedModel
from sample.example import example
from sample.github import SAMPLE_NUMBER, SAMPLE_REPOSITORY, sample_github
from tests.helpers import decide, make_app, model, reviews, work
from tests.test_web_app import LOOPBACK, _signed_in

PULL = {"repository": SAMPLE_REPOSITORY, "number": SAMPLE_NUMBER}


def _client(app, role="admin"):
    web = FastAPI()
    web.include_router(build_router(app, development=False, auth=_signed_in(role)))
    return TestClient(web, **LOOPBACK)


@pytest.fixture
def github():
    return sample_github()


def test_without_a_model_the_recorded_example_is_shown_as_one(github):
    shown = _client(make_app(github, None)).get("/app/reviews").json()
    assert "CAYU_PROVIDER" in shown["no_model"] and shown["reviews"] == []
    assert "No model was asked" in shown["example"]["note"]
    assert len(shown["example"]["review"]["findings"]) == len(shown["example"]["review"]["dropped"]) == 1


def test_a_review_asked_for_is_shown_with_where_its_posting_stands(github):
    app = make_app(github, PreparedModel())
    web = _client(app)
    assert not web.get("/app/reviews").json()["working"]
    assert web.post("/app/reviews/ask", json=PULL).status_code == 200
    assert web.get("/app/reviews").json()["working"]
    asyncio.run(work(app, github))
    shown = web.get("/app/reviews").json()
    [review] = shown["reviews"]
    assert not shown["working"] and shown["example"] is None and shown["refused"] is None
    assert review["posting"]["status"] == "pending_approval" and review["url"] is None
    [task] = asyncio.run(reviews(app))
    asyncio.run(decide(app, task.id, ToolApprovalDecision.DENY, "We know."))
    [review] = web.get("/app/reviews").json()["reviews"]
    assert (review["posting"]["status"], review["posting"]["reason"]) == ("denied", "We know.")
    # Asking again says why there is no second review.
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    assert "was reviewed" in web.get("/app/reviews").json()["refused"]


def test_a_person_reads_and_approves_a_review_through_the_server(github):
    """As in the Inbox. The server gives the text of a review only to someone who is signed in."""

    app = make_app(github, PreparedModel())
    access = AuthenticatedAccess(dependency=_signed_in("admin"))
    with TestClient(create_server(app, config=ServerConfig(access=access)), **LOOPBACK) as web:
        _client(app).post("/app/reviews/ask", json=PULL)
        web.portal.call(work, app, github)
        [item] = web.get("/api/inbox").json()["items"]
        review = web.get(f"/api/sessions/{item['session_id']}/human-review", params={"purpose": "approvals"})
        assert BUG["title"] in review.text and not github.posted
        decision = {"decision": "approve", "review_reference": review.json()["reference"]}
        assert web.post(f"/api/inbox/{item['id']}/settle", json=decision).status_code == 200
        for _ in range(200):  # It is posted in the background.
            if github.posted:
                break
            time.sleep(0.05)
    assert [posted["number"] for posted in github.posted] == [SAMPLE_NUMBER]


@pytest.mark.parametrize("old", ("a part less", "another finding", "not a review"))
def test_a_review_saved_in_another_shape_counts_as_none(github, old):
    """People change what a review holds while they make the agent theirs."""

    app = make_app(github, PreparedModel())
    web = _client(app)

    async def save():
        [pull] = await github.client().get(f"/repos/{SAMPLE_REPOSITORY}/pulls")
        await queue_review(app, SAMPLE_REPOSITORY, SAMPLE_NUMBER, pull["head"]["sha"])
        task = await app.task_store.claim_task("w", TaskQuery(type=REVIEW))
        review = example()["review"]
        if old == "a part less":
            del review["errors"]
        elif old == "another finding":
            del review["findings"][0]["kind"]
        result = {**task.input, "review": "No problems." if old == "not a review" else review}
        await complete_managed_task(app.task_store, task, "w", result)

    asyncio.run(save())
    [review] = web.get("/app/reviews").json()["reviews"]
    assert "Ask for it again" in review["problem"] and review["review"] is None
    asyncio.run(ensure_schedule(app))
    asyncio.run(work(app, github))  # The worker goes on, and doesn't pay for it by itself.
    assert len(asyncio.run(reviews(app))) == 1
    assert web.get("/app/reviews").json()["gaps"] == []
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    first = web.get("/app/reviews").json()["reviews"][0]
    assert first["posting"]["status"] == "pending_approval" and first["review"]["findings"]


@pytest.mark.parametrize("stands", ("completed", "denied", "pending_approval", "kept by GitHub"))
def test_a_commit_gets_no_second_review_beside_one_in_an_older_shape(github, monkeypatch, stands):
    """It would find the first one's marker on GitHub, and pass for posted when nobody could read it there."""

    provider = PreparedModel()
    app = make_app(github, provider)
    web = _client(app)

    async def older(*given):
        result = await review_pull(*given)
        del result["review"]["errors"]
        return result

    with monkeypatch.context() as patch:
        patch.setattr("operations.workers.review_pull", older)
        web.post("/app/reviews/ask", json=PULL)
        asyncio.run(work(app, github))
    [first] = asyncio.run(reviews(app))
    if stands == "kept by GitHub":
        github.fail("POST", f"/repos/{SAMPLE_REPOSITORY}/pulls/{SAMPLE_NUMBER}/reviews", status=502)
    if stands != "pending_approval":
        decision = ToolApprovalDecision.DENY if stands == "denied" else ToolApprovalDecision.APPROVE
        asyncio.run(decide(app, first.id, decision))
    if stands == "kept by GitHub":  # It was posted, and only GitHub's answer was lost.
        body = with_marker("Said.", Marker(f"reviewer:{first.input['commit']}"))
        login = asyncio.run(github.client().login())
        github.add_review(SAMPLE_REPOSITORY, SAMPLE_NUMBER, login, state="COMMENTED", body=body)
    [shown] = web.get("/app/reviews").json()["reviews"]
    if stands == "kept by GitHub":
        assert "Ask for it again" in shown["problem"]
    else:
        assert "Ask for it" not in shown["problem"] and shown["posting"]["status"] == stands
    spent = len(provider.requests)
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    shown = web.get("/app/reviews").json()
    assert len(provider.requests) == spent and all(one["review"] is None for one in shown["reviews"])
    if stands == "kept by GitHub":
        assert "posted review already" in shown["reviews"][0]["problem"]
    else:
        assert "was reviewed" in shown["refused"] and len(shown["reviews"]) == 1


@pytest.mark.parametrize("before", (True, False))
def test_changing_what_is_posted_says_nothing_about_older_reviews(github, monkeypatch, before):
    app = make_app(github, model(lambda q: []))
    web = _client(app)
    monkeypatch.setattr("operations.review.POST_WHEN_CLEAN", before)
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    waits = "pending_approval" if before else "nothing_to_post"
    monkeypatch.setattr("operations.review.POST_WHEN_CLEAN", not before)
    assert web.get("/app/reviews").json()["reviews"][0]["posting"]["status"] == waits
    [task] = asyncio.run(reviews(app))
    asyncio.run(app.task_store.create_task(TaskCreate(type=LOOK, restartable=True)))
    asyncio.run(work(app, github))
    look = asyncio.run(app.task_store.latest_task(TaskQuery(type=LOOK)))
    assert look.result["waiting"] == ([task.id] if before else [])
    github.push(SAMPLE_REPOSITORY, SAMPLE_NUMBER, {"new.py": "1\n"})
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    assert asyncio.run(reviews(app))[1].result["review"]["since"] == task.input["commit"]
    if before:
        asyncio.run(decide(app, task.id, ToolApprovalDecision.APPROVE))
        shown = web.get("/app/reviews").json()["reviews"]
        assert [one["posting"]["status"] for one in shown if one["id"] == task.id] == ["completed"]


def test_what_was_seen_in_the_made_up_shop_does_not_count_for_a_real_one_of_that_name(github, monkeypatch):
    """Or connecting an account could bring a review of every open pull request there is."""

    app = make_app(github, PreparedModel())
    asyncio.run(ensure_schedule(app))
    asyncio.run(work(app, github))
    [made_up] = asyncio.run(reviews(app))
    asyncio.run(app.task_store.create_task(TaskCreate(type=LOOK, restartable=True)))  # Runs too late.
    monkeypatch.setenv("REVIEWER_REPOSITORIES", SAMPLE_REPOSITORY)
    asyncio.run(work(app, github))
    [look] = asyncio.run(app.task_store.latest_tasks(TaskQuery(type=LOOK, limit=1)))
    assert look.result["queued"] == look.result["waiting"] == [] and look.result["sample"] is False
    assert [task.id for task in asyncio.run(reviews(app))] == [made_up.id]


def test_a_claimed_review_looks_like_work_and_the_next_look_does_not(github):
    app = make_app(github, PreparedModel())
    web = _client(app)
    asyncio.run(ensure_schedule(app))
    assert not web.get("/app/reviews").json()["working"]
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(app.task_store.claim_task("w", TaskQuery(type=ASK)))
    assert web.get("/app/reviews").json()["working"]


def test_only_a_configured_repository_and_a_role_that_may_change_things(github):
    app = make_app(github, PreparedModel())
    refused = _client(app).post("/app/reviews/ask", json=PULL | {"repository": "example/other"})
    assert refused.status_code == 422 and "REVIEWER_REPOSITORIES" in refused.text
    assert _client(app, "member").post("/app/reviews/ask", json=PULL).status_code == 403
    assert _client(app, "nobody").get("/app/reviews").status_code == 401


def test_a_review_that_will_not_be_asked_again_says_so(github, monkeypatch):
    app = make_app(github, PreparedModel())
    web = _client(app)
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    [task] = asyncio.run(reviews(app))
    read = app.read_tool_call_proposal

    def says(**changed):
        async def changed_read(session_id):
            found = await read(session_id)
            return found and found.model_copy(update=changed)

        monkeypatch.setattr(app, "read_tool_call_proposal", changed_read)
        return web.get("/app/reviews").json()["reviews"][0]["posting"]["status"]

    status = ToolCallProposalStatus
    assert says(approval_refusal="The tool changed.") == "outdated"
    assert says(status=status.UNSETTLED) == "unsettled"
    assert says(status=status.UNSETTLED, abandoned=True) == "lost"
    assert says(status=status.UNSETTLED, approval_id=None) == "not_asked"
    assert says(status=status.FAILED) == "failed"

    async def look(waiting):
        looked = await app.task_store.create_task(TaskCreate(type=LOOK, input={}))
        await app.task_store.complete_task(looked.id, {"sample": True, "looked_at": {}, "waiting": waiting, "gaps": []})

    asyncio.run(look([task.id]))
    assert says(status=status.FAILED) == "failed"
    asyncio.run(look([]))
    assert says(status=status.FAILED) == "let_go"
    assert says(status=status.PENDING_APPROVAL) == "pending_approval"


@pytest.mark.parametrize(("status", "stands"), [(422, "refused"), (502, "failed")])
def test_a_review_that_was_not_posted_says_why(github, status, stands):
    app = make_app(github, PreparedModel())
    web = _client(app)
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    [task] = asyncio.run(reviews(app))
    path = f"/repos/{SAMPLE_REPOSITORY}/pulls/{SAMPLE_NUMBER}/reviews"
    github.fail("POST", path, status=status, body={"message": "Said by GitHub"})
    asyncio.run(decide(app, task.id, ToolApprovalDecision.APPROVE))
    for _ in range(2):
        [shown] = web.get("/app/reviews").json()["reviews"]
        assert shown["posting"]["status"] == stands and "Said by GitHub" in shown["posting"]["reason"]
        if stands == "failed":
            break  # The next look asks again.
        asyncio.run(app.task_store.create_task(TaskCreate(type=LOOK, restartable=True)))
        asyncio.run(work(app, github))


def test_a_review_github_could_not_be_read_for_is_shown_until_it_was_tried_again(github):
    app = make_app(github, PreparedModel())
    web = _client(app)
    files = f"/repos/{SAMPLE_REPOSITORY}/pulls/{SAMPLE_NUMBER}/files"
    github.fail("GET", files, status=404)
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    [shown] = web.get("/app/reviews").json()["reviews"]
    assert "couldn't be read" in shown["problem"] and "tries again" in shown["problem"]
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    [shown] = web.get("/app/reviews").json()["reviews"]
    assert shown["problem"] is None and shown["review"]


def test_the_made_up_reviews_are_not_shown_beside_real_repositories(github, monkeypatch):
    app = make_app(github, PreparedModel())
    web = _client(app)
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    assert len(web.get("/app/reviews").json()["reviews"]) == 1
    monkeypatch.setenv("REVIEWER_REPOSITORIES", "example/api")
    assert web.get("/app/reviews").json()["reviews"] == []
    # Not even when a real repository has the made-up one's name.
    monkeypatch.setenv("REVIEWER_REPOSITORIES", SAMPLE_REPOSITORY)
    assert web.get("/app/reviews").json()["reviews"] == []
    web.post("/app/reviews/ask", json=PULL)
    asyncio.run(work(app, github))
    [real] = web.get("/app/reviews").json()["reviews"]
    assert real["review"]["since"] is None and real["url"]


def test_what_outsiders_opened_is_listed_for_those_who_may_see_the_page(github, monkeypatch):
    app = make_app(github, PreparedModel())
    assert _client(app).get("/app/reviews/outsiders").json() == {"pulls": [], "gaps": []}
    github.open_pull(SAMPLE_REPOSITORY, 13, {}, {"a.py": "1\n"}, title="Hello", association="NONE")
    monkeypatch.setattr("operations.watchers.MEMBERS_ONLY", True)
    monkeypatch.setattr("integrations.http.reviews.connect", lambda: github)
    [pull] = _client(app).get("/app/reviews/outsiders").json()["pulls"]
    assert (pull["number"], pull["title"]) == (13, "Hello") and pull["url"]
    assert _client(app, "nobody").get("/app/reviews/outsiders").status_code == 401
