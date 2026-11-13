"""Project skeleton: the project description and the editor settings (T-05).

Design D-2 fixes the layout as one project that holds one package per PSD.  The
project description and the settings are written on every run with fixed content,
so a repeated run reproduces the project directory byte for byte (contract 4).
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from psd2ui.generate.fgui import schema, xmlwrite
from psd2ui.ir import serialize

#: Fallback design resolution for callers that have no document to read one
#: from -- the editor closure sample is the only one.  A generated project takes
#: its resolution from the component-tree canvas (see :mod:`psd2ui.ir.canvas`),
#: so a 720x1440 screen is never scaled against these numbers.
DESIGN_WIDTH = 750
DESIGN_HEIGHT = 1334

#: The one project file every run writes.  Art asked for a fixed name because a
#: FairyGUI project is opened by double-clicking this file, and a name that
#: follows the source PSD means the shortcut moves on every export.  The id
#: below is derived from it, so the bytes stay reproducible.
PROJECT_NAME = "game"

#: Identifier lengths taken from the recorded editor-generated project.
PROJECT_ID_LENGTH = 32
PACKAGE_ID_LENGTH = 8

#: The editor settings a project carries, mirroring the recorded sample.
_SETTINGS: Mapping[str, Any] = {
    "Common.json": {
        "buttonClickSound": "",
        "colorScheme": [],
        "font": "",
        "fontScheme": [],
        "fontSize": 12,
        "pivot": "default",
        "scrollBars": {"defaultDisplay": "visible", "horizontal": "", "vertical": ""},
        "textColor": "#000000",
        "tipsRes": "",
    },
    "CustomProperties.json": {},
    "i18n.json": {"langFiles": []},
    "Publish.json": {
        "atlasSetting": {
            "allowRotation": True,
            "paging": True,
            "sizeOption": "pot",
            # Nine-slice geometry depends on the untrimmed image bounds, so the
            # publish pipeline must not trim them.
            "trimImage": False,
        },
        "binaryFormat": False,
        "codeGeneration": {
            "classNamePrefix": "",
            "codePath": "",
            "codeType": "",
            "getMemberByName": False,
            "ignoreNoname": True,
            "memberNamePrefix": "",
            "packageName": "",
        },
        "compressDesc": True,
        "includeHighResolution": 0,
        "packageCount": 2,
        "path": "",
    },
}


def identifier(text: str, length: int) -> str:
    """Deterministic identifier for *text*; no randomness may reach an artifact."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def document_name(document: Mapping[str, Any] | None) -> str:
    """The project and package name, derived from the source document path.

    The name becomes a directory that the generator replaces wholesale, so it has
    to stay a single, visible path segment: a document named '..' would otherwise
    turn the package directory into the assets directory and delete it.
    """
    if not document or not document.get("path"):
        raise ValueError(
            "01-parse/stage.json carries no input document; run the parse stage first"
        )
    name = Path(str(document["path"])).stem
    unsafe = not name or name in {".", ".."} or name.startswith(".")
    unsafe = unsafe or any(separator and separator in name for separator in (os.sep, os.altsep))
    if unsafe:
        raise ValueError(
            "input document name " + repr(name) + " is not usable as a package directory"
        )
    return name


@dataclass(frozen=True)
class Project:
    """Where a FairyGUI project lives and how it is named.

    Two names, because one directory holds many packages (design D-2): *name*
    identifies the project, which is the description file a reader opens and is
    therefore shared by every document in it; *package* identifies the one this
    document contributes.  Conflating them made the second document write its
    package over the first one's directory.
    """

    root: Path
    name: str
    design_size: tuple[int, int] = (DESIGN_WIDTH, DESIGN_HEIGHT)
    #: The package this document contributes; the project name when unset.
    package: str = ""
    #: The project directory relative to the run directory, as the report records it.
    location: str = ""

    @property
    def package_name(self) -> str:
        return self.package or self.name

    @property
    def description_file(self) -> Path:
        return self.root / (self.name + schema.SCHEMA.project_file_suffix)

    @property
    def assets_dir(self) -> Path:
        return self.root / schema.SCHEMA.assets_dirname

    @property
    def settings_dir(self) -> Path:
        return self.root / schema.SCHEMA.settings_dirname

    def package_dir(self, package: str) -> Path:
        return self.assets_dir / package

    def relative(self, path: Path) -> str:
        """The project-relative posix path a report entry carries."""
        return path.relative_to(self.root).as_posix()

    @property
    def description_location(self) -> str:
        """The project description as the report records it.

        Design contract 2 records the project file relative to the run directory
        while every other entry is project-relative, so the two are computed
        separately.  Relativising against the run directory also keeps an
        absolute project path from leaking into an artifact.
        """
        return self.location + "/" + self.name + schema.SCHEMA.project_file_suffix


def _description_element(project: Project):
    return xmlwrite.element(
        schema.SCHEMA.project_root_tag,
        [
            (schema.SCHEMA.project_id_attr, identifier(project.name, PROJECT_ID_LENGTH)),
            (schema.SCHEMA.project_type_attr, schema.SCHEMA.project_type_value),
            (schema.SCHEMA.project_version_attr, schema.SCHEMA.project_version_value),
        ],
    )


def _adaption_settings(project: Project) -> dict[str, Any]:
    return {
        schema.SCHEMA.adaption_width_key: project.design_size[0],
        schema.SCHEMA.adaption_height_key: project.design_size[1],
        schema.SCHEMA.adaption_devices_key: [],
        schema.SCHEMA.adaption_scale_mode_key: schema.SCHEMA.adaption_scale_mode_value,
        schema.SCHEMA.adaption_screen_math_key: schema.SCHEMA.adaption_screen_math_value,
    }


def adaption_size(root: str | Path) -> tuple[int, int] | None:
    """The resolution the project already adapts to, or None when it has none."""
    path = Path(root) / schema.SCHEMA.settings_dirname / schema.SCHEMA.settings_adaption_file
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    width = payload.get(schema.SCHEMA.adaption_width_key)
    height = payload.get(schema.SCHEMA.adaption_height_key)
    if not isinstance(width, int) or not isinstance(height, int):
        return None
    return (width, height)


def write_settings(project: Project) -> list[Path]:
    """Write the settings files the editor reads, deterministically.

    ``Adaptation.json`` is written only when the project has none yet.  It holds
    the *project's* design resolution, shared by every package in it: a second
    document joining the project would otherwise rescale the screens the first
    one already shipped, silently and in place.
    """
    project.settings_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    adaption = project.settings_dir / schema.SCHEMA.settings_adaption_file
    if not adaption.is_file():
        written.append(serialize.dump_json(_adaption_settings(project), adaption))
    for name, payload in _SETTINGS.items():
        written.append(serialize.dump_json(payload, project.settings_dir / name))
    return written


def existing_project_name(root: Path) -> str | None:
    """The project a directory already holds, or None when it holds none.

    Design D-2 is one project holding one package per source document, so a
    second document joins the project that is already there.  Naming the
    description after whichever document ran produced a second ``.fairy`` beside
    the first, and only one of them can be the project a reader opens.  More
    than one is ambiguous, and guessing would pick a project at random, so it
    raises and names them.
    """
    if not root.is_dir():
        return None
    found = sorted(path.stem for path in root.glob("*" + schema.SCHEMA.project_file_suffix))
    if len(found) > 1:
        raise ValueError(
            f"{root} holds several FairyGUI projects ({', '.join(found)}); "
            "keep one and remove the others before generating into it"
        )
    return found[0] if found else None


def ensure_project(
    project_dir: str | Path,
    name: str,
    design_size: tuple[int, int] = (DESIGN_WIDTH, DESIGN_HEIGHT),
    *,
    package: str | None = None,
) -> Project:
    """Create the project skeleton, or refresh it in place, and return it.

    *name* still names the package this document contributes; the project itself
    keeps the name it was created with, so every later document lands beside the
    earlier ones instead of starting a project of its own.
    """
    root = Path(project_dir)
    # The name is fixed, but a directory holding two descriptions is still
    # ambiguous to whoever opens it, so the guard that refuses it is kept:
    # writing a third file would leave the reader choosing at random.
    existing_project_name(root)
    project = Project(
        root=root,
        name=PROJECT_NAME,
        design_size=design_size,
        package=package or name,
        location=Path(os.path.relpath(root, Path.cwd())).as_posix(),
    )
    project.assets_dir.mkdir(parents=True, exist_ok=True)
    xmlwrite.write(_description_element(project), project.description_file)
    write_settings(project)
    return project
