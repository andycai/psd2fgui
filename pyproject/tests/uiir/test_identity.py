"""Stable identity (plan v2 §8.3): uids, item ids and rename migration."""

from __future__ import annotations

from pathlib import Path

import pytest

from psd2ui.uiir import identity


def test_a_layer_uid_carries_the_document_key() -> None:
    """``layer_id`` is only unique inside one document, so the key is mandatory."""
    assert identity.layer_uid("art/screens/Shop", 123) == "art/screens/Shop:layer:123"


def test_a_component_uid_is_document_free() -> None:
    """Two screens linking one library file must agree on the component."""
    assert identity.component_uid("uuid-1") == "so:uuid-1"


def test_a_canvas_uid_cannot_collide_with_a_layer_uid() -> None:
    assert identity.canvas_uid("Shop") != identity.layer_uid("Shop", 0)


def test_doc_key_is_relative_and_suffix_free(tmp_path: Path) -> None:
    source = tmp_path / "art" / "screens" / "Shop.psd"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"")
    assert identity.doc_key(source, tmp_path) == "art/screens/Shop"


def test_a_document_outside_the_root_falls_back_to_its_name(tmp_path: Path) -> None:
    source = tmp_path / "elsewhere" / "Shop.psd"
    source.parent.mkdir()
    source.write_bytes(b"")
    assert identity.doc_key(source, tmp_path / "art") == "Shop"


def test_the_fallback_uid_is_structural() -> None:
    first = identity.fallback_uid("Shop", ["bg", "panel"], 2)
    second = identity.fallback_uid("Shop", ["bg", "panel"], 2)
    assert first == second
    assert first.startswith("Shop:path:")


def test_the_fallback_uid_shifts_when_a_sibling_is_inserted() -> None:
    """Documented limitation: the fallback is stable between builds, not edits."""
    before = identity.fallback_uid("Shop", ["bg"], 2)
    after = identity.fallback_uid("Shop", ["bg"], 3)
    assert before != after


def test_item_ids_are_unique_across_a_package() -> None:
    uids = [f"Shop:layer:{index}" for index in range(500)]
    assigned = identity.assign_item_ids("Shop", uids)
    assert len(set(assigned.values())) == len(uids)


def test_item_id_assignment_ignores_input_order() -> None:
    uids = [f"Shop:layer:{index}" for index in range(50)]
    assert identity.assign_item_ids("Shop", uids) == identity.assign_item_ids(
        "Shop", list(reversed(uids))
    )


def test_a_collision_is_resolved_by_rehashing_the_uid(monkeypatch) -> None:
    """A collision may not reuse another id's digits or widen the id."""
    real = identity.item_id
    seen: list[str] = []

    def collide_once(package: str, uid: str) -> str:
        seen.append(uid)
        if uid == "a":
            return "00000000"
        return "00000000" if uid == "b" else real(package, uid)

    monkeypatch.setattr(identity, "item_id", collide_once)
    assigned = identity.assign_item_ids("Shop", ["b", "a"])
    assert assigned["a"] == "00000000"
    assert assigned["b"] != "00000000"
    assert len({*assigned.values()}) == 2
    assert all(len(value) == identity._HASH_LENGTH for value in assigned.values())
    # The retry re-hashes the uid rather than continuing another id's tail.
    assert "b#1" in seen


def test_a_hash_that_never_separates_raises_instead_of_duplicating(monkeypatch) -> None:
    """Termination beats silently handing two identities the same id."""
    monkeypatch.setattr(identity, "item_id", lambda package, uid: "00000000")
    with pytest.raises(identity.ItemIdCollision):
        identity.assign_item_ids("Shop", ["a", "b"])


def test_no_assignment_collides_across_collision_groups(monkeypatch) -> None:
    """The fallback must not land on ids that other members legitimately hold."""
    real = identity.item_id
    monkeypatch.setattr(
        identity,
        "item_id",
        lambda package, uid: "00000000" if uid in {"a", "b"} else real(package, uid),
    )
    assigned = identity.assign_item_ids("Shop", ["a", "b", *[f"u{i}" for i in range(50)]])
    assert len(set(assigned.values())) == len(assigned)


def test_every_item_id_is_eight_digits() -> None:
    uids = [f"Shop:layer:{index}" for index in range(200)]
    assert all(len(value) == 8 for value in identity.assign_item_ids("Shop", uids).values())
    assert all(len(identity.item_id("Shop", uid)) == 8 for uid in uids)


def test_item_ids_differ_between_packages() -> None:
    assert identity.item_id("A", "Shop:layer:1") != identity.item_id("B", "Shop:layer:1")


def test_an_audit_separates_missing_from_duplicate() -> None:
    audit = identity.audit_layer_ids(
        [("a", 1), ("b", 2), ("c", 2), ("d", -1)]
    )
    assert audit.missing == 1
    assert list(audit.duplicates) == [2]
    assert audit.hit_rate == 0.75


def test_a_full_document_has_a_hundred_percent_hit_rate() -> None:
    audit = identity.audit_layer_ids([("a", 1), ("b", 2)])
    assert audit.hit_rate == 1.0
    assert audit.duplicates == {}


def test_a_rename_is_detected_by_content_hash() -> None:
    """The only broken promise of "rename is safe" is the file name itself."""
    keys = identity.DocKeys()
    keys.register("art/screens/Old", "art/screens/Old.psd", "hash-1", None)
    previous = keys.payload()

    renamed = identity.DocKeys()
    migrated = renamed.register("art/screens/New", "art/screens/New.psd", "hash-1", previous)
    assert migrated == "art/screens/Old"
    assert renamed.renames == [
        {
            "from": "art/screens/Old",
            "to": "art/screens/New",
            "sha256": "hash-1",
            "path": "art/screens/New.psd",
        }
    ]


def test_a_new_document_with_new_content_is_not_a_rename() -> None:
    keys = identity.DocKeys()
    keys.register("art/screens/Old", "art/screens/Old.psd", "hash-1", None)
    fresh = identity.DocKeys()
    assert fresh.register("art/screens/Other", "art/screens/Other.psd", "hash-2", keys.payload()) == (
        "art/screens/Other"
    )
    assert fresh.renames == []
