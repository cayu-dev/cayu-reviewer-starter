"""Keeps every test on made-up data, whatever this machine's environment says."""

import os

import pytest


@pytest.fixture(autouse=True)
def nothing_configured(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("REVIEWER_", "GITHUB_", "CAYU_CONNECTIONS_")) or name in (
            "CAYU_PROVIDER",
            "CAYU_MODEL",
        ):
            monkeypatch.delenv(name)
    # These are the owner's to change. A test that is about one sets it.
    monkeypatch.setattr("operations.watchers.MEMBERS_ONLY", False)
    monkeypatch.setattr("operations.review.POST_WHEN_CLEAN", False)
