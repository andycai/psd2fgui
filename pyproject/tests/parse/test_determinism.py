"""Determinism of the parse stage (design D-2/D-3, plan T-11)."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from psd2ui.parse import pipeline
from tests.parse.conftest import DEMO_PSD, REPO_ROOT

SCRIPT = REPO_ROOT / "pyproject" / "scripts" / "check_determinism.py"


@pytest.fixture(scope="module")
def check_determinism():
    spec = importlib.util.spec_from_file_location("check_determinism", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    first = tmp_path_factory.mktemp("first")
    second = tmp_path_factory.mktemp("second")
    assert pipeline.run_parse(DEMO_PSD, first) == 0
    assert pipeline.run_parse(DEMO_PSD, second) == 0
    return first, second


def test_repeated_runs_produce_identical_artifacts(two_runs):
    first, second = two_runs

    for name in (*pipeline.ARTIFACTS, "stage.json"):
        assert (first / "01-parse" / name).read_bytes() == (
            second / "01-parse" / name
        ).read_bytes(), name
    assert (first / "manifest.json").read_bytes() == (second / "manifest.json").read_bytes()


def test_run_telemetry_is_allowed_to_differ(two_runs):
    first, second = two_runs

    first_run = json.loads((first / "run.json").read_text(encoding="utf-8"))
    second_run = json.loads((second / "run.json").read_text(encoding="utf-8"))

    assert first_run["run_id"] != second_run["run_id"]
    assert first_run["stage_durations"].keys() == second_run["stage_durations"].keys()


def test_comparison_reports_no_difference_between_two_runs(check_determinism, two_runs):
    first, second = two_runs

    assert check_determinism.compare(first, second, quick=True) == []
    assert check_determinism.compare(first, second, quick=False) == []


def test_comparison_ignores_run_telemetry(check_determinism, two_runs):
    first, second = two_runs

    assert first.name and second.name
    assert check_determinism.comparable_files(first, quick=False).keys() == (
        check_determinism.comparable_files(second, quick=False).keys()
    )
    assert all(
        not name.endswith("run.json")
        for name in check_determinism.comparable_files(first, quick=False)
    )


def test_comparison_detects_a_tampered_artifact(check_determinism, two_runs, tmp_path):
    first, second = two_runs
    copy = tmp_path / "copy"
    shutil.copytree(second, copy)

    (copy / "01-parse" / "layers.json").write_text("{}", encoding="utf-8")

    problems = check_determinism.compare(first, copy, quick=True)
    assert any("layers.json" in problem for problem in problems)
    # An artifact that only exists on one side is a difference too.
    (copy / "01-parse" / "extra.json").write_text("{}", encoding="utf-8")
    assert any(
        "extra.json" in problem for problem in check_determinism.compare(first, copy, quick=True)
    )


# --- a document outside the working directory -------------------------------
#
# `portable_path` recorded only the file name for a source outside the working
# directory, to keep absolute paths out of the manifest.  The assets stage then
# resolved that name against the working directory and could not find the file,
# so `psd2ui batch /some/design/dir` failed at 03-assets for every document --
# measured on a directory outside the checkout.  A path relative to the working
# directory still contains no absolute path and resolves back to the document.


def test_an_in_tree_document_is_recorded_repository_relative(tmp_path, monkeypatch):
    from psd2ui.parse.pipeline import portable_path

    monkeypatch.chdir(tmp_path)
    (tmp_path / "art" / "screens").mkdir(parents=True)
    document = tmp_path / "art" / "screens" / "ugui-demo.psd"
    document.write_bytes(b"")

    assert portable_path(document) == "art/screens/ugui-demo.psd"


def test_an_out_of_tree_document_resolves_back_from_the_working_directory(tmp_path, monkeypatch):
    from psd2ui.parse.pipeline import portable_path

    working = tmp_path / "repo"
    working.mkdir()
    elsewhere = tmp_path / "designs"
    elsewhere.mkdir()
    document = elsewhere / "WindowBag.psd"
    document.write_bytes(b"")
    monkeypatch.chdir(working)

    recorded = portable_path(document)

    assert not Path(recorded).is_absolute(), "the manifest must not carry an absolute path"
    assert (working / recorded).resolve() == document.resolve()
