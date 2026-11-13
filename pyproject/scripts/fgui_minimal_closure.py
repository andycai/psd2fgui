#!/usr/bin/env python3
"""Build the minimal FairyGUI project used to confirm the schema (T-07, AC-6).

FairyGUI Editor cannot be driven unattended, so the schema is confirmed by a
human step.  This script writes the smallest project that still exercises the
whole description format in the shape the generator produces: one package, one
image resource marked as nine-slice, one main-screen component (the only
exported resource) whose displayList holds an inlined picture and a button
reference, and the button component itself.  It prints the absolute path of
every file it wrote.

Open the printed project and check that the editor reports neither a parse
failure nor a missing resource.  A zero exit status means the files were
written; it does not mean the editor confirmed anything.  That fact lives in
06-fgui/closure.json and is only set by a human.

The argument is the project directory.  When that directory already holds exactly
one project description, the sample is added to it as a second package, which is
the one-project-many-packages shape design D-2 prescribes; otherwise a fresh
minimal project is created.  Give a fresh directory to get a project that
contains nothing but the sample.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "pyproject" / "src"))

from psd2ui.generate.fgui import package, project, schema  # noqa: E402

#: Package name of the sample; the generator reports this path in closure.json.
PROJECT_NAME = package.SAMPLE_PACKAGE_NAME

#: Default output directory, relative to the repository root.
DEFAULT_TARGET = ".tmp/fgui-minimal"

# Labels the sample writes; the screen keeps the generator's own node-id scheme.
SCREEN_NODE = "screen"
SCREEN_NAME = "Screen"
IMAGE_NODE = "n000001"
IMAGE_NAME = "Bg"
BUTTON_NODE = "n000002"
BUTTON_NAME = "Button"
BUTTON_DISPLAY_ID = "n000003"
BUTTON_DISPLAY_NAME = "Icon"
RESOURCE_ID = "r000001"
IMAGE_SIZE = (120, 44)
SCREEN_SIZE = (240, 44)
#: Leaves a stretchable middle of 96x20, so the nine-slice path is exercised too.
BORDER = (12, 12, 12, 12)
IMAGE_RGBA = (255, 176, 64, 255)


def _png(width: int, height: int, rgba: tuple[int, int, int, int]) -> bytes:
    """A minimal deterministic PNG; no timestamps or ancillary chunks."""
    rows = b"".join(b"\x00" + bytes(rgba) * width for _ in range(height))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def project_name(target: Path) -> str:
    """Reuse the project already in *target*, or name a fresh sample project.

    Adding the sample as a second package keeps one directory to one project, so
    pointing this script at the generated project directory does not leave two
    project descriptions side by side.
    """
    existing = sorted(target.glob("*" + schema.SCHEMA.project_file_suffix))
    if len(existing) == 1:
        return existing[0].stem
    return PROJECT_NAME


def build(target: Path) -> list[Path]:
    """Write the minimal project into *target* and return every file written."""
    fairy = project.ensure_project(target, project_name(target))
    screen = package.ComponentSpec(
        node_id=SCREEN_NODE,
        node_type="container",
        size=SCREEN_SIZE,
        children=(
            package.ChildInstance(
                node_id=IMAGE_NODE, name=IMAGE_NAME, xy=(0, 0), size=IMAGE_SIZE
            ),
            package.ChildInstance(
                node_id=BUTTON_NODE, name=BUTTON_NAME, xy=(120, 0), size=IMAGE_SIZE
            ),
        ),
        exported=True,
        # The sample is an interface package: its entry point is written at the
        # package root, not under components/.
        at_root=True,
        name=SCREEN_NAME,
        inline=(
            package.InlineDisplay(
                node_id=IMAGE_NODE,
                element=package.image_display(
                    IMAGE_NODE, IMAGE_NAME, (0, 0), IMAGE_SIZE, RESOURCE_ID
                ),
            ),
        ),
    )
    button = package.ComponentSpec(
        node_id=BUTTON_NODE,
        node_type="button",
        size=IMAGE_SIZE,
        name=BUTTON_NAME,
    )
    resources = [package.ResourceSpec(RESOURCE_ID, IMAGE_SIZE, BORDER)]
    displays = {
        BUTTON_NODE: package.image_display(
            BUTTON_DISPLAY_ID, BUTTON_DISPLAY_NAME, (0, 0), IMAGE_SIZE, RESOURCE_ID
        )
    }
    images = {RESOURCE_ID: _png(IMAGE_SIZE[0], IMAGE_SIZE[1], IMAGE_RGBA)}
    written = package.write_package(
        fairy.package_dir(PROJECT_NAME), PROJECT_NAME, [screen, button], resources, images, displays
    )  # the package keeps its own name; only the owning project may be reused
    written.extend([fairy.description_file, *sorted(fairy.settings_dir.glob("*.json"))])
    return sorted(set(written))


def main(argv: list[str]) -> int:
    if len(argv) > 2:
        print("usage: fgui_minimal_closure.py [output-dir]", file=sys.stderr)
        return 2
    target = Path(argv[1]) if len(argv) == 2 else REPO_ROOT / DEFAULT_TARGET
    target = target.resolve()

    written = build(target)
    print("FairyGUI editor", schema.EDITOR_VERSION, "minimal closure project")
    print("schema evidence:")
    for item in schema.EVIDENCE:
        print("  " + item.id + "  " + item.sha256 + "  " + item.path)
    print(str(len(written)) + " files written:")
    for path in written:
        print("  " + str(path))
    print("open the project above in FairyGUI Editor and confirm that no parse")
    print("failure or missing resource is reported, then set verified in")
    print("artifacts/ugui-demo/06-fgui/closure.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
