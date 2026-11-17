"""The aggregated manifest: stage coverage, product inventory, determinism (T-02).

Contract 2 makes manifest.json the single cross-stage aggregate.  It must name
every stage, list the target's products, and stay free of anything volatile:
absolute paths and timestamps would break the byte-identical rerun of AC-6.
"""

from __future__ import annotations

import json
import re

import pytest

from psd2ui import pipeline

pytestmark = pytest.mark.slow  # shares demo_build, which parses the whole document

TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def _manifest(root):
    return json.loads((root / "manifest.json").read_text(encoding="utf-8"))


def test_the_manifest_covers_every_stage(demo_build):
    root, _ = demo_build

    # One stage leaves a report: the semantic layer writes ``uiir.json`` in the
    # output root rather than a numbered directory, so it has none of its own.
    assert _manifest(root)["stages"] == {"06-fgui": "ok"}


def test_the_manifest_lists_the_products_of_every_target(demo_build):
    root, _ = demo_build

    outputs = _manifest(root)["outputs"]

    assert sorted(outputs) == ["fgui"]
    for target, paths in outputs.items():
        assert paths, target
        for path in paths:
            # Each target's entries are named against the scratch root this build
            # wrote to, and every one of them names a file that is really there.
            assert not path.startswith("/"), path
            assert (root / path).is_file(), path


def test_the_fgui_inventory_names_the_package_files(demo_build):
    root, _ = demo_build

    fgui = _manifest(root)["outputs"]["fgui"]

    # The package files are named after their component's display name, not its
    # internal id: the screen component sits at the package root, a slider
    # Slider_sld.xml is one of the other components under components/.
    assert "fguiproject/game.fairy" in fgui
    assert "fguiproject/assets/ugui-demo/ugui-demo.xml" in fgui
    assert not any(path.endswith("/n000000.xml") for path in fgui)
    assert any(path.endswith(".png") for path in fgui)


def test_the_inventories_are_sorted_and_free_of_duplicates(demo_build):
    root, _ = demo_build

    for target, paths in _manifest(root)["outputs"].items():
        assert paths == sorted(paths), target
        assert len(paths) == len(set(paths)), target


def test_the_manifest_carries_no_absolute_path_or_timestamp(demo_build):
    root, _ = demo_build

    text = (root / "manifest.json").read_text(encoding="utf-8")
    payload = json.loads(text)

    assert str(root) not in text
    assert not TIMESTAMP.search(text)
    assert payload["input"]["path"] == "art/screens/ugui-demo.psd"


def test_the_missing_font_and_degraded_node_inventories_are_visible(demo_build):
    root, _ = demo_build

    payload = _manifest(root)

    # The families the document's text actually asks for and this machine does
    # not have, each with the font that was used instead.
    assert {entry["requested_font"] for entry in payload["missing_fonts"]} == {
        "Adobe Heiti Std",
        "Microsoft YaHei UI",
    }
    for entry in payload["missing_fonts"]:
        assert entry["fallback_font"]
    # The sample needs no degradation for the FairyGUI product, so the key is
    # present and empty: a reader can tell "nothing was degraded" from "the
    # inventory was never written".
    assert payload["degraded_nodes"] == []
    assert "skipped_hidden" in payload


def test_the_manifest_is_the_only_aggregate_written_by_the_build(demo_build):
    root, _ = demo_build

    # run.json is telemetry and is explicitly allowed to vary (core D-2), and the
    # semantic layer leaves its own two records plus the spec it was read
    # against.  None of those is an aggregate; no other top-level aggregate
    # exists.
    assert (root / "manifest.json").is_file()
    written = {path.name for path in root.iterdir() if path.is_file()}
    semantic = {"uiir.json", "diagnostics.json", "spec.json"}
    assert written - semantic == {"manifest.json", "run.json"}


# --- the interface entries (contract 2, D-9, T-01) --------------------------
#
# The inventory says what each target produced; the entries say where a person
# opens it.  Both are derived from the stage reports, so a build that redirected
# a target still describes itself honestly and the determinism replay matches.


def _stage_report(root, stage, payload):
    directory = root / stage
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(json.dumps(payload), encoding="utf-8")


def _inventory_tree(tmp_path):
    """A minimal output tree whose reports name every target's interface."""
    root = tmp_path / "artifacts"
    _stage_report(
        root,
        "06-fgui",
        {
            "project": "fguiproject/game.fairy",
            "components": [
                {"node": "screen", "file": "assets/ugui-demo/Screen.xml", "type": "container"}
            ],
            "resources": [],
            "screen": {"component": "assets/ugui-demo/Screen.xml"},
        },
    )
    (root / "manifest.json").write_text('{"stages": {}}', encoding="utf-8")
    return root


def _entries(root):
    pipeline.recompose_inventory(root, fgui_project="fguiproject")
    return _manifest(root)["entries"]


def test_the_entries_block_names_the_targets_interface_entry(tmp_path):
    entries = _entries(_inventory_tree(tmp_path))

    assert sorted(entries) == ["fgui"]
    assert entries["fgui"] == {
        "kind": "component",
        "path": "fguiproject/assets/ugui-demo/Screen.xml",
    }


def _entry_paths(entry):
    """Every path an entry names; its kind is not one."""
    return [value for key, value in entry.items() if key != "kind"]


def test_every_entry_is_a_listed_product_of_its_target(tmp_path):
    """D-9: an entry and its inventory counterpart are the same string.

    Stated as a property over every field rather than an enumeration, so a
    product the inventory forgets fails here, and a future target cannot
    reintroduce the same gap silently.
    """
    root = _inventory_tree(tmp_path)

    entries = _entries(root)
    outputs = _manifest(root)["outputs"]

    for backend, entry in entries.items():
        for path in _entry_paths(entry):
            assert path in outputs[backend], f"{backend}: {path}"


def test_a_report_that_names_no_fgui_screen_is_refused(tmp_path):
    root = _inventory_tree(tmp_path)
    _stage_report(
        root, "06-fgui", {"project": "fguiproject/game.fairy", "components": [], "resources": []}
    )

    with pytest.raises(ValueError, match="screen"):
        _entries(root)


def test_the_manifest_entries_name_the_interface_of_the_target(demo_build):
    root, _ = demo_build

    payload = _manifest(root)
    entries = payload["entries"]

    assert sorted(entries) == ["fgui"]
    # Every entry is a listed product of its target: the two fields are the same
    # strings and can be cross-checked (design D-9).
    for target, entry in entries.items():
        for path in _entry_paths(entry):
            assert (root / path).is_file(), target
            assert path in payload["outputs"][target], f"{target}: {path}"
    assert entries["fgui"]["path"].endswith(".xml")
