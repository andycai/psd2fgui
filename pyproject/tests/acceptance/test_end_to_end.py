"""The automated items, decided from the committed products (T-04, AC-3).

This is the acceptance report's own integration test: it runs the real checkers
against the artifacts and the FairyGUI project that are committed to the
repository, which is exactly what the report claims when it prints "passed".
"""

from __future__ import annotations

import json
from functools import cache

import pytest

from psd2ui.verify import report
from tests.e2e.conftest import DEMO_PSD, REPO_ROOT

pytestmark = pytest.mark.slow  # every checker over the committed products

CANONICAL = REPO_ROOT / "artifacts" / "ugui-demo"
FGUI_PROJECT = REPO_ROOT / "fguiproject"

AUTOMATED_IDS = (
    "parse-fidelity",
    "dual-mode-consistency",
    "asset-dedup",
    "screen-assembly",
)


@cache
def _evaluate():
    """The automated verdicts, computed once per process.

    Three tests read the same evaluation of the same committed products; running
    it per test re-ran every checker three times (measured 61s of the module's
    70s).  The checkers only read the working tree, so one evaluation is the same
    answer as three.
    """
    return report.evaluate(
        out_dir=CANONICAL,
        psd_path=DEMO_PSD,
        fgui_project=FGUI_PROJECT,
    )


def test_every_automated_item_passes_on_the_committed_products():
    verdicts = _evaluate()

    # Exactly the automated ids, so an unexpected extra verdict fails too.
    assert set(verdicts) == set(AUTOMATED_IDS)
    for item in AUTOMATED_IDS:
        if item == "screen-assembly":
            continue
        assert verdicts[item] == report.PASSED, item
    assert verdicts["screen-assembly"]["status"] == report.PASSED


def test_the_screen_assembly_item_keeps_one_conclusion_per_target():
    result = _evaluate()["screen-assembly"]

    assert [backend["backend"] for backend in result["backends"]] == ["fgui"]
    for backend in result["backends"]:
        assert backend["status"] == report.PASSED, backend
        assert backend["entry"]
        # A passing backend carries no detail; only a failure explains itself.
        assert "detail" not in backend


def test_the_report_of_those_verdicts_keeps_the_human_one_pending(
    tmp_path,
):
    written = report.write_report(
        tmp_path,
        _evaluate(),
        report.editor_confirmed(CANONICAL / "06-fgui" / "closure.json"),
    )

    payload = json.loads(written.read_text(encoding="utf-8"))
    statuses = {item["id"]: item["status"] for item in payload["items"]}

    assert sorted(statuses) == [
        "asset-dedup",
        "dual-mode-consistency",
        "fgui-open",
        "parse-fidelity",
        "screen-assembly",
    ]
    assert all(
        statuses[item] == report.PASSED
        for item in statuses
        if item != "fgui-open"
    )
    assert statuses["fgui-open"] == report.PENDING
