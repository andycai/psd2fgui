"""Link resolution, cycle/depth guards and component ownership (plan v2 §6)."""

from __future__ import annotations

import contextlib
import hashlib
import io
from pathlib import Path
from types import SimpleNamespace

from psd2ui.uiir import build, config, diagnostics, smartobjects

from .conftest import REPO_ROOT


class _Desc:
    """Minimal stand-in for psd-tools' descriptor block."""

    def __init__(self, values: dict[bytes, str]) -> None:
        self._values = values

    def __getitem__(self, key: bytes) -> SimpleNamespace:
        return SimpleNamespace(value=self._values[key])


class FakeSo:
    def __init__(
        self,
        unique_id: str,
        kind: str,
        *,
        data: bytes = b"",
        rel_path: str = "",
        present: bool = True,
    ) -> None:
        self.unique_id = unique_id
        self.kind = kind
        self.filename = "source.psb"
        self._data = SimpleNamespace(
            filetype=b"8bpb",
            data=data,
            linked_file=_Desc({b"relPath": rel_path, b"fullPath": ""}),
        )
        self._present = present
        self._data.data = data

    @property
    def data(self) -> bytes:
        return self._data.data

    @contextlib.contextmanager
    def open(self, external_dir=None, *, trust_full_path: bool = False):
        if self.kind == "data":
            yield io.BytesIO(self._data.data)
            return
        if not self._present:
            raise FileNotFoundError("Smart object file not found")
        yield io.BytesIO(b"linked")


class FakeLayer:
    def __init__(self, so: FakeSo) -> None:
        self.smart_object = so


def ref(layer: FakeSo, *, tmp_path: Path, **overrides):
    diags = diagnostics.Diagnostics()
    kwargs = {
        "source_dir": tmp_path,
        "project_root": tmp_path,
        "depth": 0,
        "diags": diags,
        "where": "doc:layer:1",
    }
    kwargs.update(overrides)
    return smartobjects.read_smart_object(FakeLayer(layer), **kwargs), diags


def test_an_embedded_object_is_hashed_from_its_bytes(tmp_path: Path) -> None:
    result, diags = ref(FakeSo("u1", "data", data=b"abc"), tmp_path=tmp_path)
    assert result is not None
    assert result.kind == smartobjects.EMBEDDED
    assert result.content_hash == hashlib.sha256(b"abc").hexdigest()
    assert list(diags) == []


def test_an_alias_is_an_error_not_a_picture(tmp_path: Path) -> None:
    result, diags = ref(FakeSo("u1", "alias"), tmp_path=tmp_path)
    assert result is not None
    assert result.kind == smartobjects.UNREADABLE
    assert [item.code for item in diags] == ["SO_UNREADABLE"]


def test_depth_beyond_three_is_blocked(tmp_path: Path) -> None:
    result, diags = ref(FakeSo("u1", "data", data=b"abc"), tmp_path=tmp_path, depth=4)
    assert result is not None
    assert [item.code for item in diags] == ["LINK_DEPTH"]


def test_depth_three_is_still_allowed(tmp_path: Path) -> None:
    result, diags = ref(FakeSo("u1", "data", data=b"abc"), tmp_path=tmp_path, depth=3)
    assert result is not None
    assert list(diags) == []


def test_a_relative_path_may_leave_the_project(tmp_path: Path) -> None:
    """The old library-root scope is gone: a link may point anywhere readable."""
    source = FakeSo("u1", "external", rel_path="../outside.psb")
    result, diags = ref(source, tmp_path=tmp_path)
    assert result is not None
    assert result.kind == smartobjects.EXTERNAL
    assert list(diags) == []


def test_a_missing_source_lists_the_attempted_path(tmp_path: Path) -> None:
    """The report stays portable: a relative path, never the absolute root."""
    source = FakeSo("u1", "external", rel_path="Common/Btn.psb", present=False)
    result, diags = ref(source, tmp_path=tmp_path)
    assert result is not None
    assert [item.code for item in diags] == ["LINK_MISSING"]
    assert diags.items[0].detail["attempted"] == ["Common/Btn.psb"]


def test_a_relative_path_resolves_against_the_document(tmp_path: Path) -> None:
    document = tmp_path / "art" / "screens"
    document.mkdir(parents=True)
    source = FakeSo("u1", "external", rel_path="../library/Btn.psb")
    result, diags = ref(source, tmp_path=tmp_path, source_dir=document)
    assert result is not None
    assert result.kind == smartobjects.EXTERNAL
    assert result.source_path == "art/library/Btn.psb"
    assert list(diags) == []


def definition(uid: str, doc: str, *, content: str = "h", source: str = "") -> smartobjects.Definition:
    return smartobjects.Definition(
        uid=uid,
        doc_key=doc,
        layer_uid=f"{doc}:layer:1",
        content_hash=content,
        kind="data",
        filetype="png",
        source_path=source,
    )


def test_a_library_definition_wins_over_a_smaller_document_key() -> None:
    owners, _ = smartobjects.owner_of(
        [
            definition("so:u", "a/Shop", source="art/library/Common/Btn.psb"),
            definition("so:u", "zz/Library"),
        ],
        library_packages={"so:u": "Common"},
        explicit={},
    )
    assert owners["so:u"] == "Common"


def test_an_explicit_owner_beats_the_document_order() -> None:
    owners, _ = smartobjects.owner_of(
        [definition("so:u", "a/Shop"), definition("so:u", "b/Bag")],
        library_packages={},
        explicit={"so:u": "b/Bag"},
    )
    assert owners["so:u"] == "b/Bag"


def test_the_smallest_document_key_is_the_default_owner() -> None:
    owners, _ = smartobjects.owner_of(
        [definition("so:u", "b/Bag"), definition("so:u", "a/Shop")],
        library_packages={},
        explicit={},
    )
    assert owners["so:u"] == "a/Shop"


def test_same_uid_different_bytes_is_a_conflict() -> None:
    conflicts = smartobjects.conflicts(
        [definition("so:u", "a/Shop", content="one"), definition("so:u", "b/Bag", content="two")]
    )
    assert list(conflicts) == ["so:u"]
    message = smartobjects.format_conflict(conflicts["so:u"])
    assert "owners" in message and "通过拷贝新建" in message


def test_same_uid_same_bytes_is_not_a_conflict() -> None:
    assert (
        smartobjects.conflicts(
            [definition("so:u", "a/Shop"), definition("so:u", "b/Bag")]
        )
        == {}
    )


def real_document(psd_path: Path):
    return build.read_document(
        psd_path,
        project_root=REPO_ROOT,
        settings=config.ProjectConfig(root=REPO_ROOT),
        diags=diagnostics.Diagnostics(),
        depth=0,
    )


def _scan(document) -> diagnostics.Diagnostics:
    diags = diagnostics.Diagnostics()
    build.scan_links(
        document,
        project_root=REPO_ROOT,
        settings=config.ProjectConfig(root=REPO_ROOT),
        diags=diags,
    )
    return diags


def _external(uid: str, source: str, *, depth: int = 0) -> smartobjects.SmartObjectRef:
    return smartobjects.SmartObjectRef(
        uid=uid,
        unique_id=uid,
        kind=smartobjects.EXTERNAL,
        source_path=source,
        depth=depth,
    )


def test_a_missing_linked_document_blocks_the_scan(demo_psd: Path) -> None:
    document = real_document(demo_psd)
    document.links.append(_external("so:missing", "art/library/Common/Gone.psb"))
    assert [item.code for item in _scan(document)] == ["LINK_MISSING"]


def test_a_link_to_the_document_itself_is_a_cycle(demo_psd: Path) -> None:
    document = real_document(demo_psd)
    document.links.append(_external("so:self", "art/screens/ugui-demo.psd"))
    assert [item.code for item in _scan(document)] == ["LINK_CYCLE"]


def test_a_link_beyond_the_depth_limit_is_refused(demo_psd: Path) -> None:
    document = real_document(demo_psd)
    document.links.append(
        _external("so:deep", "art/library/Common/Deep.psb", depth=smartobjects.MAX_DEPTH)
    )
    assert [item.code for item in _scan(document)] == ["LINK_DEPTH"]


def test_two_documents_defining_one_uid_conflict(tmp_path: Path) -> None:
    definition = smartobjects.Definition(
        uid="so:u",
        doc_key="a/Shop",
        layer_uid="a/Shop:layer:1",
        content_hash="one",
        kind="data",
        filetype="png",
    )
    other = smartobjects.Definition(
        uid="so:u",
        doc_key="b/Bag",
        layer_uid="b/Bag:layer:1",
        content_hash="two",
        kind="data",
        filetype="png",
    )
    documents = [
        SimpleNamespace(
            doc_key="a/Shop",
            source="a/Shop.psd",
            definitions=[definition],
            nodes={},
            screens=[],
            path=tmp_path / "a.psd",
        ),
        SimpleNamespace(
            doc_key="b/Bag",
            source="b/Bag.psd",
            definitions=[other],
            nodes={},
            screens=[],
            path=tmp_path / "b.psd",
        ),
    ]
    diags = diagnostics.Diagnostics()
    build.ownership(documents, config.ProjectConfig(root=tmp_path), diags)
    assert [item.code for item in diags] == ["SO_OWNER_CONFLICT"]
