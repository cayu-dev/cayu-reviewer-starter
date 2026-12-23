"""Stop early when pytest runs without Cayu installed.

When the project's own pytest is missing from .venv, a pytest from elsewhere on
PATH can run instead, and every test then fails with "No module named 'cayu'".
"""

import importlib.util
import sys
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parent / "tests"


def pytest_plugin_registered(plugin: object) -> None:
    # pytest calls this as soon as it registers this file, once for each plugin
    # registered so far, which includes its configuration. That is before it
    # imports tests/conftest.py, which can import cayu itself.
    if not isinstance(plugin, pytest.Config) or importlib.util.find_spec("cayu"):
        return
    namespace = getattr(plugin, "known_args_namespace", None)
    arguments = getattr(namespace, "file_or_dir", None) or ["."]
    for argument in arguments:
        path = (plugin.invocation_params.dir / argument.split("::")[0]).resolve()
        # Only runs that collect this project's tests. A nested project with its
        # own environment, such as a coding target, is left alone.
        if path.is_relative_to(_TESTS) or _TESTS.is_relative_to(path):
            raise pytest.UsageError(
                f"Cayu isn't installed for {sys.executable}, the Python running "
                "pytest, so this pytest probably comes from outside the project. "
                "Run `uv sync` to install the project's test tools (its `dev` "
                "dependency group), then `uv run --no-sync pytest`."
            )
