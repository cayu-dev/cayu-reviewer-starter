"""What the model is offered, and which calls wait for a person."""

from cayu.runtime import ExecutionProfileBehaviorIdentity
from cayu.tools import (
    EveryCallRule,
    ParameterConstrainedToolPolicy,
    StaticToolExposurePolicy,
    ToolExposurePolicy,
    ToolPolicy,
    ToolPolicyDecision,
)


def build_tool_policy() -> ToolPolicy:
    """Every review waits for a person."""

    return ParameterConstrainedToolPolicy(
        {"post_review": (EveryCallRule(),)},
        decision=ToolPolicyDecision.REQUIRE_APPROVAL,
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="reviewer.tool_policy", behavior_version="1", implementation_version="1"
        ),
    )


def build_tool_exposure_policy(tools: tuple[str, ...]) -> ToolExposurePolicy:
    """Expose one explicit list; registration alone never grants model visibility."""

    return StaticToolExposurePolicy(profile_id="reviewer-v1", tools=tools)
