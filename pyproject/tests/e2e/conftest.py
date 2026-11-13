"""Shared fixtures for the end-to-end suite.

The end-to-end tests drive the real stages, so they are deliberately few: one
build is shared by the whole session through :func:`demo_build`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"


@pytest.fixture(scope="session")
def demo_build(tmp_path_factory) -> tuple[Path, dict[str, str]]:
    """One real multi-stage build of the sample document into a scratch directory.

    Session scoped because every stage is real work: parse, classify and assets
    all read the whole document.
    """
    from psd2ui.pipeline import run_build

    root = tmp_path_factory.mktemp("demo-build")
    stages = run_build(
        DEMO_PSD,
        root,
        fgui_project=root / "fguiproject",
    )
    return root, stages
