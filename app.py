"""Composition root for cayu-reviewer-starter.

This module constructs and wires the application. Implement prompts, tools,
policies, environments, workflows, operations, domain rules, and integrations
in their owning packages, then connect them through the explicit registration
seams imported here.
"""

from collections.abc import Iterable

from cayu import CayuApp
from cayu.connections import ConnectionClient
from cayu.providers import ModelProvider
from cayu.runtime import SupportsAsyncAclose, SupportsAsyncClose, close_on_failure
from cayu.sessions import SessionStore
from cayu.tasks import TaskStore

from agents.agent import AGENT
from agents.registration import register_agents
from configuration.providers import configured_provider
from configuration.providers import validate_run_configuration as validate_run_configuration
from configuration.runtime import build_runtime_options
from configuration.storage import build_stores
from operations.watchers import receive_events
from policies.budgets import build_budget_policy
from policies.review import build_review_policy


def build_app(
    *,
    provider: ModelProvider | None = None,
    session_store: SessionStore | None = None,
    task_store: TaskStore | None = None,
    owned_resources: Iterable[SupportsAsyncClose | SupportsAsyncAclose] = (),
    github: ConnectionClient | None = None,
) -> CayuApp:
    """Construct a fresh process-scoped application graph.

    ``github`` stands in for the connection the settings name (integrations/github.py).
    Injected stores and providers are public hermetic-test seams, and they stay
    with their caller. A caller that opened resources for this app, as
    build_service() does with its stores, hands them over in ``owned_resources``
    and the app closes them once aclose() settles. The handover happens only when
    build_app() returns: if it raises, it closes the stores it opened itself, and
    resources passed in ``owned_resources`` stay with the caller. Importing this
    module never constructs the application or connects to an external service.
    """

    stores = build_stores(
        session_store=session_store,
        task_store=task_store,
    )
    # If a step below raises, the stores opened above close before the error
    # propagates, since no app exists yet to close them.
    with close_on_failure(stores.configured):
        runtime = build_runtime_options()
        app = CayuApp(
            config=runtime.config,
            session_store=stores.session_store,
            task_store=stores.task_store,
            request_footprint=runtime.request_footprint,
            enable_logging=runtime.enable_logging,
            event_sinks=runtime.event_sinks,
            budget_policy=build_budget_policy(AGENT.name),
            human_review_policy=build_review_policy(),
            # The app closes the stores built here, the event sinks it was
            # given (which flush their telemetry), and whatever the caller
            # handed over, once aclose() settles; other injected stores stay
            # with their caller.
            owned_resources=(
                *owned_resources,
                *(() if stores.configured is None else (stores.configured,)),
                *runtime.event_sinks,
            ),
        )
        selected_provider = provider if provider is not None else configured_provider()
        app.register_provider(selected_provider, default=True)
        register_agents(
            app,
            provider_override=provider,
            github=github,
        )
        receive_events(app)
        return app
