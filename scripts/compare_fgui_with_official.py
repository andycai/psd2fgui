#!/usr/bin/env python3
"""把本次导出与官方 psd2fgui 例子（.bak/psd2fgui-master/test/test）逐元素对照。

两边都是 FairyGUI 编辑器 XML：官方那份用 `fileName` 指组件、资源 id 形如 `g2i3h`，
本仓这份用 package.xml 把资源 id 映射到文件名。脚本把组件实例就地展开（一次），
输出两栏对照表，便于判断"效果是否一致"。

用法：
    python3 scripts/compare_fgui_with_official.py <官方包目录> <本仓包目录>
例：
    python3 scripts/compare_fgui_with_official.py \\
        ../psd2ui/.bak/psd2fgui-master/test/test \\
        artifacts/psd2fgui-test-fgui/assets/psd2fgui-test
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET  # noqa: S405 - 只读本仓自己生成的包与官方样例
from pathlib import Path
from typing import Any

IGNORED_ATTRS = {"id", "src", "fileName", "url"}


def parse_package(root: Path) -> tuple[dict[str, str], str]:
    """资源 id -> 相对文件名；外加包 id。"""
    pkg = ET.parse(root / "package.xml").getroot()  # noqa: S314 - 同上，输入不是外部数据
    names: dict[str, str] = {}
    for res in list(pkg.iter("component")) + list(pkg.iter("image")):
        res_id = res.get("id")
        if res_id is None:
            continue
        names[res_id] = (res.get("path") or "/") + (res.get("name") or "")
    return names, pkg.get("id", "")


def load_component(root: Path, path: str) -> ET.Element:
    return ET.parse(root / path).getroot()  # noqa: S314 - 同上，输入不是外部数据


def flatten(elem: ET.Element, offset: tuple[int, int] = (0, 0)) -> list[dict[str, Any]]:
    """displayList 展平成元素表；子元素只取一层，组件实例不递归展开。"""
    rows: list[dict[str, Any]] = []
    dl = elem.find("displayList")
    if dl is None:
        return rows
    for node in dl:
        rows.extend(_row(node, offset))
    return rows


def _xy(node: ET.Element, offset: tuple[int, int]) -> tuple[int, int]:
    raw = node.get("xy", "0,0")
    x, y = (int(v) for v in raw.split(","))
    return x + offset[0], y + offset[1]


def _row(node: ET.Element, offset: tuple[int, int]) -> list[dict[str, Any]]:
    kind = node.tag
    x, y = _xy(node, offset)
    attrs = {k: v for k, v in node.attrib.items() if k not in IGNORED_ATTRS | {"xy"}}
    payload: dict[str, Any] = dict(attrs)
    for sub in node:
        if sub.tag == "Button":
            payload["Button"] = dict(sub.attrib)
        elif sub.tag == "gearDisplay":
            payload.setdefault("gear", []).append(sub.get("pages"))  # type: ignore[union-attr]
    return [{"kind": kind, "xy": (x, y), "name": node.get("name"), "payload": payload}]


def component_body(root: Path, path: str) -> dict[str, Any]:
    """组件体：extention、控制器页、子元素表。"""
    body = load_component(root, path)
    ctrl = [
        {"name": c.get("name"), "pages": c.get("pages")}
        for c in body.findall("controller")
    ]
    ext = body.get("extention")
    ext_el = [c.tag for c in body if c.tag not in ("displayList", "controller")]
    return {
        "size": body.get("size"),
        "extention": ext,
        "controller": ctrl,
        "children": flatten(body),
        "extension_element": ext_el,
    }


def describe(row: dict[str, Any]) -> str:
    p: dict[str, Any] = dict(row["payload"])
    gear = p.pop("gear", None)
    btn = p.pop("Button", None)
    parts = [row["kind"], f'xy={row["xy"][0]},{row["xy"][1]}']
    for key in ("size", "text", "font", "fontSize", "color", "align", "vAlign", "autoSize"):
        if key in p:
            parts.append(f"{key}={p[key]}")
    extra = {k: v for k, v in p.items() if k not in ("size", "text", "font", "fontSize", "color", "align", "vAlign", "autoSize")}
    if extra:
        parts.append(str(extra))
    if gear:
        parts.append(f"gear={gear}")
    if btn is not None:
        parts.append(f"Button={btn}")
    return " ".join(parts)


def main(argv: list[str]) -> int:
    off_dir, our_dir = Path(argv[1]), Path(argv[2])
    off_pkg, _ = parse_package(off_dir)
    our_pkg, _ = parse_package(our_dir)

    off_screen = component_body(off_dir, "test.xml")
    our_screen = component_body(our_dir, "Screen.xml")

    print(f"官方包 {off_dir}\n本仓包 {our_dir}\n")
    print(f"屏幕尺寸  官方={off_screen['size']}  本仓={our_screen['size']}")

    off_rows, our_rows = off_screen["children"], our_screen["children"]
    print(f"根元素数  官方={len(off_rows)}  本仓={len(our_rows)}\n")
    for i in range(max(len(off_rows), len(our_rows))):
        o = describe(off_rows[i]) if i < len(off_rows) else "—"
        u = describe(our_rows[i]) if i < len(our_rows) else "—"
        mark = "  " if o == u else "≠ "
        print(f"{mark}[{i:02d}] 官 {o}")
        print(f"      本 {u}")

    print("\n组件对照（按官方组件名匹配同名文件）")
    off_components = sorted(p for p in off_dir.glob("*.xml") if p.name != "test.xml" and p.name != "package.xml")
    our_components = {p.name: p for p in (our_dir / "components").glob("*.xml")}
    for path in off_components:
        name = path.name
        ours = our_components.get(name)
        ob = component_body(off_dir, name)
        if ours is None:
            print(f"≠  {name}: 本仓缺同名组件（现有 {sorted(our_components)}）")
            continue
        ub = component_body(our_dir, f"components/{name}")
        same_ext = ob["extention"] == ub["extention"]
        same_ctrl = ob["controller"] == ub["controller"]
        print(f"{'  ' if same_ext else '≠ '}{name}: extention 官={ob['extention']} 本={ub['extention']}"
              f"  size 官={ob['size']} 本={ub['size']}"
              f"  controller {'一致' if same_ctrl else f'官={ob["controller"]} 本={ub["controller"]}'}")
        for i in range(max(len(ob["children"]), len(ub["children"]))):
            o = describe(ob["children"][i]) if i < len(ob["children"]) else "—"
            u = describe(ub["children"][i]) if i < len(ub["children"]) else "—"
            mark = "    " if o == u else "  ≠ "
            print(f"{mark}官 {o}")
            print(f"      本 {u}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
