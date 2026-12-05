"""Each module must import on its own, whatever is imported first.

app.database.golfers used to import app.tasks.handicaps lazily to avoid an
import cycle; #302 removed the cycle. Importing each module first in a fresh
interpreter catches a cycle coming back.
"""

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "app.database.golfers",
        "app.services.golfers",
        "app.services.handicaps",
        "app.services.seasons",
        "app.services.tournaments",
        "app.services.flights",
        "app.services.rounds",
        "app.api",
    ],
)
def test_module_imports_first(module: str):
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
