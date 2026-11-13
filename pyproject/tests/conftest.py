"""Shared pytest configuration for the whole suite.

One job: declare the markers the suite uses.  Declared in code rather than only in
``pyproject.toml`` because that file is the project's own, and pytest only reads it
when it is the resolved rootdir -- which it is not when the suite is run from the
repository root with no path argument (the way CI and a full local run do it).
Registering here is independent of where pytest starts.
"""

from __future__ import annotations


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers",
        "slow: drives a real pipeline or an editor; slow by nature",
    )
