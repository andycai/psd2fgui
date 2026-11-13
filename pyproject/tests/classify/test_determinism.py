"""The classification stage must be byte-for-byte reproducible (AC-12, plan T-09).

The display-name disambiguation is the risky part: a traversal that depended on
set iteration order would hand the same conflict a different suffix on another
run.  This replays the stage from a fresh copy of the parse stage and compares
every written byte, including the aggregate manifest.
"""

from __future__ import annotations

from pathlib import Path

from psd2ui import manifest
from psd2ui.classify import base, report
from psd2ui.commands.classify import run_classify
from tests.classify.conftest import seed_out_dir


def _run(destination: Path, *, scramble_names: bool = False) -> Path:
    seed_out_dir(destination)
    assert run_classify(destination, mode="auto", scramble_names=scramble_names) == 0
    return destination


def test_two_runs_write_identical_stage_bytes(tmp_path):
    first = _run(tmp_path / "first")
    second = _run(tmp_path / "second")

    for name in report.ARTIFACT_NAMES:
        assert (first / base.STAGE / name).read_bytes() == (
            second / base.STAGE / name
        ).read_bytes(), name
    assert (first / base.STAGE / manifest.STAGE_REPORT_NAME).read_bytes() == (
        second / base.STAGE / manifest.STAGE_REPORT_NAME
    ).read_bytes()


def test_two_runs_write_an_identical_manifest(tmp_path):
    first = _run(tmp_path / "first")
    second = _run(tmp_path / "second")

    assert (first / manifest.MANIFEST_NAME).read_bytes() == (
        second / manifest.MANIFEST_NAME
    ).read_bytes()


def test_scrambled_runs_are_also_identical(tmp_path):
    first = _run(tmp_path / "first", scramble_names=True)
    second = _run(tmp_path / "second", scramble_names=True)

    for name in (*report.ARTIFACT_NAMES, manifest.STAGE_REPORT_NAME):
        assert (first / base.STAGE / name).read_bytes() == (
            second / base.STAGE / name
        ).read_bytes(), name
