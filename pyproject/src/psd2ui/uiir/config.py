"""Project configuration: the one optional file a TA maintains (plan v2 §4.4).

Everything here has a default that works on a bare repository, so a project
without ``ui_project.json`` still builds.  The file only exists to say the
things geometry cannot: who owns a forked component, which font stands in for a
missing one, and which design resolution the screens are authored at.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIG_NAME = "ui_project.json"
SCHEMA = "psd2ui.project/1"

#: §7.3: relations are inferred by proportion, never by a 1px tolerance.
DEFAULT_LAYOUT_TOLERANCE = {"ratio": 0.02, "minimum_px": 8}

#: What a product name may be: one ASCII path segment that is also a code
#: identifier.  Stated here because this is where a project states the name, so the
#: refusal happens at the config file the TA wrote rather than inside a generator.
_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]+")


@dataclass
class ProjectConfig:
    """The resolved project settings, with the defaults filled in."""

    root: Path
    design: tuple[int, int] = (1920, 1080)
    owners: dict[str, str] = field(default_factory=dict)
    font_map: dict[str, str] = field(default_factory=dict)
    #: Document key (as the manifest records it) to the name its products use.
    #: The alternative is renaming the PSD, which the artist may not be able to do;
    #: without either, a Chinese file name reaches a product as a package name that
    #: cannot be a code identifier.
    names: dict[str, str] = field(default_factory=dict)
    layout_tolerance: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_LAYOUT_TOLERANCE)
    )

    def payload(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "design": list(self.design),
            "owners": dict(sorted(self.owners.items())),
            "font_map": dict(sorted(self.font_map.items())),
            "names": dict(sorted(self.names.items())),
            "layout_tolerance": dict(self.layout_tolerance),
        }


def load(path: str | Path | None, *, project_root: Path) -> ProjectConfig:
    """Read *path* if it exists, otherwise return the defaults.

    A malformed file is an error rather than a silent fallback: a TA who wrote a
    typo would otherwise get default behaviour and never learn about it.
    """
    config = ProjectConfig(root=Path(project_root).resolve())
    if path is None:
        return config
    target = Path(path)
    if not target.exists():
        return config
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{target}: 不是合法的 JSON（{error}）") from error
    if not isinstance(data, dict):
        raise ValueError(f"{target}: 顶层必须是一个对象")
    _apply(config, data)
    return config


def _as_int(value: Any, *, field_name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"ui_project.json 的 {field_name} 必须是数字") from error


def _as_float(value: Any, *, field_name: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"ui_project.json 的 {field_name} 必须是数字") from error


def _apply(config: ProjectConfig, data: Mapping[str, Any]) -> None:
    """Apply *data* onto *config*, refusing a field that is present but wrong.

    Silently ignoring a bad value is the one behaviour that cannot be debugged:
    the TA sees their setting and the build sees the default.  An absent field is
    fine (that is what "optional" means); a present field of the wrong type is an
    error naming the field.
    """
    design = data.get("design")
    if design is not None:
        if not isinstance(design, list) or len(design) != 2:
            raise ValueError("ui_project.json 的 design 必须是 [宽, 高]")
        config.design = (
            _as_int(design[0], field_name="design[0]"),
            _as_int(design[1], field_name="design[1]"),
        )

    names = data.get("names")
    if names is not None:
        if not isinstance(names, Mapping):
            raise ValueError(
                "ui_project.json 的 names 必须是「文档键 -> 产物名」的对象"
            )
        resolved = _as_str_map(names, field_name="names")
        for key, value in resolved.items():
            if not _IDENTIFIER.fullmatch(value):
                # A name that cannot be a directory and an identifier would only
                # move the problem downstream, where it is harder to explain.
                raise ValueError(
                    f"ui_project.json 的 names[{key!r}] 必须是 ASCII 字母数字/下划线/连字符："
                    f"{value!r}"
                )
        config.names = resolved

    owners = data.get("owners")
    if owners is not None:
        if not isinstance(owners, Mapping):
            raise ValueError("ui_project.json 的 owners 必须是「组件 uid -> 包名」的对象")
        config.owners = _as_str_map(owners, field_name="owners")

    fonts = data.get("fonts")
    if fonts is not None:
        if not isinstance(fonts, Mapping):
            raise ValueError("ui_project.json 的 fonts 必须是「PS 字体 -> 项目字体」的对象")
        config.font_map = _as_str_map(fonts, field_name="fonts")

    inference = data.get("infer")
    if inference is not None:
        if not isinstance(inference, Mapping):
            raise ValueError("ui_project.json 的 infer 必须是对象")
        tolerance = inference.get("layoutTolerance")
        if tolerance is not None:
            if not isinstance(tolerance, Mapping):
                raise ValueError("ui_project.json 的 infer.layoutTolerance 必须是对象")
            for key in DEFAULT_LAYOUT_TOLERANCE:
                if key in tolerance:
                    config.layout_tolerance[key] = _as_float(
                        tolerance[key], field_name=f"infer.layoutTolerance.{key}"
                    )


def _as_str_map(value: Mapping[Any, Any], *, field_name: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(item, str):
            raise ValueError(f"ui_project.json 的 {field_name}.{key} 必须是字符串")
        result[str(key)] = item
    return result
