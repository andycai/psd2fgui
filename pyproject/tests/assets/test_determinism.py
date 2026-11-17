"""Byte-level determinism of the slice (design contract 4, AC-8).

Two runs over the same input must produce the same bytes everywhere: the PNGs and
both records.  run.json is excluded because the design makes it telemetry.
"""

from __future__ import annotations

from pathlib import Path

from psd2ui.assets import export

from tests.assets.conftest import run_assets_stage, snapshot_tree


def test_two_runs_produce_byte_identical_asset_artifacts(tmp_path: Path):
    first = snapshot_tree(run_assets_stage(tmp_path / "first"))
    second = snapshot_tree(run_assets_stage(tmp_path / "second"))

    assert sorted(first) == sorted(second)
    differing = sorted(name for name in first if first[name] != second[name])
    assert differing == [], f"artifacts differ between runs: {differing}"


def test_rerunning_into_the_same_directory_overwrites_in_place(tmp_path: Path):
    out = tmp_path / "same"
    run_assets_stage(out)
    once = snapshot_tree(out)
    stale = out / export.IMAGE_DIRNAME / "r999999.png"
    stale.write_bytes(b"stale")

    run_assets_stage(out)

    assert not stale.exists()
    assert snapshot_tree(out) == once
