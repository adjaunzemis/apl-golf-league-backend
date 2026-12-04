"""Each module must import on its own, whatever is imported first.

app.database.golfers and app.tasks.handicaps depend on each other; the
repository imports the task lazily to avoid a cycle (see #302). Importing
each module first in a fresh interpreter catches a cycle coming back.
"""

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "app.database.golfers",
        "app.tasks.handicaps",
        "app.tasks.seasons",
        "app.services.tournaments",
        "app.services.flights",
        "app.api",
    ],
)
def test_module_imports_first(module: str):
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
