"""The made-up pull request on a pretend GitHub that lives in memory (Cayu's `FakeGitHub`), so the
sample goes through the same code as a real one. Nothing here reaches GitHub."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from difflib import unified_diff
from pathlib import Path
from typing import Any

from cayu.connections import ConnectionResponse
from cayu.connectors.github.testing import Call, ChangedFile, FakeGitHub, PullRequest, reply

from domain.change import parse_patch

SAMPLE_REPOSITORY = "brackenfold/shop"
SAMPLE_NUMBER = 12
_SHOP = Path(__file__).parent / "shop"
_CASES = Path(__file__).parent / "cases"
Files = dict[str, str]


def _files(root: Path) -> Files:
    # A deployed copy has compiled Python files beside the sources.
    found = sorted(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    return {path.relative_to(root).as_posix(): path.read_text("utf-8") for path in found}


def sample_github() -> PretendGitHub:
    github = PretendGitHub()
    github.open_pull(
        SAMPLE_REPOSITORY,
        SAMPLE_NUMBER,
        _files(_SHOP / "before"),
        _files(_SHOP / "after"),
        title="Let support refund part of an order",
        body="Support often gives back the price of one item. The page now asks for an amount.",
        author="robin-example",
    )
    return github


def open_case(github: PretendGitHub, name: str, title: str) -> tuple[str, PullRequest]:
    """A pull request made from `sample/cases/<name>/before` and `after`, in a repository of its own."""

    repository = f"{SAMPLE_REPOSITORY.split('/')[0]}/{name}"
    before, after = (_files(_CASES / name / version) for version in ("before", "after"))
    return repository, github.open_pull(repository, 1, before, after, title=title)


class PretendGitHub(FakeGitHub):
    """`FakeGitHub` with what a reviewer needs besides: a pull request made from two sets of
    files, a push to it, reviews with comments on lines, and what its author is to the repository."""

    def __init__(self, **settings: Any) -> None:
        super().__init__(**settings)
        self.route("POST", r"pulls/(\d+)/reviews", self._review)
        #: Each review posted: the call's own body.
        self.posted: list[dict[str, Any]] = []
        self._before: dict[tuple[str, int], Files] = {}
        self._associations: dict[tuple[str, int], str] = {}

    def open_pull(
        self, repository: str, number: int, before: Files, after: Files, *, association: str = "MEMBER",
        **about: Any,
    ) -> PullRequest:  # fmt: skip
        if "main" not in self.repository(repository).branches:
            self.add_commit(repository, _sha(repository, before), branch="main")
            for path, text in before.items():
                self.set_file(repository, path, text.encode(), ref="main")
        pull = self.add_pull(repository, number, head_ref=f"change-{number}", head_sha="0" * 40, **about)
        self._before[repository, number] = before
        self._associations[repository, number] = association
        self.push(repository, number, after)
        return pull

    async def request(self, slot: str, method: str, path: str, **sent: Any) -> ConnectionResponse:
        answer = await super().request(slot, method, path, **sent)
        read = re.fullmatch(r"/repos/([^/]+/[^/]+)/pulls(/\d+)?", path)
        if method.upper() != "GET" or read is None or answer.status != 200:
            return answer
        body = json.loads(answer.body)
        for pull in [body] if read[2] else body:
            pull["author_association"] = self._associations.get((read[1], pull["number"]), "NONE")
        return replace(answer, body=json.dumps(body).encode())

    def push(self, repository: str, number: int, after: Files) -> str:
        """A new commit on the pull request that leaves `after`; its sha."""

        before = self._before[repository, number]
        # A commit with no parent holds these files and no others.
        commit = self.add_commit(repository, _sha(repository, after, number), parents=[])
        for path, text in after.items():
            self.set_file(repository, path, text.encode(), ref=commit.sha)
        pull = self.repository(repository).issues[number]
        assert isinstance(pull, PullRequest)
        pull.head_sha, pull.updated_at = commit.sha, self.clock()
        pull.files = [
            _changed(path, before.get(path), after.get(path))
            for path in sorted({*before, *after})
            if before.get(path) != after.get(path)
        ]
        return commit.sha

    def _review(self, call: Call, groups: tuple[str, ...]) -> ConnectionResponse:
        asked, repository = call.json(), "/".join(call.path.split("/")[2:4])
        pull = self.repository(repository).issues[int(groups[0])]
        assert isinstance(pull, PullRequest)
        shown = {
            (changed.filename, *place) for changed in pull.files for place in _places(changed.patch or "")
        }
        if any((c["path"], c["side"], c["line"]) not in shown for c in asked["comments"]):
            # GitHub's answer to one comment outside the diff: none of the review is kept.
            return reply(422, {"message": "Unprocessable Entity", "errors": ["Line could not be resolved"]})
        review = self.add_review(repository, pull.number, self.login, state="COMMENTED", body=asked["body"])
        self.posted.append({"repository": repository, "number": pull.number, **asked})
        url = f"https://github.com/{repository}/pull/{pull.number}#pullrequestreview-{review.id}"
        return reply(200, {"id": review.id, "html_url": url})


def _sha(*parts: object) -> str:
    return hashlib.sha1(repr(parts).encode()).hexdigest()


def _changed(path: str, before: str | None, after: str | None) -> ChangedFile:
    rows = list(unified_diff((before or "").splitlines(), (after or "").splitlines(), lineterm=""))[2:]
    status = "added" if before is None else "removed" if after is None else "modified"
    return ChangedFile(path, status, "\n".join(rows) or None, sha=_sha(after or before))


def _places(patch: str) -> set[tuple[str, int]]:
    """The sides and lines of a patch that GitHub takes a comment on."""

    return {(line.side, line.number) for hunk in parse_patch(patch) for line in hunk}
