"""Many documents, one run: discovery, isolation and the summary (batch).

The unified `build` command answers "is this interface correct" for one document.
A batch answers a different question -- "which of these two hundred are fine" --
and the difference is what these tests pin: one failure is recorded without
discarding the others, and no document's products can land in another's folder.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from psd2ui import pipeline
from psd2ui.cli import build_parser
from psd2ui.commands import batch


def test_cli_registers_the_batch_subcommand() -> None:
    parser = build_parser()
    subparsers = parser._subparsers
    assert subparsers is not None
    action = next(item for item in subparsers._group_actions if hasattr(item, "choices"))
    assert "batch" in (action.choices or ())


def test_out_is_required() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit) as excinfo:
        parser.parse_args(["batch", "art/screens/ugui-demo.psd"])
    assert excinfo.value.code != 0


# --- discovery --------------------------------------------------------------


def test_a_directory_contributes_its_psd_files_in_a_stable_order(tmp_path):
    for name in ("b.psd", "a.psd", "c.psd"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "notes.txt").write_text("")

    found = batch.discover([str(tmp_path)])

    assert [path.name for path in found] == ["a.psd", "b.psd", "c.psd"]


def test_a_named_file_contributes_itself(tmp_path):
    psd = tmp_path / "one.psd"
    psd.write_bytes(b"")

    assert batch.discover([str(psd)]) == [psd]


def test_a_directory_and_a_file_naming_it_do_not_duplicate_it(tmp_path):
    psd = tmp_path / "one.psd"
    psd.write_bytes(b"")

    found = batch.discover([str(tmp_path), str(psd)])

    assert len(found) == 1


def test_a_path_that_does_not_exist_is_refused():
    with pytest.raises(ValueError, match="does not exist"):
        batch.discover(["psd/definitely-not-here.psd"])


# --- planning ---------------------------------------------------------------


def test_each_document_gets_its_own_output_directory(tmp_path):
    documents = [tmp_path / "WindowBag.psd", tmp_path / "WindowShop.psd"]

    planned = batch.plan_documents(documents, tmp_path / "artifacts")

    assert [key for _, key, _ in planned] == ["WindowBag", "WindowShop"]
    assert [out.name for _, _, out in planned] == ["WindowBag", "WindowShop"]


def test_two_documents_that_would_share_a_key_are_refused_before_anything_runs(tmp_path):
    """The second would silently replace the first; say so instead."""
    documents = [tmp_path / "a" / "Demo.psd", tmp_path / "b" / "Demo.psd"]
    for document in documents:
        document.parent.mkdir(parents=True, exist_ok=True)
        document.write_bytes(b"")

    with pytest.raises(ValueError, match="would both be filed under"):
        batch.plan_documents(documents, tmp_path / "artifacts")


# --- running ----------------------------------------------------------------


class _Recorder:
    """Stands in for pipeline.run_build and records how it was called."""

    def __init__(self, failing: str | None = None) -> None:
        self.calls: list[dict] = []
        self.failing = failing

    def __call__(self, psd_path, out_dir, **kwargs):
        self.calls.append({"psd": Path(psd_path), "out": Path(out_dir), **kwargs})
        if self.failing is not None and Path(psd_path).name == self.failing:
            raise pipeline.NodeFailure(pipeline.NODES["fgui"], 3)
        return {node.name: "ok" for node in pipeline.NODES.values()}


@pytest.fixture
def three_documents(tmp_path):
    documents = tmp_path / "psd"
    documents.mkdir()
    for name in ("WindowBag.psd", "WindowShop.psd", "WindowRank.psd"):
        (documents / name).write_bytes(b"")
    return documents


def test_every_document_is_built_into_its_own_directory(three_documents, tmp_path, monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(batch.pipeline, "run_build", recorder)

    code = batch.run_batch([str(three_documents)], tmp_path / "artifacts")

    assert code == 0
    assert len(recorder.calls) == 3
    outs = [call["out"] for call in recorder.calls]
    assert len(set(outs)) == 3
    assert all(out.name.startswith("Window") for out in outs)


def test_the_target_is_shared_and_each_document_keeps_its_own_artifacts(
    three_documents, tmp_path, monkeypatch
):
    recorder = _Recorder()
    monkeypatch.setattr(batch.pipeline, "run_build", recorder)

    batch.run_batch(
        [str(three_documents)],
        tmp_path / "artifacts",
        fgui_project=tmp_path / "fgui",
    )

    assert {call["fgui_project"] for call in recorder.calls} == {tmp_path / "fgui"}
    outs = [call["out"] for call in recorder.calls]
    assert len(set(outs)) == 3
    assert all(out.parent == tmp_path / "artifacts" for out in outs)


def test_one_failing_document_does_not_stop_the_others(three_documents, tmp_path, monkeypatch):
    recorder = _Recorder(failing="WindowShop.psd")
    monkeypatch.setattr(batch.pipeline, "run_build", recorder)

    code = batch.run_batch([str(three_documents)], tmp_path / "artifacts")

    assert code == batch.BATCH_FAILED
    assert len(recorder.calls) == 3


def test_stop_on_error_stops_at_the_first_failure(three_documents, tmp_path, monkeypatch):
    # Discovery order is alphabetical, so WindowRank is the second document and
    # the third must never be reached.
    recorder = _Recorder(failing="WindowRank.psd")
    monkeypatch.setattr(batch.pipeline, "run_build", recorder)

    code = batch.run_batch([str(three_documents)], tmp_path / "artifacts", stop_on_error=True)

    assert code == batch.BATCH_FAILED
    assert [call["psd"].name for call in recorder.calls] == [
        "WindowBag.psd",
        "WindowRank.psd",
    ]


def test_the_summary_names_every_document_and_its_status(three_documents, tmp_path, monkeypatch):
    monkeypatch.setattr(batch.pipeline, "run_build", _Recorder(failing="WindowShop.psd"))

    batch.run_batch([str(three_documents)], tmp_path / "artifacts")

    summary = json.loads((tmp_path / "artifacts" / batch.REPORT_NAME).read_text(encoding="utf-8"))
    assert summary["schema"] == batch.REPORT_SCHEMA
    assert summary["counts"] == {"ok": 2, "failed": 1}
    by_key = {entry["key"]: entry for entry in summary["documents"]}
    assert by_key["WindowShop"]["status"] == "failed"
    assert by_key["WindowShop"]["error"].startswith("node fgui (06-fgui) failed")
    assert by_key["WindowBag"]["status"] == "ok"


def test_a_replayed_batch_writes_the_same_summary(three_documents, tmp_path, monkeypatch):
    """Same inputs, same bytes: the summary carries no timestamp or run id.

    Run into the same root twice, because the summary records where each
    document was written -- replaying into a different root is a different run.
    """
    monkeypatch.setattr(batch.pipeline, "run_build", _Recorder())
    root = tmp_path / "artifacts"
    batch.run_batch([str(three_documents)], root)
    payload = (root / batch.REPORT_NAME).read_bytes()

    batch.run_batch([str(three_documents)], root)

    assert (root / batch.REPORT_NAME).read_bytes() == payload


def test_dry_run_names_the_plan_without_building(three_documents, tmp_path, monkeypatch, capsys):
    recorder = _Recorder()
    monkeypatch.setattr(batch.pipeline, "run_build", recorder)

    code = batch.run_batch([str(three_documents)], tmp_path / "artifacts", dry_run=True)

    assert code == 0
    assert recorder.calls == []
    out = capsys.readouterr().out
    assert "WindowBag" in out and "WindowShop" in out


def test_no_documents_is_a_usage_error(tmp_path):
    (tmp_path / "empty").mkdir()

    assert batch.run_batch([str(tmp_path / "empty")], tmp_path / "out") == batch.USAGE_ERROR


def test_a_collision_is_a_usage_error_not_a_partial_run(tmp_path):
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "Demo.psd").write_bytes(b"")

    code = batch.run_batch(
        [str(tmp_path / "a"), str(tmp_path / "b")], tmp_path / "out"
    )

    assert code == batch.USAGE_ERROR
    assert not (tmp_path / "out" / batch.REPORT_NAME).exists()
