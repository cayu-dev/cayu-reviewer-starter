"""GitHub, through Cayu's connector: what the agent reads of a pull request, and its one write."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from cayu.connections import ConnectionClient
from cayu.connectors.github import (
    RAW_MEDIA_TYPE,
    GitHubClient,
    GitHubNotFound,
    Marker,
    PullComment,
    connections_from_environment,
    trusted_markers,
    with_marker,
)

from configuration.reviewer import is_sample
from domain.change import ChangedFile, parse_file
from sample.github import sample_github

#: The most files GitHub lists of one pull request, 100 on a page.
FILES_LISTED = 3_000


NOT_CONNECTED = "GitHub isn't connected. Set GITHUB_TOKEN, or bind the github connection on Cayu Cloud."


def connect() -> ConnectionClient | None:
    """Cayu Cloud's connection, GITHUB_TOKEN or a GitHub App; without a repository of your own,
    the made-up one. None when nothing is connected."""

    if is_sample():
        return sample_github()
    return connections_from_environment(permissions={"contents": "read", "pull_requests": "write"})


async def read_files(
    github: GitHubClient, repository: str, number: int
) -> tuple[list[ChangedFile], list[str]]:
    """Every file the pull request changes, and what is missing from that."""

    page = await github.list(f"/repos/{repository}/pulls/{number}/files", max_pages=FILES_LISTED // 100)
    files = [parse_file(item) for item in page.items]
    gaps = [f"{file.path} ({file.unread})" for file in files if file.unread]
    if not page.complete or len(files) >= FILES_LISTED:
        gaps.append(f"files after the first {FILES_LISTED:,}, which GitHub doesn't list")
    return files, gaps


async def read_text(github: GitHubClient, repository: str, path: str, commit: str) -> str | None:
    """A file's text at a commit; None when it isn't there."""

    try:
        return await github.text(
            f"/repos/{repository}/contents/{quote(path)}", query={"ref": commit}, accept=RAW_MEDIA_TYPE
        )
    except GitHubNotFound:
        return None


def _marker(commit: str) -> Marker:
    return Marker(f"reviewer:{commit}")


async def posted_review(github: GitHubClient, repository: str, number: int, commit: str) -> str | None:
    """The address of the review the agent posted for a commit, found by its hidden marker."""

    login = await github.login()
    async for review in github.paginate(f"/repos/{repository}/pulls/{number}/reviews"):
        author = (review.get("user") or {}).get("login") or ""
        posted = PullComment(review["id"], author, review.get("body") or "", None, None)
        if any(found.marker.key == _marker(commit).key for found in trusted_markers([posted], login=login)):
            return review.get("html_url") or ""
    return None


async def post_review_once(
    github: GitHubClient, repository: str, number: int, commit: str, body: str, comments: list[dict[str, Any]]
) -> str:
    """Post the review of a commit, once however often this runs; its address. It is always a
    COMMENT: it never approves or requests changes."""

    posted = await posted_review(github, repository, number, commit)
    if posted is not None:
        return posted
    written = await github.post(
        f"/repos/{repository}/pulls/{number}/reviews",
        json={
            "commit_id": commit,
            "event": "COMMENT",
            "body": with_marker(body, _marker(commit)),
            "comments": comments,
        },
    )
    return written.get("html_url") or ""
