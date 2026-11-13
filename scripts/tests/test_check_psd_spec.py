"""Tests for scripts/check_psd_spec.py.

Run from the repository root:

    uv run --project pyproject pytest scripts/tests -q
"""

# pyright: reportMissingImports=false
# The LSP workspace does not load pyproject/.venv for root-level scripts;
# the tests run through `uv run --project pyproject`.
from __future__ import annotations

import importlib.util
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace

from PIL import Image
from psd2ui.structure import ERROR_CODES as LAYOUT_ERRORS
from psd2ui.structure import WARNING_CODES as LAYOUT_WARNINGS
from psd2ui.uiir.diagnostics import ERROR_CODES as UI_ERRORS
from psd2ui.uiir.diagnostics import WARNING_CODES as UI_WARNINGS
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer
from psd_tools.constants import Tag

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_psd_spec.py"
CORPUS = ROOT / "art" / "screens" / "uiir_fgui_negative.psd"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_psd_spec", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check = _load_script()


# --- fixtures -------------------------------------------------------------


def _add(parent, node: dict) -> None:
    if node.get("pixel"):
        layer = PixelLayer.frompil(Image.new("RGB", (2, 2), (0, 0, 0)), parent, node["name"])
        layer.visible = node.get("visible", True)
        return
    created = Group.new(parent, node["name"])
    for child in node.get("children", ()):
        _add(created, child)


def make_psd(path: Path, *tree: dict, with_layer_ids: bool = False) -> Path:
    """Write a real PSD whose layer tree is *tree*.

    ``with_layer_ids`` stamps Photoshop's ``lyid`` block on every layer.  Without
    it psd-tools files carry no ids and the pipeline warns ``LAYER_ID_FALLBACK``,
    which is what most samples want (it exercises the fallback path); a sample
    that must be free of warnings needs them.
    """
    psd = PSDImage.new("RGB", (64, 64))
    for node in tree:
        _add(psd, node)
    if with_layer_ids:
        for index, layer in enumerate(psd.descendants(), start=1):
            layer.tagged_blocks.set_data(Tag.LAYER_ID, index)
    path.parent.mkdir(parents=True, exist_ok=True)
    psd.save(path)
    return path


def screen(*children: dict) -> dict:
    return {"name": "WndShop #screen", "children": children}


def pixel(name: str, *, visible: bool = True) -> dict:
    return {"name": name, "pixel": True, "visible": visible}


@dataclass
class FakeLayer:
    """Just enough of a psd-tools layer for the hidden-layer rule."""

    name: str
    visible: bool = True
    kind: str = "pixel"
    children: tuple[FakeLayer, ...] = ()

    def is_group(self) -> bool:
        return self.kind == "group"

    def __iter__(self):
        yield from self.children


def group_layer(name: str, *children: FakeLayer, visible: bool = True) -> FakeLayer:
    return FakeLayer(name=name, kind="group", children=children, visible=visible)


def fake_document(*nodes: SimpleNamespace) -> SimpleNamespace:
    """A document shaped like ``psd2ui.uiir.document.Document``."""

    def iter_nodes():
        yield from nodes

    return SimpleNamespace(nodes={node.uid: node for node in nodes}, iter_nodes=iter_nodes)


def ui_node(
    uid: str, name: str, *, kind: str = "pixel", text=None, parent=None, smart=None
) -> SimpleNamespace:
    return SimpleNamespace(
        uid=uid,
        raw_name=name,
        kind=kind,
        text=text,
        parent=parent,
        markers=check.markers.parse(name),
        smart=smart,
        children=[],
    )


def so(uid: str):
    """The part of a smart-object record this report reads."""
    return SimpleNamespace(uid=uid, component_id=None)


# --- the rule table -------------------------------------------------------


def test_rule_table_covers_both_upstream_closed_sets() -> None:
    """A code either checker can report must have a clause and an action."""
    upstream = UI_ERRORS | UI_WARNINGS | LAYOUT_ERRORS | LAYOUT_WARNINGS
    expected = {code for code in upstream if not code.startswith("LIBRARY_")}
    assert set(check.RULES) == expected


def test_library_mode_codes_are_out_of_scope() -> None:
    """§7.4.1 has its own script; quietly mapping its codes here would lie."""
    assert not [code for code in check.RULES if code.startswith("LIBRARY_")]


def test_every_rule_points_at_a_real_spec_section() -> None:
    text = (ROOT / "docs" / "psd-spec.md").read_text(encoding="utf-8")
    for rule in [*check.RULES.values(), *check.NOTES.values()]:
        number = rule.section.lstrip("§")
        heading = re.compile(
            rf"^(##|###) {re.escape(number)}\b|^\| {re.escape(number)} \|", re.M
        )
        assert heading.search(text), f"{rule.section} 在 docs/psd-spec.md 里找不到"


def test_local_codes_are_documented() -> None:
    text = (ROOT / "docs" / "psd-spec.md").read_text(encoding="utf-8")
    section = text.split("### 7.5", 1)[1].split("## 8", 1)[0]
    documented = set(re.findall(r"\|\s*`([A-Z0-9_]+)`\s*\|\s*(?:错误|警告|提示)\s*\|", section))
    assert documented == check.LOCAL_CODES


# --- the two clauses no other checker decides -----------------------------


def test_a_hidden_unmarked_layer_is_named_once() -> None:
    dropped = check.dropped_hidden([group_layer("Wnd #screen", FakeLayer("old", visible=False))])
    assert dropped == ["Wnd #screen/old"]


def test_a_dropped_group_is_not_expanded_into_its_children() -> None:
    inner = group_layer(
        "Old", FakeLayer("a", visible=False), FakeLayer("b", visible=False), visible=False
    )
    assert check.dropped_hidden([group_layer("Wnd #screen", inner)]) == ["Wnd #screen/Old"]


def test_a_hidden_state_layer_is_kept() -> None:
    assert check.dropped_hidden([group_layer("Wnd #screen", FakeLayer("bg@down", visible=False))]) == []


def test_a_hidden_group_kept_by_a_descendant_state_is_not_dropped() -> None:
    group = group_layer("Btn", FakeLayer("bg@over", visible=False), visible=False)
    assert check.dropped_hidden([group_layer("Wnd #screen", group)]) == []


def test_content_outside_every_package_is_left_to_package_content_ignored() -> None:
    """The pipeline already reports it; repeating it here would double-report."""
    tree = [group_layer("Root", group_layer("Wnd #screen", FakeLayer("Bg")), FakeLayer("tmp", visible=False))]
    assert check.dropped_hidden(tree) == []


def test_a_text_layer_without_engine_data_is_reported() -> None:
    document = fake_document(
        ui_node("d:layer:1", "Wnd #screen", kind="group"),
        ui_node("d:layer:2", "Title", kind="type", text=None, parent="d:layer:1"),
    )
    assert check.missing_text_engine(document) == ["Wnd #screen/Title"]


def test_a_text_layer_with_engine_data_is_not_reported() -> None:
    document = fake_document(ui_node("d:layer:1", "Title", kind="type", text={"text": "金额"}))
    assert check.missing_text_engine(document) == []


def test_layer_path_walks_to_the_root() -> None:
    document = fake_document(
        ui_node("d:layer:1", "Wnd #screen", kind="group"),
        ui_node("d:layer:2", "Card", kind="group", parent="d:layer:1"),
        ui_node("d:layer:3", "Title", kind="type", parent="d:layer:2"),
    )
    assert check.layer_path(document, "d:layer:3") == "Wnd #screen/Card/Title"


def test_kept_agrees_with_the_exporter_on_real_layers() -> None:
    """The §2.3.2 mirror must not drift from ``uiir.document``.

    This report re-states which hidden layers survive, because the exporter's
    helper is private.  A re-statement that drifts would tell a reader a layer
    is dropped while the product still contains it (or the reverse), so the two
    are compared on every layer of the committed samples -- a change to either
    side turns this red instead of silently disagreeing.
    """
    from psd2ui.uiir.document import _is_kept

    for path in sorted((ROOT / "art" / "screens").glob("*.psd")):
        psd = PSDImage.open(path)
        for layer in psd.descendants():
            mine = check._kept(layer)
            theirs = _is_kept(layer, check.markers.parse(str(layer.name or "")))
            assert mine == theirs, f"{path.name}: {layer.name!r}"


# --- the two name heuristics (§2.4.1 duplicate definitions, §3.2 role) ---


def test_a_button_named_group_without_a_marker_is_noted() -> None:
    document = fake_document(ui_node("d:layer:1", "btn_ok", kind="group"))
    hints = check.role_name_hints(document)
    assert list(hints) == ["btn"]
    assert hints["btn"] == ["btn_ok"]


def test_a_role_marker_silences_the_name_hint() -> None:
    document = fake_document(ui_node("d:layer:1", "btn_ok #btn", kind="group"))
    assert check.role_name_hints(document) == {}


def test_a_role_marker_on_an_ancestor_silences_the_hint() -> None:
    """A piece inside a declared button has no role of its own to declare."""
    document = fake_document(
        ui_node("d:layer:1", "Ok #btn", kind="group"),
        ui_node("d:layer:2", "btn_label", kind="group", parent="d:layer:1"),
    )
    assert check.role_name_hints(document) == {}


def test_a_button_piece_is_not_a_control() -> None:
    """A pixel/shape/text named btn_x is part of a button, not one."""
    document = fake_document(ui_node("d:layer:1", "btn_piece", kind="pixel"))
    assert check.role_name_hints(document) == {}


def test_a_name_that_hints_nothing_is_not_noted() -> None:
    document = fake_document(ui_node("d:layer:1", "Background", kind="group"))
    assert check.role_name_hints(document) == {}


def test_a_legacy_suffix_names_the_role_it_declares() -> None:
    """`.tg` says toggle; the word "dropdown" in the stem must not override it.

    Read through the rules file (§8's mechanical truth source) rather than a
    second hand-written table.  On an ``item`` stem the rules file calls this a
    *checkbox* (``suffix.stem_override``), which §3.2 folds into ``#toggle``.
    """
    document = fake_document(
        ui_node("d:layer:1", "DropdownItem.tg", kind="group"),
        ui_node("d:layer:2", "Switch.tg", kind="group"),
    )
    hints = check.role_name_hints(document)
    assert list(hints) == ["toggle"]
    assert len(hints["toggle"]) == 2


def test_a_legacy_suffix_that_declares_no_role_is_not_noted() -> None:
    """`.label` / `.bg` declare "not a control"; there is no marker to ask for."""
    document = fake_document(
        ui_node("d:layer:1", "ButtonTxt.label", kind="group"),
        ui_node("d:layer:2", "ListBg.bg", kind="group"),
    )
    assert check.role_name_hints(document) == {}


def test_the_role_hint_is_aggregated_per_code() -> None:
    document = fake_document(
        ui_node("d:layer:1", "btn_a", kind="group"),
        ui_node("d:layer:2", "btn_b", kind="group"),
        ui_node("d:layer:3", "列表项", kind="group"),
    )
    hints = check.role_name_hints(document)
    assert sorted(hints) == ["btn", "list"]
    assert len(hints["btn"]) == 2


def test_every_name_hint_maps_to_a_real_role_marker() -> None:
    """A typo in a hint key would silently disable that rule."""
    from psd2ui.uiir.build import ROLE_MARKERS

    assert set(check.ROLE_NAME_HINTS) == set(ROLE_MARKERS)


def test_the_same_name_on_two_definitions_is_noted() -> None:
    document = fake_document(
        ui_node("d:layer:1", "btn_primary", kind="smartobject", smart=so("so:a")),
        ui_node("d:layer:2", "btn_primary 拷贝", kind="smartobject", smart=so("so:b")),
        # The copy shares the uid, so it is one definition with two placements.
        ui_node("d:layer:3", "btn_primary", kind="smartobject", smart=so("so:a")),
    )
    found = check.duplicate_component_names(document)
    assert [name for name, _ in found] == ["btn_primary"]
    assert sorted(found[0][1]) == ["so:a", "so:b"]


def test_one_definition_with_many_placements_is_not_a_duplicate() -> None:
    document = fake_document(
        ui_node("d:layer:1", "組 18", kind="smartobject", smart=so("so:a")),
        ui_node("d:layer:2", "組 18", kind="smartobject", smart=so("so:a")),
    )
    assert check.duplicate_component_names(document) == []


def test_two_pictures_sharing_a_name_are_not_duplicate_components() -> None:
    """Neither is exported as a component, so there is nothing to keep in sync."""
    document = fake_document(
        ui_node("d:layer:1", "icon", kind="smartobject", smart=so("so:a")),
        ui_node("d:layer:2", "icon 拷贝", kind="smartobject", smart=so("so:b")),
    )
    assert check.duplicate_component_names(document) == []


def test_the_duplicate_name_ignores_a_trailing_copy_number() -> None:
    document = fake_document(
        ui_node("d:layer:1", "tab_75 #btn", kind="smartobject", smart=so("so:a")),
        ui_node("d:layer:2", "tab_75 #btn", kind="smartobject", smart=so("so:a")),
        ui_node("d:layer:3", "tab_75 拷贝 2 #btn", kind="smartobject", smart=so("so:b")),
    )
    assert [name for name, _ in check.duplicate_component_names(document)] == ["tab_75"]


# --- the command line -----------------------------------------------------


def test_a_clean_document_exits_zero(tmp_path: Path, capsys) -> None:
    path = make_psd(tmp_path / "clean.psd", screen(pixel("Bg")))
    assert check.main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "结论：合规" in out
    assert "TEXT_ENGINE_MISSING" not in out


def test_a_hidden_layer_is_a_note_and_not_a_failure(tmp_path: Path, capsys) -> None:
    path = make_psd(tmp_path / "hidden.psd", screen(pixel("Bg"), pixel("old", visible=False)))
    assert check.main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "提示（" in out
    assert "@ WndShop #screen/old" in out


def test_a_marked_hidden_layer_is_not_a_note(tmp_path: Path, capsys) -> None:
    path = make_psd(tmp_path / "state.psd", screen(pixel("Bg"), pixel("bg@down", visible=False)))
    check.main([str(path)])
    assert "提示（" not in capsys.readouterr().out


def test_strict_turns_a_warning_into_a_failure(tmp_path: Path, capsys) -> None:
    # A PSD written by psd-tools carries no layer ids, so it warns
    # LAYER_ID_FALLBACK without having any error.
    path = make_psd(tmp_path / "warn.psd", screen(pixel("Bg")))
    assert check.main([str(path)]) == 0
    assert check.main([str(path), "--strict"]) == 1


def test_a_note_never_changes_the_verdict() -> None:
    """The one promise a note makes, pinned so no later edit can break it.

    §7.5 says notes never change the exit code.  That is a claim about the
    decision, not about whether a report happens to have warnings: the earlier
    acceptance round measured ``--strict`` exiting 1 on a document whose six
    warnings predate these notes, which is ``--strict`` working as defined.
    """
    report = check.Report(
        Path("x.psd"),
        issues=[],
        notes=[
            check.Finding("HIDDEN_LAYER_DROPPED", check.NOTE, "a/b", "隐藏层不会进入产物"),
            check.Finding("DUPLICATE_COMPONENT_NAME", check.NOTE, "", "两份定义"),
            check.Finding("ROLE_NAME_WITHOUT_MARKER", check.NOTE, "", "没有角色标记"),
        ],
    )
    assert report.ok(strict=False) is True
    assert report.ok(strict=True) is True
    # And they are not silently counted as warnings, which is what would make
    # them block under --strict.
    assert report.warnings == []
    assert report.errors == []


def test_a_note_alone_exits_zero_under_strict(tmp_path: Path, capsys) -> None:
    """The same promise end to end, with --strict: notes alone keep exit 0.

    The sample carries layer ids so the pipeline raises no warning at all; with
    ``--strict`` that makes the notes the only findings, which is exactly the
    case the flag is supposed to ignore.
    """
    path = make_psd(
        tmp_path / "notes.psd",
        screen(pixel("Bg"), pixel("old", visible=False)),
        with_layer_ids=True,
    )
    assert check.main([str(path)]) == 0
    capsys.readouterr()
    assert check.main([str(path), "--strict"]) == 0
    out = capsys.readouterr().out
    assert "HIDDEN_LAYER_DROPPED" in out
    assert "提示（1" in out
    assert "错误 0，警告 0" in out


def test_the_negative_corpus_fails_with_adjustments(capsys) -> None:
    assert check.main([str(CORPUS)]) == 1
    out = capsys.readouterr().out
    assert "需要调整的项目" in out
    assert "§2.7" in out
    assert "LAYOUT_PACKAGE_MARKER_NOT_GROUP" in out


def test_json_output_is_machine_readable(tmp_path: Path, capsys) -> None:
    path = make_psd(tmp_path / "hidden.psd", screen(pixel("Bg"), pixel("old", visible=False)))
    assert check.main([str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "psd2ui.spec-report/1"
    assert payload["ok"] is True
    assert payload["counts"]["errors"] == 0
    assert payload["notes"][0]["code"] == "HIDDEN_LAYER_DROPPED"
    assert any(entry["section"] == "§2.3.2" for entry in payload["adjustments"])


def test_json_lists_every_issue_with_its_section(capsys) -> None:
    assert check.main([str(CORPUS), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["counts"]["errors"] > 0
    for issue in payload["issues"]:
        assert issue["section"].startswith("§"), issue
        assert issue["severity"] in {"error", "warning"}
    for entry in payload["adjustments"]:
        assert entry["fix"], entry
        assert entry["codes"]


def test_a_missing_path_is_a_usage_error(capsys) -> None:
    assert check.main(["nope.psd"]) == 2
    assert "路径不存在" in capsys.readouterr().err


def test_a_non_psd_suffix_is_a_usage_error(tmp_path: Path, capsys) -> None:
    other = tmp_path / "notes.txt"
    other.write_text("x", encoding="utf-8")
    assert check.main([str(other)]) == 2
    assert "不是 PSD" in capsys.readouterr().err
