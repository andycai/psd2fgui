"""7a: the UI IR's asset slice.

The IR described screens and components but carried no pictures, so nothing
downstream could have drawn it.  These tests pin the two properties that make the
slice usable rather than merely present:

* it agrees with the legacy asset stage about *identity* -- two PNGs that are the
  same picture merge into one resource -- because two merge rules for one library
  would let the two products disagree about what a resource is;
* the files it writes are the files it names, and the same document slices to the
  same bytes twice.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from psd2ui.uiir import assets, build

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"
DEMO_ASSETS = REPO_ROOT / "artifacts" / "ugui-demo" / "03-assets" / "slice.json"


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# --- parity with the legacy asset stage --------------------------------------


@pytest.mark.skipif(not DEMO_ASSETS.is_file(), reason="committed legacy artifacts are absent")
def test_the_slice_agrees_with_the_legacy_stage_about_identity(tmp_path):
    """Same pictures, same merges: 22 sources become 20 resources, as before.

    The count is the assertion rather than the ids, because ids are numbered by
    discovery order and that numbering is a separate change (#3).  What must not
    drift is which pictures count as one.
    """
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]
    payload = assets.slice_document(document, tmp_path)
    legacy = _read(DEMO_ASSETS)

    assert len(payload["resources"]) == len(legacy["resources"])
    assert len(payload["usages"]) == len(legacy["usages"])
    assert payload["stats"] == {
        "nodes_considered": legacy["resources"] and 22,
        "resources_exported": len(legacy["resources"]),
        "merged": 22 - len(legacy["resources"]),
    }
    # The same pictures, named by the same files: a resource record names its PNG
    # relative to the run directory, and both runs use the same directory name.
    assert {record["file"] for record in payload["resources"].values()} == {
        record["file"] for record in legacy["resources"].values()
    }


def test_the_slice_records_the_nine_slice_verdict_per_resource(tmp_path):
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]

    payload = assets.slice_document(document, tmp_path)

    stretchable = [
        record for record in payload["resources"].values() if record["stretchable"]
    ]
    assert stretchable, "the sample carries stretchable resources"
    for record in stretchable:
        assert record["border"] is not None
        assert record["confidence"] is not None
    for record in payload["resources"].values():
        if not record["stretchable"]:
            # A refusal states why, so a reader can tell "not measured" from
            # "measured and refused".
            assert record["stretch_fallback_reason"] in assets.export.nineslice.REASONS


# --- the files and the records agree ----------------------------------------


def test_every_named_resource_is_a_file_that_exists(tmp_path):
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]

    payload = assets.slice_document(document, tmp_path)

    for resource_id, record in payload["resources"].items():
        path = tmp_path / record["file"]
        assert path.is_file(), f"{resource_id}: {record['file']} was not written"
        assert path.stat().st_size > 0


def test_the_slice_declares_the_directory_it_wrote_into(tmp_path):
    """The declaration is taken from the writer, so the two cannot disagree."""
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]

    payload = assets.slice_document(document, tmp_path)

    assert payload["directory"] == assets.ASSET_DIRNAME
    assert (tmp_path / assets.ASSET_DIRNAME).is_dir()
    for record in payload["resources"].values():
        assert record["file"].startswith(assets.ASSET_DIRNAME + "/")


def test_a_second_slice_of_the_same_document_is_byte_identical(tmp_path):
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]
    first = tmp_path / "first"
    second = tmp_path / "second"

    one = assets.slice_document(document, first)
    two = assets.slice_document(document, second)

    assert json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)
    for name in sorted(p.name for p in (first / assets.ASSET_DIRNAME).iterdir()):
        assert (first / assets.ASSET_DIRNAME / name).read_bytes() == (
            second / assets.ASSET_DIRNAME / name
        ).read_bytes(), name


def test_a_stale_picture_from_an_earlier_run_is_removed(tmp_path):
    """A resource that no longer exists must not survive and be referenced by nothing."""
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]
    directory = tmp_path / assets.ASSET_DIRNAME
    directory.mkdir(parents=True)
    stale = directory / "r999999.png"
    stale.write_bytes(b"old")

    payload = assets.slice_document(document, tmp_path)

    assert not stale.exists()
    assert payload["resources"]


# --- the join a generator needs ---------------------------------------------


def test_every_usage_names_a_resource_the_slice_exported(tmp_path):
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]

    payload = assets.slice_document(document, tmp_path)

    for usage in payload["usages"]:
        assert usage["resource"] in payload["resources"], usage
        assert usage["stretch_mode"] in {
            assets.dedup.NINE_SLICE_MODE,
            assets.dedup.SIMPLE_MODE,
        }


def test_the_node_to_resource_join_has_one_answer_per_node(tmp_path):
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]
    payload = assets.slice_document(document, tmp_path)

    joined = assets.resources_by_node(payload)

    assert len(joined) == len(payload["usages"])
    assert set(joined) == {usage["node"] for usage in payload["usages"]}


def test_a_node_without_a_picture_is_reported_by_name(tmp_path):
    """The argument is a node uid, not a resource id -- the two look alike.

    Passing resource ids here would ask whether the *resources* have pictures,
    which is a different question and answers yes for all of them.
    """
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]
    payload = assets.slice_document(document, tmp_path)
    with_picture = sorted(assets.resources_by_node(payload))

    missing = assets.missing_pictures(payload, ["not-a-node", *with_picture])

    assert missing == ["not-a-node"]


# --- fonts travel with the pictures -----------------------------------------


def test_the_slice_records_every_font_family_the_text_asks_for(tmp_path):
    """A generator cannot know whether this machine has the family."""
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]

    payload = assets.slice_document(document, tmp_path)

    assert payload["fonts"], "the sample has text layers"
    for family, record in payload["fonts"].items():
        assert family
        assert record["source"] in {"asset", "system", "fallback"}
        assert record["font"]
        if record["source"] == "fallback":
            # A substitution must say what was asked for, so it can be reported.
            assert record["requested"] == family
        else:
            assert "requested" not in record


# --- what the slice refuses --------------------------------------------------


def test_a_document_without_a_psd_handle_is_refused():
    document = type("Doc", (), {"doc_key": "d", "psd": None})()

    with pytest.raises(ValueError, match="psd-tools handle"):
        assets.color_mode_of(document)


def test_only_screen_content_and_only_pixels_are_sliced(tmp_path):
    """A group or a text layer is structure the IR already describes."""
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]
    payload = assets.slice_document(document, tmp_path)
    kinds = {
        node.uid: node.kind
        for node in document.nodes.values()
        if node.uid in assets.resources_by_node(payload)
    }

    assert kinds, "something was sliced"
    # The property: only layer kinds that can become a picture are sliced.  A
    # group or a text layer is structure the IR already describes; a shape is a
    # picture (it stores geometry, not pixels, and renders through the composite).
    assert set(kinds.values()) <= assets.PICTURE_KINDS
    assert "group" not in set(kinds.values())
    assert "text" not in set(kinds.values())
