# Let Claude Code or Codex look too

**Use it when** the agent misses problems that need a lot of reading, and the owner accepts a higher price for each
review. A coding agent searches a whole checkout by itself, where the starter's model reads file by file.

**Ask first**

- Is it worth it? Find five merged pull requests with a bug that came out later, and see whether the reviewer finds
  them as it is ([wrong-judgements.md](wrong-judgements.md)). If it does, stop here.
- Where may it run? The code in a pull request is a stranger's. It belongs in a sandbox with no keys in it and no way
  out to the network except to the model.
- Whose account pays? A budget of its own?

Read `uv run cayu guide external-agents` first: it says what each launcher protects and what it needs.
`local_agent_launch` protects nothing. Use it only on your own code.

## Steps

1. Add the package: `cayu[claude-agent-sdk]` or `cayu[codex]`, with the extras in `pyproject.toml`, then `uv sync`. The
   machine also needs that vendor's command-line program. On Cayu Cloud, settle where it can run before the rest.
2. Get the code at the pull request's commit into an empty folder, with a token that can only read. Take the token out
   of the folder's Git settings before the coding agent starts, and delete the folder afterwards. `run_external_agent`
   doesn't do this for you.
3. Create `operations/coding_agent.py`. `adapter` is a `ClaudeAgentAdapter` or `CodexAgentAdapter`, made with the model and
   the launcher from the guide.

```python
"""A second reviewer: a coding agent in a sandbox. What it says is a claim like any other."""

from __future__ import annotations

from typing import Any

from cayu import CayuApp, Message, RunRequest
from cayu.deadlines import ExecutionDeadline
from cayu.external_agents import ExternalAgentAdapter, ExternalAgentError, run_external_agent

from operations.review import findings_spec
from prompts.agent import system_prompt

NAME = "coding-agent"
SECONDS = 900  # The owner's choice: how long one review may take.


async def _may_use(name: str, arguments: dict[str, Any], call_id: str) -> bool:
    # Claude Code's names for reading and searching. Codex reads in its own read-only sandbox and
    # asks only to do more, so for Codex this always says no.
    return name in {"Read", "Grep", "Glob"}


async def look_too(
    app: CayuApp, adapter: ExternalAgentAdapter, question: str
) -> tuple[list[dict[str, Any]], str | None]:
    """What the coding agent claims, or why there is nothing from it."""

    prompt = f"{system_prompt()}\n\nUse your own tools to read the code, in place of read_code.\n\n{question}"
    request = RunRequest(
        agent_name=NAME,
        messages=[Message.text("user", prompt)],
        execution_deadline=ExecutionDeadline.after(SECONDS),
    )
    try:
        result = await run_external_agent(
            app,
            request,
            adapter,
            prompt=prompt,
            output_schema=findings_spec().json_schema,
            authorize=_may_use,
        )
    except ExternalAgentError as error:
        return [], str(error)
    return result.output["findings"], None
```

   It gets `system_prompt()` because a coding agent has instructions of its own and never sees this agent's. Without
   it, `guidance.md` and the rules about strangers' text would be missing.
4. In `_review` (`operations/review.py`), after `_find`, call it with `find_prompt(...)`, given the same as in `_find`, and
   add its findings to `claims`. When it says why there is nothing, add that to the review's `errors`, which only the page
   shows, and a plain sentence of yours to `gaps`, which is posted. Import it inside the function: the new file imports
   from this one.
5. Leave `_judge` alone. Every claim goes through it, whoever made it: it checks that the line exists, that nobody
   said it before, and that a second session can't disprove it. The same bug found twice on one line in other words
   is judged twice, so expect some doubles.
6. The monthly budget counts the agent `reviewer` only. Add a second `BudgetLimit` for `NAME` in `policies/budgets.py`, or
   what the coding agent spends isn't limited. It is checked after each of its model calls, not before.
7. A review that starts over runs the coding agent again: `run_external_agent` always starts fresh. Save its answer with
   `task_steps` (`uv run cayu guide lost-worker`) if that costs too much.

## Test it without an account

An adapter is anything with `name`, `provider_name`, `model` and a `stream` of `ExternalAgentEvent`s, so a test can
use one that only answers. `tests/test_coding_agent.py`:

```python
import asyncio

from cayu.external_agents import ExternalAgentEvent

from operations.coding_agent import look_too
from prompts.agent import read_guidance
from sample.answers import BUG
from sample.github import sample_github
from tests.helpers import make_app, model


class Answers:
    name, provider_name, model = "pretend", "anthropic", "pretend-model"

    async def stream(self, context):
        self.asked = context.prompt
        yield ExternalAgentEvent(kind="result", id="1", payload={"output": {"findings": [BUG]}})


def test_a_coding_agent_is_told_the_guidance_and_its_findings_come_back():
    app, adapter = make_app(sample_github(), model(lambda question: [])), Answers()

    async def exercise():
        async with app:
            return await look_too(app, adapter, "What is wrong?")

    assert asyncio.run(exercise()) == ([BUG], None)
    assert read_guidance() in adapter.asked
```

Then test through `_review` that a claim on a line that doesn't exist is dropped.

## Check with the real one

Ask before the first run: it costs money. Use a repository of your own, compare the findings and the cost of ten
reviews with and without it, and keep it only if it found something that mattered.
