"""The model's one tool: read a file of the repository under review, as the pull request leaves it."""

from __future__ import annotations

from typing import Any

from cayu import Tool, ToolEffect, ToolResult, ToolSpec
from cayu.connections import ConnectionClient
from cayu.connectors import github as connector
from cayu.runtime import ExecutionProfileBehaviorIdentity
from cayu.tools import ToolContext

from integrations.github import connect


class ReadCode(Tool):
    """Cayu's own GitHub file reader, held to one repository and commit. Those come from the
    session, which our code starts, and never from the model: text in a pull request can't send
    it to read another repository and quote it in the review."""

    untrusted_content_source = True
    spec = ToolSpec(
        name="read_code",
        description=(
            "Read a text file of the repository as this pull request leaves it. A directory's path lists what "
            "is in it, and / is the root. next_line says where to read on when lines were left out."
        ),
        effect=ToolEffect.NONE,
        parallel_safe=True,
        input_schema={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "minLength": 1,
                    "description": "From the root, such as src/app.py.",
                },
                "start_line": {"type": "integer", "minimum": 1},
                "lines": {"type": "integer", "minimum": 1, "description": "How many lines to read."},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="reviewer.read_code", behavior_version="1", implementation_version="1"
        ),
        max_terminal_payload_bytes=1048576,
    )

    def __init__(self, github: ConnectionClient | None = None) -> None:
        self._github = github

    async def run(self, ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        repository, commit = ctx.metadata.get("repository"), ctx.metadata.get("commit")
        if not repository or not commit:
            return ToolResult(content="This session isn't about a pull request.", is_error=True)
        client = self._github or connect()
        reader = next(
            tool
            for tool in connector.tools(client, repositories=[repository])
            if tool.spec.name == "github_read_file"
        )
        return await reader.run(ctx, {**args, "repository": repository, "ref": commit})
