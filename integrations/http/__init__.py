"""THE AGENT'S OWN. The Agent's HTTP API, which `cayu serve` serves under /app
([tool.cayu.serve] routers in pyproject.toml), next to Cayu's API at /api and its Developer
dashboard at /cayu/. The web app at / (web/, [tool.cayu.serve] ui) calls only these routes.

- /app/reviews: what was reviewed, and reviewing a pull request now (reviews.py).
- /app/whoami, /app/task-runs and /app/task-series: who is signed in, and the background work
  and its schedule (integrations/http/generated/).
- A route of your own goes on `router` below, behind the same sign-in.

Its people are its operators, who sign in as they do to the Developer dashboard: under
`cayu serve --dev` the person running it, on a loopback address only; deployed, through the
auth target `[tool.cayu.serve].auth` names, so Cayu Cloud's operators come with their Cloud
roles (`cayu.server.operator_sign_in`).
"""

from __future__ import annotations

from typing import Any

from cayu import CayuApp
from cayu.server.app_errors import AppErrorRoute
from cayu.server.operator_sign_in import operator_person_dependency, operator_roles
from fastapi import APIRouter

from integrations.http.generated import task_runs, task_series, whoami
from integrations.http.generated.whoami import Person
from integrations.http.reviews import build_reviews_router


def build_router(app: CayuApp, *, development: bool, auth: Any = None) -> APIRouter:
    """The routes under /app. `auth` is the auth dependency `cayu serve` resolved (`--auth`
    over `[tool.cayu.serve].auth`), or None under `cayu serve --dev`."""

    # Cayu Cloud's roles, as far as `auth` lets them use the Developer dashboard: every
    # operator reads and decides what waits for a person, admins and developers change
    # things, and under OPERATOR_ONLY_AUTH a `member` is the application's own user, not an
    # operator. With a protected review policy, approvals are decided where the review is
    # shown, on the Developer dashboard, so nobody decides here.
    rule = operator_roles(
        auth, person=Person, decide=() if app.human_review_purpose is not None else None
    )
    person = operator_person_dependency(auth, development=development, rule=rule)
    # Raising cayu.server.app_errors.NotFound, Forbidden, Conflict or Invalid answers 404,
    # 403, 409 or 422 with its message; see `cayu guide app-ui`.
    router = APIRouter(prefix="/app", route_class=AppErrorRoute)
    router.include_router(build_reviews_router(app, person=person))
    router.include_router(whoami.router(person))
    # Operators see every task, as on the Developer dashboard, and the schedule, which a role that
    # may change things can pause.
    router.include_router(task_runs.router(app, person=person, read_tasks=task_runs.operator_tasks))
    router.include_router(task_series.router(app, person=person))
    return router
