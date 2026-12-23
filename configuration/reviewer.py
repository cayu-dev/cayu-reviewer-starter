"""How this agent is set up. What you decide once is a constant here; which repositories, and the
monthly budget, come from the environment (.env.example). See README.md."""

from __future__ import annotations

import os
import re
from decimal import Decimal, InvalidOperation

from sample.github import SAMPLE_REPOSITORY

#: When to look for changed pull requests: a cron expression and its time zone. A look costs one GitHub
#: request for each repository, and no model call.
SCHEDULE = "*/15 * * * *"
TIMEZONE = "UTC"

#: True: only what the repository's owners, members and collaborators open is reviewed by itself. The page
#: lists everyone else's, and each costs nothing until a person starts its review there. For a public
#: repository, where anyone can open a pull request and each push would cost you a review.
MEMBERS_ONLY = False

#: True: a review that found nothing is proposed and posted too. Otherwise only the page shows it, and nobody
#: is asked to approve "no problems".
POST_WHEN_CLEAN = False

_REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")


def _text(name: str) -> str | None:
    return os.environ.get(name, "").strip() or None


def _named() -> tuple[str, ...]:
    names = tuple(part.strip() for part in (_text("REVIEWER_REPOSITORIES") or "").split(",") if part.strip())
    for repository in names:
        if not _REPOSITORY.fullmatch(repository):
            raise ValueError(
                f"REVIEWER_REPOSITORIES is a list such as example/app, example/api; {repository!r} isn't owner/name."
            )
    return names


def is_sample() -> bool:
    """Whether the agent works on the made-up pull request in `sample/`."""

    return not _named()


def repositories() -> tuple[str, ...]:
    """The only repositories this agent reads or writes to."""

    return _named() or (SAMPLE_REPOSITORY,)


def configured_repository(name: str) -> str | None:
    """`name` as it is written in the settings, or None when the agent isn't given it."""

    return next((known for known in repositories() if known.lower() == name.lower()), None)


def monthly_budget() -> Decimal | None:
    """The most the agent may spend on model calls in a calendar month. Unset: no limit."""

    text = _text("REVIEWER_MONTHLY_BUDGET_USD")
    if text is None:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        amount = Decimal(0)
    if not amount.is_finite() or amount <= 0:
        raise ValueError("REVIEWER_MONTHLY_BUDGET_USD must be an amount in dollars, such as 100.")
    return amount
