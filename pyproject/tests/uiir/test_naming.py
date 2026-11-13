"""#12: one document, three names -- and only one of them can be an identifier.

A document is known by its file stem (what the artist typed), by the key the
manifest records (a project-relative path), and by the name its products use.
Measured on the real corpus: 5 of 7 documents have stems that cannot be a code
identifier (`提示-购买灵力-8w(1)`, `风系养成排行榜`, ...), and the two products name
one document differently -- FGUI uses the stem, Unity uses the ASCII key
(`doc-8ee725f1`).

What this slice adds is not a renaming: it is (a) a project-stated name so a
document can be given an identifier without renaming the PSD, and (b) a report of
the consequence when no such name is given.  Nothing is transliterated and nothing
is silently mangled -- an invented ASCII spelling would be a name nobody chose.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from psd2ui import doc_key as doc_key_module
from psd2ui.uiir import build, config, diagnostics

REPO_ROOT = Path(__file__).resolve().parents[3]
CHINESE_PSD = REPO_ROOT / "art" / "screens" / "提示-购买灵力-8w(1).psd"
if not CHINESE_PSD.is_file():
    pytest.skip("PSD corpus absent", allow_module_level=True)
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"
CHINESE_KEY = CHINESE_PSD.relative_to(REPO_ROOT).with_suffix("").as_posix()


def _config(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "ui_project.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


# --- the config states the name ---------------------------------------------


def test_names_defaults_to_empty_and_is_reported():
    settings = config.ProjectConfig(root=Path("."))

    assert settings.names == {}
    assert settings.payload()["names"] == {}


def test_an_ascii_name_is_accepted(tmp_path):
    path = _config(tmp_path, {"names": {CHINESE_KEY: "WindowBuySpiritConfirm"}})

    settings = config.load(path, project_root=tmp_path)

    assert settings.names == {CHINESE_KEY: "WindowBuySpiritConfirm"}


@pytest.mark.parametrize("bad", ["提示-购买灵力", "a b", "a/b", "a.b", ""])
def test_a_name_that_cannot_be_an_identifier_is_refused_at_the_config(tmp_path, bad):
    """Refused where the TA wrote it, rather than inside a generator."""
    path = _config(tmp_path, {"names": {CHINESE_KEY: bad}})

    with pytest.raises(ValueError, match="ASCII"):
        config.load(path, project_root=tmp_path)


# --- the products use that name ---------------------------------------------


@pytest.mark.skipif(not CHINESE_PSD.is_file(), reason="corpus absent")
def test_the_package_name_comes_from_the_config(tmp_path):
    path = _config(tmp_path, {"names": {CHINESE_KEY: "WindowBuySpiritConfirm"}})

    result = build.build(CHINESE_PSD, project_root=REPO_ROOT, project_file=path)

    assert list(result.payload["screens"]) == ["WindowBuySpiritConfirm"]
    assert list(result.payload["packages"]) == ["WindowBuySpiritConfirm"]


@pytest.mark.skipif(not CHINESE_PSD.is_file(), reason="corpus absent")
def test_without_a_config_the_stem_is_used(tmp_path):
    result = build.build(CHINESE_PSD, project_root=REPO_ROOT)

    assert list(result.payload["screens"]) == ["提示-购买灵力-8w(1)"]


def test_an_safe_stem_needs_no_config():
    """The sample's own name is already usable, so nothing is reported."""
    result = build.build(DEMO_PSD, project_root=REPO_ROOT)

    assert list(result.payload["screens"]) == ["ugui-demo"]
    assert not [
        item for item in result.diagnostics.items if item.code == "NAME_NOT_IDENTIFIER"
    ]


# --- the report -------------------------------------------------------------


@pytest.mark.skipif(not CHINESE_PSD.is_file(), reason="corpus absent")
def test_a_stem_that_cannot_be_an_identifier_is_reported_with_both_names():
    """A reader has to be able to connect the two products' names for one document."""
    result = build.build(CHINESE_PSD, project_root=REPO_ROOT)
    reported = [
        item for item in result.diagnostics.items if item.code == "NAME_NOT_IDENTIFIER"
    ]

    assert len(reported) == 1
    item = reported[0]
    assert not item.blocking, "the products build and open either way"
    assert item.detail["stem"] == "提示-购买灵力-8w(1)"
    assert item.detail["package"] == "提示-购买灵力-8w(1)"
    # The Unity asset directory is keyed by the ASCII form; naming it is what lets
    # the two products' names be connected.
    assert doc_key_module.doc_key(CHINESE_PSD) in item.message
    # Both exits are stated, because "invalid name" alone leaves nobody knowing
    # what to change.
    assert "改 PSD 文件名" in item.message
    assert "names" in item.message


@pytest.mark.skipif(not CHINESE_PSD.is_file(), reason="corpus absent")
def test_a_configured_name_that_is_still_bad_is_reported_about_the_config(tmp_path):
    """The message has to name the thing the reader can edit."""
    path = _config(tmp_path, {"names": {CHINESE_KEY: "WindowBuySpiritConfirm"}})
    settings = config.load(path, project_root=tmp_path)
    # Bypass the config refusal to exercise the runtime report: a caller can hand
    # build() a mapping that never went through the file.
    diags = diagnostics.Diagnostics()

    from psd2ui.uiir import document as document_module

    document_module._report_naming(CHINESE_KEY, "提示-购买灵力-8w(1)", "also 中文", diags)

    item = diags.items[0]
    assert item.code == "NAME_NOT_IDENTIFIER"
    assert "ui_project.json" in item.message
    assert settings.names  # the config itself would have refused this value


def test_a_marker_document_is_not_told_its_packages_inherit_the_stem():
    """The message has to describe what actually happens to the package names.

    A document that declares packages with ``#screen`` / ``#lib`` takes its
    package names from those groups, so claiming the FGUI package inherits the
    file stem would send the artist to rename a file that is not the problem.
    """
    from psd2ui.uiir import document as document_module

    diags = diagnostics.Diagnostics()
    document_module._report_naming(
        "psd/商店", "商店", "商店", diags, declared=True
    )

    message = diags.items[0].message
    assert "FGUI 包名来自" in message
    assert "FGUI 包名沿用它" not in message
    assert "doc_key" in message


def test_a_document_without_markers_is_told_the_stem_names_its_package():
    """No markers means the stem really is the package name."""
    from psd2ui.uiir import document as document_module

    diags = diagnostics.Diagnostics()
    document_module._report_naming("psd/商店", "商店", "商店", diags)

    message = diags.items[0].message
    assert "FGUI 包名沿用它" in message
    assert "FGUI 包名来自" not in message


def test_the_report_is_repeatable():
    """Same input, same finding: no clock, no path, no ordering surprise."""
    first = build.build(CHINESE_PSD, project_root=REPO_ROOT).diagnostics.items
    second = build.build(CHINESE_PSD, project_root=REPO_ROOT).diagnostics.items

    naming = [
        (item.code, item.where, item.message)
        for item in first
        if item.code == "NAME_NOT_IDENTIFIER"
    ]
    assert naming == [
        (item.code, item.where, item.message)
        for item in second
        if item.code == "NAME_NOT_IDENTIFIER"
    ]


# --- what this slice does not do --------------------------------------------


def test_the_unity_asset_key_is_still_the_ascii_one():
    """Renaming it would rewrite every Unity GUID, which #3 just stabilised.

    The divergence is reported instead of removed: Unity keeps the ASCII key, FGUI
    takes the configured name, and the diagnostic names both so they can be
    connected.
    """
    assert doc_key_module.doc_key(CHINESE_PSD) == "doc-8ee725f1"


def test_nothing_is_transliterated():
    """An invented ASCII spelling would be a name nobody chose."""
    assert doc_key_module.doc_key("psd/风系养成排行榜.psd").startswith("doc-")
    assert "feng" not in doc_key_module.doc_key("psd/风系养成排行榜.psd").lower()
