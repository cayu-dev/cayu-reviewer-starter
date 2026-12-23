# Show the result as a check on the commit

**Use it when** people look at the checks at the bottom of a pull request and not at its comments.

**Ask first**

- Do they have a GitHub App? Only an App can create a check, and it needs *Checks: write*. With a token there is a
  simpler thing, a commit status, which has no `neutral`: see "With a token" below.
- Should it ever block a merge? Start with no. The check below is `neutral` when there are problems, which blocks
  nothing. Making it `failure`, and required in the branch's rules, means that a wrong review stops people. Do that
  only once they trust it, and leave them a way around it.

The check goes out with the review, after the same approval. A check that appeared earlier would tell everyone
what nobody has approved yet. So a review that found nothing has no check either, unless `POST_WHEN_CLEAN` in
`configuration/reviewer.py` is on. If they want a green check on every commit, turn it on, and let the repository
through without asking ([approval.md](approval.md)) or approve each one.

The check is green only when one review covered the whole pull request and found nothing. It is `neutral`, which GitHub
also lets pass, when there are problems, when something wasn't covered, and after a push: that review only read what is
new. A push that leaves nothing new to review gets no check.

## Steps

1. In `domain/review.py`, add this before `compose`, and `"check": check(review)` to what `compose` returns. So the person
   approves the check along with the text:

```python
def check(review: dict[str, Any]) -> dict[str, str]:
    """The review as a check. Green only when all of the pull request was covered and is fine."""

    clean = not (review["findings"] or review["gaps"] or review["since"])
    return {"title": headline(review), "conclusion": "success" if clean else "neutral"}
```

2. In `integrations/github.py`, ask for the permission in `connect()`:
   `permissions={"checks": "write", "contents": "read", "pull_requests": "write"}`. Add:

```python
CHECK = "review"


async def post_check_once(
    github: GitHubClient, repository: str, commit: str, check: dict[str, str], url: str
) -> None:
    """The review's result as a check on its commit, once however often this runs. It blocks nothing."""

    listed = await github.list(
        f"/repos/{repository}/commits/{commit}/check-runs", query={"check_name": CHECK}, item_key="check_runs"
    )
    if any(known.get("external_id") == f"reviewer:{commit}" for known in listed.items):
        return
    await github.post(
        f"/repos/{repository}/check-runs",
        json={
            "name": CHECK,
            "head_sha": commit,
            "external_id": f"reviewer:{commit}",
            "conclusion": check["conclusion"],
            "output": {"title": check["title"], "summary": f"The review: {url}"},
        },
    )
```

3. In `tools/post_review.py`, add the check to the `properties` of `input_schema`, and `"check"` to its `required`:

```python
                "check": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "minLength": 1},
                        "conclusion": {"type": "string", "enum": ["success", "neutral"]},
                    },
                    "required": ["title", "conclusion"],
                    "additionalProperties": False,
                },
```

   In `run`, take it out before the review is posted, with `review = {name: args[name] for name in args if name != "check"}`
   and `post_review_once(GitHubClient(client), **review)`. Import `post_check_once` and call it after that. A check that
   fails doesn't undo the review:

```python
        said = f"Posted {url}"
        try:
            await post_check_once(GitHubClient(client), args["repository"], args["commit"], args["check"], url)
        except GitHubError as error:
            said += f", but not its check: {error}"
        return ToolResult(content=said, structured={"url": url})
```

   Change the tool's `description` to name the check and raise its `behavior_version`. Reviews that wait at that
   moment are then asked again, so that nobody approved one thing and gets two.
4. In `policies/review.py`, add `"check"` to `SHOWN`, so that the person sees it.
5. In `propose` (`operations/approvals.py`), say it in the title: `Post a review and its check on ...`.
6. In `receive_events` (`operations/watchers.py`), add `"checks:write"` to the connection's scopes. On Cayu Cloud the
   connection must be bound again with it.
7. A test counts what is written, and now sees one more write: `test_untrusted.py` expects `len(github.writes())`
   to be 1. Make it 2, and add that every write is on the reviewed repository:
   `assert {call.repository for call in github.writes()} == {REPOSITORY}`.

## Test it without an account

`FakeGitHub` creates and lists checks. `tests/test_check.py`:

```python
import asyncio

from cayu.approvals import ToolApprovalDecision
from cayu.tasks import TaskCreate

from domain.review import check
from integrations.github import post_check_once
from operations.watchers import ASK
from sample.answers import PreparedModel
from sample.github import SAMPLE_NUMBER, SAMPLE_REPOSITORY, sample_github
from tests.helpers import decide, make_app, reviews, work


def test_the_check_comes_with_the_approved_review_once_and_blocks_nothing():
    github = sample_github()
    app = make_app(github, PreparedModel())
    checks = github.repository(SAMPLE_REPOSITORY).check_runs

    async def exercise():
        async with app:
            asked = {"repository": SAMPLE_REPOSITORY, "number": SAMPLE_NUMBER}
            await app.task_store.create_task(TaskCreate(type=ASK, input=asked))
            await work(app, github)
            [task] = await reviews(app)
            assert not checks
            await decide(app, task.id, ToolApprovalDecision.APPROVE)
            again = {"title": "Again", "conclusion": "success"}
            await post_check_once(github.client(), SAMPLE_REPOSITORY, task.input["commit"], again, "again")

    asyncio.run(exercise())
    [posted] = checks
    assert (posted.name, posted.conclusion) == ("review", "neutral")


def test_only_a_whole_review_that_found_nothing_is_green():
    whole = {"findings": [], "gaps": [], "since": None}
    assert check(whole)["conclusion"] == "success"
    for less in ({"findings": [{}]}, {"gaps": ["a.py (too long for the model)"]}, {"since": "abcdef1234"}):
        assert check(whole | less)["conclusion"] == "neutral"
    assert check(whole | {"gaps": ["a.py (too long for the model)"]})["title"].startswith("Incomplete")
```

## With a token: a commit status

A status is `success`, `failure`, `pending` or `error`, and nothing in between. So a review with problems, or one that
didn't cover everything, is either red or has no status. This makes it red. Ask them first: it looks like a failed build,
and blocks a merge when the branch's rules require it. The token needs *Commit statuses: write*.

Follow the steps above with these differences:

- In step 1, and in the `enum` of step 3, write `"failure"` in place of `"neutral"`, so that the person approves what is
  posted.
- In step 2 and step 6, the permission is `statuses`, in place of `checks`. The function is shorter. A status has no
  `external_id` to look for, and needs none: a repeat only says the same again.

```python
CHECK = "review"


async def post_check_once(
    github: GitHubClient, repository: str, commit: str, check: dict[str, str], url: str
) -> None:
    """The review's result as a status of its commit. A repeat only says the same again."""

    await github.post(
        f"/repos/{repository}/statuses/{commit}",
        json={
            "context": CHECK,
            "state": check["conclusion"],
            "description": check["title"],
            "target_url": url or None,
        },
    )
```

- `FakeGitHub` keeps no statuses that are posted, and a repeat is posted again. So the first test becomes this one, with
  `from cayu.connectors.github.testing import reply` and without the import of `post_check_once`. In the second test, write
  `"failure"` in place of `"neutral"`.

```python
def test_the_status_comes_with_the_approved_review():
    github = sample_github()
    app = make_app(github, PreparedModel())
    statuses = []

    def keep(call, groups):
        statuses.append((groups[0], call.json()))
        return reply(201, {})

    github.route("POST", r"statuses/(\w+)", keep)

    async def exercise():
        async with app:
            asked = {"repository": SAMPLE_REPOSITORY, "number": SAMPLE_NUMBER}
            await app.task_store.create_task(TaskCreate(type=ASK, input=asked))
            await work(app, github)
            [task] = await reviews(app)
            assert not statuses
            await decide(app, task.id, ToolApprovalDecision.APPROVE)
            return task.input["commit"]

    commit = asyncio.run(exercise())
    [(on, status)] = statuses
    assert (on, status["context"], status["state"]) == (commit, "review", "failure")
```

## Check with the real one

On a pull request of a test repository: approve one review, see the check on its commit, and see that the pull
request can still be merged.
