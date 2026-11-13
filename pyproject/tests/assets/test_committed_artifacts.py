"""The committed 03-assets tree must match what the current code produces.

The determinism tests compare two fresh runs against each other, which cannot
notice a stale checked-in artifact: a slice.json that predates the last code
change would match a stale twin perfectly.  This module closes that gap by
rebuilding the stage and comparing it against the tree in the repository.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.assets.conftest import DEMO_OUT, run_assets_stage, snapshot_tree

COMMITTED = DEMO_OUT / "03-assets"


def test_the_committed_stage_still_matches_a_fresh_run(tmp_path: Path):
    """A stale artifact is a lie about what the tool currently does."""
    fresh = snapshot_tree(run_assets_stage(tmp_path / "fresh"))
    committed = snapshot_tree(COMMITTED)

    assert sorted(fresh) == sorted(committed), (
        "committed 03-assets has a different file list than a fresh run; "
        "re-run: uv run psd2ui assets --out artifacts/ugui-demo"
    )
    stale = sorted(name for name in committed if committed[name] != fresh[name])
    assert stale == [], (
        f"committed artifacts are stale, re-run the assets stage: {stale}"
    )


def test_the_committed_stage_report_lists_only_files_that_exist():
    report = json.loads((COMMITTED / "stage.json").read_text(encoding="utf-8"))

    assert report["stage"] == "03-assets"
    for artifact in report["artifacts"]:
        assert (DEMO_OUT / artifact["path"]).is_file(), artifact["path"]
