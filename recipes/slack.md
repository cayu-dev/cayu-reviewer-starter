# Tell Slack when a review waits

**Use it when** people don't open the agent's page by themselves. It sends one message for each review that
waits. Approving stays in the Inbox, where the exact text is shown.

**Ask first**

- Which channel, and who may see it? The message names a repository.
- Do they have a Slack app already, and who can add one? It needs the bot scopes `chat:write` and
  `channels:history` (`groups:history` for a private channel), and it must be invited to the channel. The history
  is read to find out whether a message was sent already.

## Steps

1. Create `integrations/slack.py`. Both constants are the owner's.

```python
"""One Slack message for each review that waits for a person."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from cayu.connections import ConnectionClient
from cayu.connectors.slack import (
    SlackClient,
    SlackError,
    SlackLookupIncomplete,
    connections_from_environment,
    post_once,
)

from domain.review import headline

CHANNEL = "C0123456789"  # The channel's ID, from its details in Slack.
PAGE = "http://127.0.0.1:8000/"  # Where people open this agent.


def connect() -> ConnectionClient | None:
    """Cayu Cloud's connection, or SLACK_BOT_TOKEN."""

    return connections_from_environment()


async def announce(proposal: str, result: dict[str, Any]) -> None:
    """Say once that a review waits. When Slack fails, the review waits all the same."""

    client = connect()
    if client is None:
        return
    text = (
        f"A review of {result['repository']} {result['number']} waits for you. "
        f"{headline(result['review'])}. Read and approve it: {PAGE}"
    )
    # A message is only looked for among a day's: a proposal is announced when it is made.
    since = datetime.now(UTC) - timedelta(days=1)
    try:
        await post_once(
            SlackClient(client), CHANNEL, text, key=f"reviewer:{proposal}", since=since, unfurl_links=False
        )
    except (SlackError, SlackLookupIncomplete) as error:
        print(f"reviewer: Slack wasn't told: {error}", flush=True)
```

2. In `propose` (`operations/approvals.py`), import `announce` and call it in two places. The first covers a
   worker that was lost between asking and telling; `post_once` finds a message that is there already.

```python
    if is_live(outcome):
        if is_waiting(outcome):
            await announce(outcome.session_id, result)
        return None
```

   and, in place of the last `return`:

```python
    if was_never_asked(outcome):
        return await why_not_asked(app, outcome)
    if is_waiting(outcome):  # Not when it was posted without asking (approval.md).
        await announce(session_id, result)
    return None
```

3. Add `# SLACK_BOT_TOKEN=` to `.env.example`, with a line that says what it is for. Add `"SLACK_"` to the prefixes in
   `tests/conftest.py`, so that no test reaches the real Slack.
4. On Cayu Cloud the token isn't used. Declare the connection in `receive_events` (`operations/watchers.py`):

```python
    app.require_connection(
        "slack",
        connectors=("slack",),
        scopes=("chat:write", "channels:history"),
        description="Says that a review waits.",
    )
```

   Then an admin adds it with `cayu cloud connections add slack --name NAME` and binds it with
   `cayu cloud connections bind slack NAME --application APPLICATION`.

`headline` says when a review is incomplete, so the message never sounds as if all is well when it isn't.

The message has no title or text of the pull request on purpose: a stranger wrote those, and Slack acts on some
of what they could write, such as `<!channel>`. If the owner wants the title, pass it through
`html.escape(title, quote=False)` first.

## Test it without an account

`FakeSlack` is a Slack in memory. `tests/test_slack.py`:

```python
import asyncio

import pytest
from cayu.connectors.slack.testing import FakeSlack
from cayu.tasks import TaskCreate

from integrations.slack import CHANNEL
from operations.review import review_pull
from operations.tasks import queue_review
from operations.watchers import ASK
from sample.answers import PreparedModel
from sample.github import SAMPLE_NUMBER, SAMPLE_REPOSITORY, sample_github
from tests.helpers import make_app, reviews, work

PULL = {"repository": SAMPLE_REPOSITORY, "number": SAMPLE_NUMBER}


@pytest.fixture
def slack(monkeypatch):
    fake = FakeSlack()
    fake.add_channel("code-review", CHANNEL)
    monkeypatch.setattr("integrations.slack.connect", lambda: fake)
    return fake


def test_a_review_that_waits_is_announced_once(slack):
    github = sample_github()
    app = make_app(github, PreparedModel())

    async def exercise():
        async with app:
            await app.task_store.create_task(TaskCreate(type=ASK, input=PULL))
            await work(app, github)
            [task] = await reviews(app)
            await review_pull(app, github, task)  # As after a lost worker.

    asyncio.run(exercise())
    [post] = slack.posts
    assert f"{SAMPLE_REPOSITORY} {SAMPLE_NUMBER} waits for you. 1 problem found" in post.text


def test_the_review_waits_even_when_slack_refuses(slack):
    slack.fail("chat.postMessage", error="not_in_channel")
    github = sample_github()
    app = make_app(github, PreparedModel())

    async def exercise():
        async with app:
            pull = github.repository(SAMPLE_REPOSITORY).issues[SAMPLE_NUMBER]
            review_id = await queue_review(app, SAMPLE_REPOSITORY, SAMPLE_NUMBER, pull.head_sha)
            await work(app, github)
            return (await app.task_store.load_task(review_id)).result

    result = asyncio.run(exercise())
    assert result["review"]["findings"] and result["not_asked"] is None and not slack.posts
```

## Check with the real one

Ask before the first message. Then queue one review with **Review now**, and look that the message arrives
once, its link opens the page, and the worker's log has no "Slack wasn't told".
