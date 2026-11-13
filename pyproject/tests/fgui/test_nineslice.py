"""T-07: nine-slice marking and byte-identical images (FRD REQ-4, AC-4)."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET

from psd2ui.manifest import sha256_file

SOURCE_DIR = "psd2ui-assets"

#: slice.json writes the border insets in this order.
BORDER_ORDER = ("left", "bottom", "right", "top")


def _package_images(generated) -> dict[str, ET.Element]:
    package = generated["project"] / "assets" / "ugui-demo" / "package.xml"
    root = ET.fromstring(package.read_text(encoding="utf-8"))
    return {image.get("id"): image for image in root.find("resources").findall("image")}


def test_package_images_are_byte_identical_to_the_source_images(generated, slice_record) -> None:
    source = generated["out"] / "03-assets"
    package_dir = generated["project"] / "assets" / "ugui-demo"
    for resource_id, record in slice_record["resources"].items():
        copied = package_dir / "images" / f"{resource_id}.png"
        assert copied.is_file(), resource_id
        assert hashlib.sha256(copied.read_bytes()).hexdigest() == sha256_file(
            source / record["file"]
        ), resource_id


def test_stretchable_resources_are_marked_nine_slice(generated, slice_record) -> None:
    stretchable = [rid for rid, record in slice_record["resources"].items() if record["stretchable"]]
    assert stretchable, "the sample must contain at least one stretchable resource"
    images = _package_images(generated)
    for resource_id in stretchable:
        assert images[resource_id].get("scale") == "9grid", resource_id


def test_nine_slice_values_match_the_resource_border(generated, slice_record) -> None:
    images = _package_images(generated)
    for resource_id, record in slice_record["resources"].items():
        border = record["border"]
        if not record["stretchable"] or border is None:
            continue
        width, height = record["size"]
        left, bottom, right, top = border
        expected = f"{left},{top},{width - left - right},{height - top - bottom}"
        assert images[resource_id].get("scale9grid") == expected, resource_id


def test_non_stretchable_resources_are_not_marked(generated, slice_record) -> None:
    images = _package_images(generated)
    for resource_id, record in slice_record["resources"].items():
        if record["stretchable"]:
            continue
        assert images[resource_id].get("scale") is None, resource_id
        assert images[resource_id].get("scale9grid") is None, resource_id


def test_report_lists_nine_slice_in_the_source_order(generated, slice_record) -> None:
    report = generated["report"]
    assert report["nine_slice_order"] == list(BORDER_ORDER)
    reported = {entry["resource"]: entry for entry in report["resources"]}
    assert set(reported) == set(slice_record["resources"])
    for resource_id, record in slice_record["resources"].items():
        assert reported[resource_id]["nine_slice"] == record["border"], resource_id
