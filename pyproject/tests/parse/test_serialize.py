"""Determinism guarantees of the shared JSON writer (design D-3, plan T-02)."""

from __future__ import annotations

from psd2ui.ir import serialize


def test_repeated_writes_of_the_same_structure_are_byte_identical(tmp_path):
    payload = {
        "schema": "psd2ui.demo/1",
        "nodes": [
            {"id": "n000002", "bbox": [1, 2, 3, 4], "opacity": 255},
            {"id": "n000000", "bbox": [0, 0, 750, 1334], "opacity": 128},
            {"id": "n000001", "bbox": [612, 604, 743, 735], "opacity": 255},
        ],
        "name": "渐变图层",
    }
    path = tmp_path / "layers.json"

    serialize.dump_json(payload, path)
    first = path.read_bytes()
    serialize.dump_json(payload, path)

    assert path.read_bytes() == first


def test_dict_key_insertion_order_does_not_change_the_bytes(tmp_path):
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"

    serialize.dump_json({"b": 1, "a": 2}, first)
    serialize.dump_json({"a": 2, "b": 1}, second)

    assert first.read_bytes() == second.read_bytes()


def test_floating_point_tail_is_normalised_to_four_decimals(tmp_path):
    path = tmp_path / "f.json"

    serialize.dump_json({"sum": 0.1 + 0.2, "scaled": 0.75292999}, path)

    raw = path.read_text(encoding="utf-8")
    assert '"sum": 0.3' in raw
    assert '"scaled": 0.7529' in raw


def test_output_uses_sorted_keys_indent_two_utf8_and_trailing_newline(tmp_path):
    path = tmp_path / "s.json"

    serialize.dump_json({"z": 1, "a": {"nested": "中文"}}, path)

    raw = path.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    assert raw.startswith("{\n  \"a\": {\n")
    assert "中文" in raw
    assert raw.index('"a"') < raw.index('"z"')


def test_stable_order_is_explicit_and_total():
    assert serialize.stable_order(["n000010", "n000002", "n000001"]) == [
        "n000001",
        "n000002",
        "n000010",
    ]
