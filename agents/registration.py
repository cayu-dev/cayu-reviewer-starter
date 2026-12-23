"""Registers the agent with its tools and policies."""

import warnings

from cayu import AgentSpec, CayuApp
from cayu.connections import ConnectionClient, ModelSlot
from cayu.providers import ModelProvider

from agents.agent import AGENT
from configuration import resolve_configured_agent
from policies.tools import build_tool_exposure_policy, build_tool_policy
from prompts.agent import system_prompt
from tools.post_review import PostReview
from tools.registration import build_agent_tools


def _agent_as_built(agent: AgentSpec, provider: ModelProvider | None) -> AgentSpec:
    agent = resolve_configured_agent(agent).model_copy(update={"system_prompt": system_prompt()})
    if provider is None:
        return agent
    return agent.model_copy(update={"provider_name": provider.name})


def _primary_model_slot(app: CayuApp, model: str) -> str | None:
    """Declare the "primary" model slot, with the agent's own model as its default.

    In Cayu Cloud the Organization binds the slot to one of its approved models, and new
    sessions use it. A model id a slot can't hold (such as one with "@") runs without it.
    """

    if not ModelSlot.is_model_id(model):
        warnings.warn(
            f"The model {model!r} can't be a model slot's default, so the agent runs "
            "without the 'primary' slot and Cayu Cloud can't bind its model.",
            stacklevel=2,
        )
        return None
    app.require_model("primary", default=model, label="Primary model")
    return "primary"


def register_agents(
    app: CayuApp,
    *,
    provider_override: ModelProvider | None = None,
    github: ConnectionClient | None = None,
) -> None:
    tools = build_agent_tools(github)
    app.register_agent(
        _agent_as_built(AGENT, provider_override),
        model_slot=_primary_model_slot(app, resolve_configured_agent(AGENT).model),
        tools=list(tools),
        # Only operations/review.py raises this, never the model.
        proposal_tools=[PostReview(github)],
        # No compaction: a review must not go on from a summary of the change. One too long for
        # the model is split by file instead (operations/review.py).
        tool_exposure_policy=build_tool_exposure_policy(tuple(tool.spec.name for tool in tools)),
        tool_policy=build_tool_policy(),
    )
