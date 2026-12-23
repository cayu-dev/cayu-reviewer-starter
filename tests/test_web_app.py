"""The web app and its routes: who signs in, what each role may do, and the app at /.

Deployed, the routes use the auth `[tool.cayu.serve].auth` names; here a stand-in returns
the person each test signs in as.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

from cayu import CayuApp
from cayu.server import serve_web_app
from cayu.server.auth import AuthContext
from cayu.server.proxy_identity import ControlPlaneRoles
from cayu.sessions import InMemorySessionStore
from cayu.tasks import (
    InMemoryTaskStore,
    TaskCreate,
    TaskQuery,
    TaskRecurrence,
    TaskSeries,
)
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from integrations.http import build_router

# The built web app, `[tool.cayu.serve] ui` in pyproject.toml.
WEB = Path(__file__).resolve().parents[1] / "web" / "static"
# What `cayu serve --dev` admits: a loopback client that names a loopback host.
LOOPBACK = {"base_url": "http://127.0.0.1", "client": ("127.0.0.1", 50000)}


def _app() -> CayuApp:
    return CayuApp(session_store=InMemorySessionStore(), task_store=InMemoryTaskStore())


def _signed_in(role: str | None):
    """A stand-in for the auth target: the caller is `ada`, with `role` (none, as the
    operator login alone has), or nobody when `role` is "nobody"."""

    async def auth(request: Request) -> AuthContext:
        if role == "nobody":
            raise HTTPException(status_code=401, detail="Authentication required.")
        return AuthContext(subject="ada", claims={} if role is None else {"role": role})

    return auth


class _OperatorsOnly:
    """A stand-in for OPERATOR_ONLY_AUTH: Cayu Cloud's sign-in, which keeps its members, the
    application's own users, off the Developer dashboard."""

    control_plane_roles = ControlPlaneRoles(read_and_decide=())

    def __init__(self, role: str) -> None:
        self.role = role

    async def __call__(self, request: Request) -> AuthContext:
        return AuthContext(subject="ada", claims={"role": self.role})


def _client(
    app: CayuApp, *, development: bool = False, auth=None, **options
) -> TestClient:
    server = FastAPI()
    server.include_router(build_router(app, development=development, auth=auth))
    # As `cayu serve` serves it: last, for every path no route answers.
    serve_web_app(server, WEB)
    return TestClient(server, **options)


def test_every_route_needs_a_signed_in_operator() -> None:
    with _client(_app(), auth=_signed_in("nobody")) as client:
        for path in ("whoami", "reviews", "task-runs", "task-series"):
            assert client.get(f"/app/{path}").status_code == 401, path


def test_each_role_may_do_what_cayu_cloud_lets_it() -> None:
    expected = {
        None: ("admin", True, True),
        "admin": ("admin", True, True),
        "developer": ("developer", True, True),
        "member": ("member", True, False),
    }
    for role, (shown, decides, changes) in expected.items():
        with _client(_app(), auth=_signed_in(role)) as client:
            whoami = client.get("/app/whoami").json()
            assert whoami["person"]["subject"] == "ada"
            assert (whoami["role"], whoami["may_decide"], whoami["may_change"]) == (
                shown,
                decides,
                changes,
            )
    with _client(_app(), auth=_signed_in("viewer")) as client:
        assert client.get("/app/whoami").status_code == 403


def test_members_are_refused_where_they_are_the_applications_own_users() -> None:
    with _client(_app(), auth=_OperatorsOnly("member")) as client:
        assert client.get("/app/task-runs").status_code == 403
    with _client(_app(), auth=_OperatorsOnly("developer")) as client:
        assert client.get("/app/whoami").json()["may_change"] is True


def test_under_development_the_person_running_it_signs_in_from_this_machine_only() -> (
    None
):
    with _client(_app(), development=True, **LOOPBACK) as client:
        whoami = client.get("/app/whoami").json()
        assert (
            whoami["person"]["subject"].startswith("dev:") and whoami["role"] == "admin"
        )
    with _client(_app(), development=True) as client:
        assert client.get("/app/whoami").status_code == 403


def test_the_task_runs_answer() -> None:
    app = _app()
    with _client(app, auth=_signed_in("member")) as client:
        client.portal.call(
            app.task_store.create_task, TaskCreate(type="digest", title="Weekly digest")
        )
        # Operators see every task, one row per run.
        (run,) = client.get("/app/task-runs").json()
        assert run["title"] == "Weekly digest"


def _hourly(start: datetime) -> TaskSeries:
    return TaskSeries(
        series_id="digest.hourly",
        recurrence=TaskRecurrence(every_seconds=3600, start_at=start),
        task=TaskCreate(type="digest", title="Hourly digest"),
    )


def _finish(client: TestClient, app: CayuApp, task_type: str) -> str:
    """Run one queued task of `task_type` to completion, as a worker would."""

    store = app.task_store
    claimed = client.portal.call(store.claim_task, "worker", TaskQuery(type=task_type))
    client.portal.call(
        partial(
            store.complete_task,
            claimed.id,
            {"ok": True},
            worker_id="worker",
            claim_generation=claimed.claim_generation,
        )
    )
    return claimed.id


def test_task_series_show_their_next_and_last_runs() -> None:
    app = _app()
    store = app.task_store
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(seconds=5)
    with _client(app, auth=_signed_in("member")) as client:
        assert client.get("/app/task-series").json() == []
        client.portal.call(store.save_task_series, _hourly(start))
        (row,) = client.get("/app/task-series").json()
        assert (row["id"], row["title"], row["every_seconds"], row["paused"]) == (
            "digest.hourly",
            "Hourly digest",
            3600,
            False,
        )
        assert row["next"]["status"] == "pending" and row["last"] is None
        # The first occurrence runs and ends, and the store queues the next one.
        ran = _finish(client, app, "digest")
        (row,) = client.get("/app/task-series").json()
        assert row["last"]["task_id"] == ran
        assert row["last"]["outcome"] == "completed"
        assert row["next"]["at"] == (start + timedelta(hours=1)).isoformat()
        assert row["next"]["outcome"] is None


def test_a_changed_timetable_and_task_keep_the_last_run() -> None:
    app = _app()
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(seconds=5)
    with _client(app, auth=_signed_in("member")) as client:
        client.portal.call(app.task_store.save_task_series, _hourly(start))
        ran = _finish(client, app, "digest")
        (before,) = client.get("/app/task-series").json()
        # Every half hour, as another task type: the occurrence queued for the old
        # timetable is withdrawn, and the run that ended stays the last one.
        changed = TaskSeries(
            series_id="digest.hourly",
            recurrence=TaskRecurrence(every_seconds=1800, start_at=start),
            task=TaskCreate(type="digest-v2", title="Hourly digest"),
        )
        client.portal.call(
            partial(app.task_store.save_task_series, changed, requeue=True)
        )
        (row,) = client.get("/app/task-series").json()
        assert row["last"]["task_id"] == ran
        assert row["last"]["outcome"] == "completed"
        assert row["next"]["task_id"] != before["next"]["task_id"]
        assert row["next"]["at"] == (start + timedelta(minutes=30)).isoformat()


def test_a_role_that_may_change_things_pauses_and_resumes_a_series() -> None:
    start = datetime.now(UTC).replace(microsecond=0)
    app = _app()
    with _client(app, auth=_signed_in("member")) as client:
        client.portal.call(app.task_store.save_task_series, _hourly(start))
        assert client.post("/app/task-series/digest.hourly/pause").status_code == 403
    app = _app()
    with _client(app, auth=_signed_in("developer")) as client:
        client.portal.call(app.task_store.save_task_series, _hourly(start))
        paused = client.post("/app/task-series/digest.hourly/pause")
        assert paused.status_code == 200 and paused.json()["paused"] is True
        assert client.get("/app/task-series").json()[0]["paused"] is True
        resumed = client.post("/app/task-series/digest.hourly/resume")
        assert resumed.json()["paused"] is False
        assert client.post("/app/task-series/missing/pause").status_code == 404


def test_the_web_app_is_served_at_the_root_with_only_its_built_files() -> None:
    with _client(_app(), auth=_signed_in("admin")) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-cache"
        (script,) = re.findall(r'src="/(assets/[^"]+\.js)"', page.text)
        assert client.get(f"/{script}").status_code == 200
        assert client.get("/assets/missing.js").status_code == 404
        # The app routes in the browser: its pages answer with the page itself.
        deep = client.get("/task-runs")
        assert deep.status_code == 200 and deep.text == page.text
        # The API's own paths are never the page.
        assert client.get("/app/no-such-route").status_code == 404
