"""The `reverse` command: what a caller can ask for, and what it gets back.

Each test names one promise the command line makes, because the failure modes are
not interchangeable: a wrong selection silently restores the wrong screen, a
collision silently overwrites a product, and a wrong exit code lets a broken run
look like a good one to a script.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from psd2ui import cli
from psd2ui.commands import reverse
from psd2ui.fgui_read import read_project
from psd2ui.generate.fgui import schema

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCT = REPO_ROOT / "fguiproject"
SOURCE_DESIGN = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"


@pytest.fixture(scope="module")
def restored(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("restore")
    code = reverse.run_reverse(
        project=PRODUCT, out_dir=out, screens=("ugui-demo/ugui-demo.xml",)
    )
    assert code == 0
    return out / reverse.STAGE


def test_the_command_is_discoverable() -> None:
    """`cli.py` finds it without being edited, which is the framework's contract."""
    parser = cli.build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["reverse", "--help"])


def test_a_run_needs_a_selection(tmp_path: Path) -> None:
    code = cli.main(["reverse", str(PRODUCT), "--out", str(tmp_path)])
    assert code == reverse.EXIT_USAGE


def test_an_unknown_component_is_refused_by_name(tmp_path: Path) -> None:
    code = cli.main(
        ["reverse", str(PRODUCT), "--out", str(tmp_path), "--screen", "Missing.xml"]
    )
    assert code == reverse.EXIT_FAILED


def test_a_product_is_written_under_its_package(restored: Path) -> None:
    """The package directory is part of the path, not decoration.

    This project holds two ``Screen.xml`` of different sizes; a flat layout let
    one product overwrite the other, which loses a whole screen without a word.
    """
    assert (restored / "ugui-demo" / "ugui-demo.psd").is_file()
    size = _size(restored / "ugui-demo" / "ugui-demo.psd")
    assert size == (750, 1334)


def test_every_package_gets_its_own_product(tmp_path: Path) -> None:
    code = reverse.run_reverse(project=PRODUCT, out_dir=tmp_path, every=True)
    stage = tmp_path / reverse.STAGE
    products = sorted(stage.rglob("*.psd"))
    # Every package produces exactly one product; the count is derived from
    # the project rather than restated, so adding a package cannot leave this
    # check asserting a stale number.
    packages = read_project(PRODUCT).project.packages
    assert len(products) == sum(len(p.components) for p in packages)
    assert len({product.name for product in products}) < len(products), (
        "the fixture is only meaningful while two packages share a name"
    )
    assert _size(stage / "Popup" / "Screen.psd") == (640, 400)
    # This project's only holes are loaders with no url, which the editor fills
    # at run time: nothing is lost by drawing nothing, so the run is a success
    # and the placeholders are still counted in the report.
    assert code == reverse.EXIT_OK
    payload = json.loads((stage / "report.json").read_text(encoding="utf-8"))
    assert payload["restored"] == len(products)
    assert payload["incomplete"] == []
    assert any(
        component["plan"]["placeholders"] for component in payload["components"]
    ), "a runtime-filled loader must be counted, not swallowed"


def test_the_report_states_the_run(restored: Path) -> None:
    payload = json.loads((restored / "report.json").read_text(encoding="utf-8"))
    assert payload["restored"] == 1
    assert payload["incomplete"] == []
    component = payload["components"][0]
    assert component["component"] == "ugui-demo.xml"
    assert component["plan"]["undrawn"] == {}
    assert component["problems"] == []
    assert component["written"]["layers"] > 0


def test_two_runs_write_the_same_report(tmp_path: Path) -> None:
    """A report that changes between runs cannot be diffed."""
    first = tmp_path / "one"
    second = tmp_path / "two"
    for out in (first, second):
        assert reverse.run_reverse(
            project=PRODUCT, out_dir=out, screens=("ugui-demo/ugui-demo.xml",)
        ) == 0
    left = (first / reverse.STAGE / "report.json").read_bytes()
    right = (second / reverse.STAGE / "report.json").read_bytes()
    assert left == right


def test_check_reports_no_problem_on_a_fresh_product(tmp_path: Path) -> None:
    code = reverse.run_reverse(
        project=PRODUCT, out_dir=tmp_path, screens=("ugui-demo/ugui-demo.xml",), verify=True
    )
    assert code == 0
    payload = json.loads((tmp_path / reverse.STAGE / "report.json").read_text("utf-8"))
    assert payload["components"][0]["problems"] == []


def test_a_comparison_masks_the_text_and_leaves_no_residue(tmp_path: Path) -> None:
    """The demo design is the reference for the demo screen.

    Text is masked because the design's font is not installed on this machine; the
    rest of the screen must match, so the residue is demanded to be zero.
    """
    reference = tmp_path / "reference" / "ugui-demo"
    reference.mkdir(parents=True)
    (reference / "ugui-demo.psd").write_bytes(SOURCE_DESIGN.read_bytes())

    code = reverse.run_reverse(
        project=PRODUCT,
        out_dir=tmp_path / "out",
        screens=("ugui-demo/ugui-demo.xml",),
        reference=tmp_path / "reference",
    )
    assert code == 0
    payload = json.loads(
        (tmp_path / "out" / reverse.STAGE / "report.json").read_text("utf-8")
    )
    pixels = payload["components"][0]["pixels"]
    assert pixels is not None
    assert pixels["residue"] == 0
    assert pixels["explained"]["text"] > 0


def test_a_missing_reference_is_not_a_comparison(tmp_path: Path) -> None:
    """A reference directory without this component states nothing, and says so."""
    empty = tmp_path / "reference"
    empty.mkdir()
    code = reverse.run_reverse(
        project=PRODUCT,
        out_dir=tmp_path / "out",
        screens=("ugui-demo/ugui-demo.xml",),
        reference=empty,
    )
    assert code == 0
    payload = json.loads(
        (tmp_path / "out" / reverse.STAGE / "report.json").read_text("utf-8")
    )
    assert payload["components"][0]["pixels"] is None


def test_a_qualified_name_selects_exactly_one_package(tmp_path: Path) -> None:
    code = reverse.run_reverse(
        project=PRODUCT, out_dir=tmp_path, screens=("Popup/Screen.xml",)
    )
    assert code == 0
    products = sorted((tmp_path / reverse.STAGE).rglob("*.psd"))
    assert [product.parent.name for product in products] == ["Popup"]


def test_text_layers_are_only_asked_for_when_the_editor_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run must fail before writing anything, not halfway through."""
    import psd2ui.fgui_read.photocraft_write as writer

    monkeypatch.setattr(writer, "available", lambda: False)
    code = cli.main(
        [
            "reverse",
            str(PRODUCT),
            "--out",
            str(tmp_path),
            "--screen",
            "ugui-demo/ugui-demo.xml",
            "--text-layers",
        ]
    )
    assert code == reverse.EXIT_FAILED
    stage = tmp_path / reverse.STAGE
    assert not stage.exists() or not list(stage.rglob("*.psd"))


def _size(path: Path) -> tuple[int, int]:
    from psd_tools import PSDImage

    return PSDImage.open(path).size


def test_a_screen_with_lists_is_restored_and_reported_incomplete(tmp_path: Path) -> None:
    """The official sample project, one real screen.

    ``Basics/Main.xml`` holds an editor ``<group>``, which draws no art of its
    own and is still not reproduced.  The product is written -- a screen with a
    hole is worth more than no screen -- but the run must say so, and the exit
    code must not claim success.
    """
    recorded = Path(schema.SAMPLE_PROJECT_ROOT)
    code = reverse.run_reverse(
        project=recorded, out_dir=tmp_path, screens=("Basics/Main.xml",)
    )
    assert code == reverse.EXIT_FAILED

    product = tmp_path / reverse.STAGE / "Basics" / "Main.psd"
    assert product.is_file()
    assert _size(product) == (1136, 640)

    payload = json.loads(
        (tmp_path / reverse.STAGE / "report.json").read_text(encoding="utf-8")
    )
    assert payload["incomplete"] == ["Basics/Main.xml"]
    component = payload["components"][0]
    assert component["plan"]["undrawn"], "the gap has to be named, not counted only"
    # The lists and the runtime-filled loaders are now drawn or accounted for as
    # placeholders; what is left is the group element.
    assert "list" not in component["plan"]["undrawn"]
    assert component["plan"]["placeholders"]["loader"] > 0
