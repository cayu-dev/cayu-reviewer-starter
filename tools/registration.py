"""The tools the model is offered. `post_review` isn't one: only our own code proposes it."""

from cayu import Tool
from cayu.connections import ConnectionClient

from tools.read_code import ReadCode


def build_agent_tools(github: ConnectionClient | None = None) -> tuple[Tool, ...]:
    return (ReadCode(github),)
