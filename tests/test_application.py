"""Composition-root contract tests."""

from cayu.evals import ScriptedModelProvider
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore

from app import build_app


def test_factory_returns_fresh_apps_and_preserves_injected_stores() -> None:
    sessions = InMemorySessionStore()
    tasks = InMemoryTaskStore()
    first = build_app(
        provider=ScriptedModelProvider([]),
        session_store=sessions,
        task_store=tasks,
    )
    second = build_app(
        provider=ScriptedModelProvider([]),
        session_store=InMemorySessionStore(),
        task_store=InMemoryTaskStore(),
    )

    assert first is not second
    assert first.session_store is sessions
    assert first.task_store is tasks
    assert first.knowledge_store is None


def test_the_model_gets_tool_results_whole() -> None:
    app = build_app(
        provider=ScriptedModelProvider([]),
        session_store=InMemorySessionStore(),
        task_store=InMemoryTaskStore(),
    )
    manifest = app.describe()
    tools = {tool.name for tool in manifest.agents[0].tools}

    # None is set aside as a file, so the model needs no tool to read one back.
    assert manifest.runtime.tool_result_projection_policy is None
    assert "read_file" not in tools
