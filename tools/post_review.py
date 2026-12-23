"""The agent's one effect: one review on one pull request. The model is never offered it."""

from __future__ import annotations

from typing import Any

from cayu import Tool, ToolEffect, ToolResult, ToolSpec
from cayu.connections import ConnectionClient
from cayu.connectors.github import GitHubClient, GitHubError, GitHubRateLimited, GitHubUnavailable
from cayu.runtime import ExecutionProfileBehaviorIdentity

from configuration.reviewer import configured_repository
from integrations.github import NOT_CONNECTED, connect, post_review_once


def _is_final(error: Exception) -> bool:
    """Whether to stop asking: GitHub, or the connection, answered the post itself with a no. A rate
    limit, a failing server and a rejected token (401) say nothing about the review. It can be wrong,
    as when a permission is given later, so the page shows the reason and a person can start over."""

    return (
        isinstance(error, GitHubError)
        and error.method == "POST"
        and error.status != 401
        and not error.ambiguous
        and not isinstance(error, (GitHubRateLimited, GitHubUnavailable))
    )


class PostReview(Tool):
    spec = ToolSpec(
        name="post_review",
        description="Post one review, with its comments on their lines, on a pull request.",
        # The review carries a hidden marker for its commit, so a repeat finds it.
        effect=ToolEffect.IDEMPOTENT,
        input_schema={
            "type": "object",
            "properties": {
                "repository": {"type": "string", "minLength": 1},
                "number": {"type": "integer", "minimum": 1},
                "commit": {"type": "string", "minLength": 1},
                "body": {"type": "string", "minLength": 1},
                "comments": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "minLength": 1},
                            "side": {"type": "string", "enum": ["LEFT", "RIGHT"]},
                            "line": {"type": "integer", "minimum": 1},
                            "body": {"type": "string", "minLength": 1},
                        },
                        "required": ["path", "side", "line", "body"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["repository", "number", "commit", "body", "comments"],
            "additionalProperties": False,
        },
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="reviewer.post_review", behavior_version="2", implementation_version="1"
        ),
        # One line with a link; Cayu reserves at least this much for any tool.
        max_terminal_payload_bytes=65536,
    )

    def __init__(self, github: ConnectionClient | None = None) -> None:
        self._github = github

    async def connection_problem(self) -> str | None:
        """Why a review can't be posted now. It signs in to find out: on Cayu Cloud there is a
        client even when no GitHub is connected."""

        client = self._github or connect()
        if client is None:
            return NOT_CONNECTED
        try:
            await GitHubClient(client).login()
        except (GitHubError, ValueError) as error:  # ValueError: the token has no login to post as.
            return f"The agent can't sign in to GitHub: {error}"
        return None

    async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
        if configured_repository(args["repository"]) is None:
            return ToolResult(content=f"{args['repository']} isn't in REVIEWER_REPOSITORIES.", is_error=True)
        client = self._github or connect()
        if client is None:
            return ToolResult(content=NOT_CONNECTED, is_error=True)
        try:
            url = await post_review_once(GitHubClient(client), **args)
        except (GitHubError, ValueError) as error:
            refused = {"refused": True} if _is_final(error) else None
            return ToolResult(content=f"The review wasn't posted: {error}", structured=refused, is_error=True)
        return ToolResult(content=f"Posted {url}", structured={"url": url})
