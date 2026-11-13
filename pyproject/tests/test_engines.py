"""7d: the two FairyGUI engines, selectable and comparable.

Two generators exist at once on purpose.  These tests pin the two things that
keeps honest: each engine is reachable through one flag, and the comparison
between them states what differs instead of picking a winner.

The comparison runs both engines against a real PSD, so it is slow; it is marked
and skipped unless explicitly requested.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from psd2ui import pipeline
from psd2ui.cli import build_parser
from psd2ui.commands import batch

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "compare_fgui_engines.py"
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"


@pytest.fixture(scope="module")
def comparison():
    spec = importlib.util.spec_from_file_location("compare_fgui_engines", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# --- one request carries the engine -----------------------------------------


def test_the_run_carries_the_engine_and_defaults_to_auto():
    request = pipeline.context(
        "art/screens/ugui-demo.psd",
        out=Path("out"),
        fgui_project=Path("fguiproject"),
    )

    # auto: the packages a document declares with #screen/#lib decide the
    # output; the one-package-per-file model is what a document that declares
    # none falls back to.
    assert request.fgui_engine == "auto"


def test_the_fgui_stage_hands_the_requested_engine_to_the_command(monkeypatch):
    """The stage function is the seam: one place decides which generator runs.

    Asked of the node directly rather than through the whole pipeline, because a
    full run would also parse the document for a reason that has nothing to do
    with the engine.
    """
    seen: list[str] = []

    def fake_run_fgui(out_dir, project_dir, *, engine="legacy"):
        seen.append(engine)
        return 0

    from psd2ui.commands import fgui as fgui_command

    monkeypatch.setattr(fgui_command, "run_fgui", fake_run_fgui)
    request = pipeline.context(
        "art/screens/ugui-demo.psd",
        out=Path("out"),
        fgui_project=Path("fguiproject"),
        fgui_engine="ir",
    )

    assert pipeline.NODES["fgui"].run(request) == 0
    assert seen == ["ir"]


# --- the batch can run either engine ----------------------------------------


def test_the_batch_accepts_the_engine():
    parser = build_parser()
    args = parser.parse_args(
        ["batch", "art/screens/ugui-demo.psd", "--out", "x", "--fgui-engine", "ir"]
    )

    assert args.fgui_engine == "ir"


def test_the_batch_hands_the_engine_to_the_pipeline(tmp_path, monkeypatch):
    """The engine is one value threaded through, not a pre-built IR.

    The pipeline's ``ir`` node runs for the engine that reads it, so the batch
    no longer needs a flag asking for the semantic layer separately.
    """
    seen: list[str] = []

    def record(psd_path, out_dir, **kwargs):
        seen.append(kwargs["fgui_engine"])
        return {node.name: "ok" for node in pipeline.NODES.values()}

    monkeypatch.setattr(batch.pipeline, "run_build", record)

    code = batch.run_batch([str(DEMO_PSD)], tmp_path / "artifacts", fgui_engine="ir")

    assert code == 0
    assert seen == ["ir"]


# --- the comparison script --------------------------------------------------


def test_the_script_refuses_a_missing_document(comparison, tmp_path):
    assert comparison.main([str(tmp_path / "nope.psd")]) == 2


@pytest.mark.slow
def test_a_real_comparison_runs_both_engines(comparison, tmp_path):
    """Both engines run on the same document and the result names the difference.

    Marked slow: it drives the whole pipeline twice, including the Unity stage of
    neither -- the FGUI stages only -- but still parses and slices the document.
    """
    result = comparison.compare(DEMO_PSD, tmp_path)

    assert result.get("failed") is None, result.get("steps")
    assert result["legacy"]["engine"] == "legacy"
    assert result["ir"]["engine"] == "uiir"
    assert result["legacy"]["resources"] == result["ir"]["resources"]
    # The sample uses v1 suffixes, which the IR path deliberately does not read,
    # so the component counts differ and the difference is reported.
    assert result["legacy"]["components"] != result["ir"]["components"]
    assert any("组件数不同" in line for line in result["differences"])


# --- the engine flag must not change what the report says the input was ------
#
# The aggregate refuses a run whose stage reports disagree about the input
# document, and the parse stage records the source relative to the artifact
# directory while the semantic layer records it relative to the project root.
# The auto path hands the parse record forward for exactly that reason; the
# explicit `--engine ir` path did not, so a composed build failed at the end with
# "stage reports disagree about the input document".


def test_the_ir_engine_hands_the_parse_record_to_the_generator(monkeypatch, tmp_path):
    from psd2ui.commands import fgui as fgui_command
    from psd2ui.generate.fgui_ir import generator as ir_generator

    out = tmp_path / "out"
    (out / ir_generator.STAGE).mkdir(parents=True)
    (out / "01-parse").mkdir(parents=True)
    record = {"path": "../../art/screens/ugui-demo.psd", "sha256": "a" * 64}
    (out / "01-parse" / "stage.json").write_text(
        f'{{"stage": "01-parse", "status": "ok", "artifacts": [], "input": {record!r}}}'.replace("'", '"'),
        encoding="utf-8",
    )
    (out / ir_generator.IR_NAME).write_text('{"packages": {}}', encoding="utf-8")
    seen = {}

    def fake_generate(out_dir, project_dir, **kwargs):
        seen.update(kwargs)
        return {}

    monkeypatch.setattr(ir_generator, "generate", fake_generate)

    fgui_command.run_fgui(str(out), str(tmp_path / "proj"), engine="ir")

    assert seen.get("input_record") == record
