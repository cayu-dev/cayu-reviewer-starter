"""The made-up pull request and its prepared answers. Replaced along with them; the other tests don't depend on it."""

import asyncio
import compileall
import shutil
from html import unescape
from pathlib import Path

from cayu.approvals import ToolApprovalDecision

from operations.approvals import last_proposal
from operations.workers import ensure_schedule
from sample import github as pretend
from sample.answers import BUG, ODDITY, PreparedModel
from sample.example import NOTE, example, record
from sample.github import SAMPLE_NUMBER, SAMPLE_REPOSITORY, sample_github
from tests.helpers import decide, make_app, reviews, shown, work


def test_the_sample_is_reviewed_and_waits_for_a_person():
    github = sample_github()
    app = make_app(github, PreparedModel())

    async def exercise():
        async with app:
            await ensure_schedule(app)
            await work(app, github)
            [task] = await reviews(app)
            _, waiting = await last_proposal(app, task.id)
            assert waiting.status == "pending_approval" and not github.posted
            inbox = unescape(" ".join(field.text for field in (await shown(app, task.id)).fields))
            assert task.input["commit"] in inbox  # Two commits of one pull request can wait at once.
            assert SAMPLE_REPOSITORY in inbox and BUG["title"] in inbox
            await decide(app, task.id, ToolApprovalDecision.APPROVE)
            return task.result["review"]

    review = asyncio.run(exercise())
    assert [found["title"] for found in review["findings"]] == [BUG["title"]]
    assert [found["title"] for found in review["dropped"]] == [ODDITY["title"]]
    [posted] = github.posted
    assert (posted["repository"], posted["number"], posted["event"]) == (SAMPLE_REPOSITORY, SAMPLE_NUMBER, "COMMENT")
    [comment] = posted["comments"]
    assert (comment["path"], comment["line"]) == (BUG["path"], int(BUG["line"][1:]))
    assert BUG["title"] in comment["body"] and BUG["how"] in comment["body"]


def test_the_sample_reads_the_same_where_python_files_were_compiled(tmp_path, monkeypatch):
    """Compiled files lie beside the sources wherever the project was compiled when it was installed."""

    def everything():
        return [pretend._files(path) for folder in ("shop", "cases") for path in sorted((root / folder).glob("**/before"))]

    root = Path(pretend.__file__).parent
    sources = everything()
    root = shutil.copytree(root, tmp_path / "sample", ignore=shutil.ignore_patterns("__pycache__"))
    assert compileall.compile_dir(root, quiet=1) and list(root.glob("shop/**/*.pyc")) and list(root.glob("cases/**/*.pyc"))
    assert sources and everything() == sources
    monkeypatch.setattr(pretend, "_SHOP", root / "shop")
    monkeypatch.setattr(pretend, "_CASES", root / "cases")
    pretend.open_case(sample_github(), "opening_hours", "Open later")


def test_the_recorded_example_is_what_the_agent_makes_of_the_prepared_answers():
    assert example() == asyncio.run(record()) and example()["note"] == NOTE
