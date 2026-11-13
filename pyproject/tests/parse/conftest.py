"""Shared fixtures for the parse test suite."""

from __future__ import annotations

from pathlib import Path

import pytest
from psd_tools import PSDImage

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"


def open_demo_psd() -> PSDImage:
    """Open the sample document; callers own the returned image."""
    return PSDImage.open(DEMO_PSD)


@pytest.fixture(scope="session")
def demo_psd() -> PSDImage:
    """Read-only view of the sample document."""
    return open_demo_psd()
