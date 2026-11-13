"""The per-document folder name shared by the three targets (batch groundwork).

One build writes into three destinations that every document shares: the HTML
dist, the Unity project's asset folder and the FairyGUI project's package
folder.  Before this existed, the Unity stage defaulted its folder to ``demo``,
so building a second document silently replaced the first document's prefabs and
scene -- measured by building two real screens in a row.
"""

from __future__ import annotations

import pytest

from psd2ui import doc_key


def test_an_ascii_name_is_used_unchanged():
    assert doc_key.doc_key("psd/WindowDungeonEntry.psd") == "WindowDungeonEntry"


def test_a_name_with_underscores_and_digits_is_segment_safe():
    assert doc_key.doc_key("psd/UI_Common_v2.psd") == "UI_Common_v2"


def test_the_extension_is_dropped_and_only_the_stem_matters():
    assert doc_key.doc_key("psd/WindowBag.psd") == "WindowBag"
    assert doc_key.doc_key("elsewhere/deeper/WindowBag.psd") == "WindowBag"


def test_a_name_that_is_not_segment_safe_becomes_a_deterministic_key():
    first = doc_key.doc_key("psd/提示-购买灵力-8w(1).psd")
    second = doc_key.doc_key("elsewhere/提示-购买灵力-8w(1).psd")

    assert first == second, "the key must not depend on the directory"
    assert doc_key.is_segment_safe(first)
    assert first.startswith(doc_key.DERIVED_PREFIX)


def test_two_different_unsafe_names_do_not_collide():
    keys = {
        doc_key.doc_key("psd/提示-购买灵力-8w(1).psd"),
        doc_key.doc_key("psd/风系养成排行榜.psd"),
        doc_key.doc_key("psd/副本入口1.psd"),
    }

    assert len(keys) == 3


def test_a_derived_key_cannot_collide_with_a_document_named_doc():
    """The prefix is why: ``doc`` stays ``doc``, a derived key is ``doc-…``."""
    assert doc_key.doc_key("psd/doc.psd") == "doc"
    assert doc_key.doc_key("psd/提示.psd").startswith("doc-")


def test_nothing_is_ever_a_path_or_a_parent_reference():
    for name in ("psd/..psd", "psd/.hidden.psd", "psd/a b.psd", "psd/a/b.psd", ".."):
        key = doc_key.doc_key(name)
        assert key not in {".", ".."}
        assert "/" not in key and "\\" not in key
        assert not key.startswith(".")


def test_a_path_without_a_file_name_is_refused():
    for path in (".", "/"):
        with pytest.raises(ValueError, match="file name"):
            doc_key.doc_key(path)
