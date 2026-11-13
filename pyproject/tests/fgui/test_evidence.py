"""T-02: the schema must be pinned to reproducible evidence (FRD AC-7, design D-1)."""

from __future__ import annotations

import plistlib
from pathlib import Path

from psd2ui.generate.fgui import schema


def test_every_declaration_records_a_source() -> None:
    assert schema.verify_declarations() == []


def test_evidence_files_exist_and_hashes_match() -> None:
    assert schema.verify_evidence() == []


def test_hash_check_rejects_a_tampered_digest() -> None:
    """Negative control: proves the hash gate actually bites."""
    original = schema.EVIDENCE[0]
    tampered = schema.Evidence(
        id=original.id,
        kind=original.kind,
        path=original.path,
        sha256="0" * 64,
        note=original.note,
    )
    violations = schema.verify_evidence((tampered,))
    assert len(violations) == 1
    assert "sha256" in violations[0]


def test_hash_check_rejects_a_missing_file() -> None:
    missing = schema.Evidence(
        id="absent", kind="test", path="/nonexistent/schema-evidence", sha256="0" * 64, note=""
    )
    violations = schema.verify_evidence((missing,))
    assert len(violations) == 1
    assert "missing evidence file" in violations[0]


def test_editor_version_matches_the_installed_bundle() -> None:
    plist = plistlib.loads(Path(schema.EDITOR_INFO_PLIST).read_bytes())
    assert plist["CFBundleShortVersionString"] == schema.EDITOR_VERSION


def test_editor_type_definitions_expose_the_project_model() -> None:
    """The editor's own type definitions must still name the package model."""
    text = Path(schema.EDITOR_TYPE_DEFINITIONS.path).read_text(encoding="utf-8", errors="replace")
    for symbol in ("FairyEditor.FProject", "FairyEditor.FPackage", "FairyEditor.FPackageItem"):
        assert symbol in text


def test_a_primary_source_pins_element_names() -> None:
    """Element and attribute names come from a project the editor itself wrote."""
    kinds = {item.kind for item in schema.EVIDENCE}
    assert "editor-generated-project" in kinds
    assert "editor-type-definitions" in kinds
