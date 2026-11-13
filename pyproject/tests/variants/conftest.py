"""Fixtures for the variant suite.

The sample document is defined once, next to the parse suite; re-exporting it
here keeps a single authority for the fixture.
"""

from __future__ import annotations

from tests.parse.conftest import DEMO_PSD, REPO_ROOT, demo_psd, open_demo_psd

__all__ = ["DEMO_PSD", "REPO_ROOT", "demo_psd", "open_demo_psd"]
