"""The IR/document guard under intentional transforms (AC-4, plan T-01).

03-assets has to re-read the PSD for pixels, so it checks the recorded IR against
the document.  A variant is a *deliberate* transform of that IR, which the parse
stage now records, so the guard distinguishes three cases instead of demanding
set equality everywhere:

* no variant      -> the node sets must be exactly equal (a regular run);
* hide-layers     -> the IR is a proper subset, and every missing node must be
                     listed in the stage report's skipped_hidden;
* inject-duplicates -> every extra node must be a recorded clone that still
                     agrees with its source, and nothing else may be extra.

The rejection tests below are the point of the file: the guard must keep refusing
a stale or foreign IR, an unrecorded loss, and a clone that does not match the
node it claims to copy.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable

import pytest

from psd2ui.assets import export

from tests.assets.conftest import DEMO_OUT

#: A node of the sample document that is safe to copy, hide or drop.  Its name is
#: unique, so a skipped_hidden entry derived from it cannot be ambiguous.
SUBJECT = "n000001"
SUBJECT_NAME = "CircleFilled.filled"
CLONE = "n000099"


def _parse_copy(tmp_path: Path) -> Path:
    """A private, mutable copy of the committed 01-parse artifacts."""
    parse_dir = tmp_path / "01-parse"
    shutil.copytree(DEMO_OUT / "01-parse", parse_dir)
    return parse_dir


def _load(parse_dir: Path) -> dict[str, Any]:
    return json.loads((parse_dir / "stage.json").read_text(encoding="utf-8"))


def _layers(parse_dir: Path) -> dict[str, Any]:
    return json.loads((parse_dir / "layers.json").read_text(encoding="utf-8"))


def _rewrite(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
    (parse_dir / "stage.json").write_text(json.dumps(report), encoding="utf-8")
    (parse_dir / "layers.json").write_text(json.dumps(layers), encoding="utf-8")


def _document_node(layers: dict[str, Any], node_id: str) -> dict[str, Any]:
    return layers["nodes"][node_id]


def _exportable(layers: dict[str, Any]) -> set[str]:
    """The node ids a successful load must produce: the recorded pixel nodes."""
    return {node_id for node_id, record in layers["nodes"].items() if record["kind"] == "pixel"}


def _record_a_clone(layers: dict[str, Any], *, clone_id: str = CLONE, source_id: str = SUBJECT) -> None:
    """Append a clone of *source_id* to the IR, exactly as the variant would."""
    clone = dict(_document_node(layers, source_id))
    clone["parent"] = None
    clone["children"] = []
    layers["nodes"][clone_id] = clone


def _mutate(tmp_path: Path, mutate: Callable[[Path, dict[str, Any], dict[str, Any]], None]) -> Path:
    parse_dir = _parse_copy(tmp_path)
    report, layers = _load(parse_dir), _layers(parse_dir)
    mutate(parse_dir, report, layers)
    _rewrite(parse_dir, report, layers)
    return parse_dir


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """An untouched, variant-free copy of the committed artifacts."""
    return _parse_copy(tmp_path)


def test_a_plain_run_accepts_the_document_it_was_parsed_from(plain):
    sources = export.load_stage(plain.parent)
    assert {source.node for source in sources} == _exportable(_layers(plain))


def test_a_plain_run_still_refuses_an_ir_that_does_not_match_the_document(tmp_path):
    """Case 1: no variant recorded means the strict set equality is unchanged."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        assert report.get("variants", []) == []
        assert report.get("duplicate_sources", {}) == {}
        _record_a_clone(layers)

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(ValueError, match="n000099 is not in the document"):
        export.load_stage(parse_dir.parent)


def test_missing_provenance_fields_are_treated_as_no_variant(tmp_path):
    """Case 5: an older artifact without the keys must not be let through."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report.pop("variants")
        report.pop("duplicate_sources")
        _record_a_clone(layers)

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(ValueError, match="n000099 is not in the document"):
        export.load_stage(parse_dir.parent)


def test_hide_layers_accepts_a_subset_whose_losses_are_all_recorded(tmp_path):
    """Case 2: a recorded removal is a transformation, not a stale artifact."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["hide-layers"]
        del layers["nodes"][SUBJECT]
        report["skipped_hidden"] = list(report["skipped_hidden"]) + [SUBJECT_NAME]

    parse_dir = _mutate(tmp_path, mutate)
    assert SUBJECT not in {source.node for source in export.load_stage(parse_dir.parent)}


def test_hide_layers_refuses_a_loss_it_cannot_account_for(tmp_path):
    """Case 2 rejection: an unrecorded missing node is a corruption, not a variant."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["hide-layers"]
        del layers["nodes"][SUBJECT]

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(ValueError, match=f"{SUBJECT} is missing from the IR but is not listed in skipped_hidden"):
        export.load_stage(parse_dir.parent)


def test_hide_layers_refuses_a_node_the_document_does_not_have(tmp_path):
    """An extra node under hide-layers is not a clone either, so it is refused."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["hide-layers"]
        _record_a_clone(layers)

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(
        ValueError, match=f"{CLONE} is not in the document and is not listed in duplicate_sources"
    ):
        export.load_stage(parse_dir.parent)


def test_a_hidden_node_whose_bbox_disagrees_is_still_refused(tmp_path):
    """The subset rule keeps the original kind/bbox agreement check."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["hide-layers"]
        del layers["nodes"][SUBJECT]
        report["skipped_hidden"] = list(report["skipped_hidden"]) + [SUBJECT_NAME]
        layers["nodes"]["n000002"]["bbox"] = [0, 0, 5, 5]

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(ValueError, match="n000002 disagrees with the document"):
        export.load_stage(parse_dir.parent)


def test_inject_duplicates_accepts_a_clone_that_matches_its_source(tmp_path):
    """Case 3: the clone is extra by construction and recorded as such."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["inject-duplicates"]
        _record_a_clone(layers)
        report["duplicate_sources"] = {CLONE: SUBJECT}

    parse_dir = _mutate(tmp_path, mutate)
    loaded = {source.node for source in export.load_stage(parse_dir.parent)}
    assert CLONE in loaded and SUBJECT in loaded


def test_inject_duplicates_refuses_an_extra_node_it_cannot_place(tmp_path):
    """Case 3 rejection: an unrecorded extra node is exactly what the guard is for."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["inject-duplicates"]
        _record_a_clone(layers)
        report["duplicate_sources"] = {}

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(
        ValueError, match=f"{CLONE} is not in the document and is not listed in duplicate_sources"
    ):
        export.load_stage(parse_dir.parent)


def test_inject_duplicates_refuses_a_clone_that_does_not_match_its_source(tmp_path):
    """Case 4 rejection: a clone that is not an exact copy is not the variant."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["inject-duplicates"]
        _record_a_clone(layers)
        layers["nodes"][CLONE]["bbox"] = [0, 0, 7, 7]
        report["duplicate_sources"] = {CLONE: SUBJECT}

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(ValueError, match=f"{CLONE} is a clone of {SUBJECT}"):
        export.load_stage(parse_dir.parent)


def test_inject_duplicates_refuses_a_clone_whose_source_is_not_in_the_document(tmp_path):
    """A mapping that points at a node no document has cannot license an extra node."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["inject-duplicates"]
        _record_a_clone(layers)
        report["duplicate_sources"] = {CLONE: "n000999"}

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(ValueError, match="n000999 is not a node of the document"):
        export.load_stage(parse_dir.parent)


def test_a_clone_whose_source_is_dropped_by_hide_layers_is_refused(tmp_path):
    """Case 4: both rule sets apply at once, so a dangling pair cannot pass."""

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["hide-layers", "inject-duplicates"]
        _record_a_clone(layers)
        report["duplicate_sources"] = {CLONE: SUBJECT}
        del layers["nodes"][SUBJECT]
        report["skipped_hidden"] = list(report["skipped_hidden"]) + [SUBJECT_NAME]

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(ValueError, match=f"{CLONE} is a clone of {SUBJECT}"):
        export.load_stage(parse_dir.parent)


def test_a_combined_run_accepts_a_clone_that_survives_the_removal(tmp_path):
    """Case 4 acceptance: inject-duplicates,hide-layers keeps both rules happy."""

    keep = "n000010"

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["hide-layers", "inject-duplicates"]
        _record_a_clone(layers, source_id=keep)
        report["duplicate_sources"] = {CLONE: keep}
        del layers["nodes"][SUBJECT]
        report["skipped_hidden"] = list(report["skipped_hidden"]) + [SUBJECT_NAME]

    parse_dir = _mutate(tmp_path, mutate)
    loaded = {source.node for source in export.load_stage(parse_dir.parent)}
    assert loaded == _exportable(_layers(parse_dir))


def test_a_recorded_clone_that_is_no_longer_in_the_ir_is_refused(tmp_path):
    """Provenance that describes nothing is not given the benefit of the doubt.

    Here the IR itself matches the document exactly, so nothing else would
    notice the pair: the map alone claims a clone that was never written.
    """

    def mutate(parse_dir: Path, report: dict[str, Any], layers: dict[str, Any]) -> None:
        report["variants"] = ["inject-duplicates"]
        report["duplicate_sources"] = {CLONE: SUBJECT}

    parse_dir = _mutate(tmp_path, mutate)
    with pytest.raises(ValueError, match=f"{CLONE} is not in the IR"):
        export.load_stage(parse_dir.parent)
