"""The editor-project vocabulary the reverse reader accepts, declared once.

Forward generation reads the same names from :mod:`psd2ui.generate.fgui.schema`,
which pins every one of them to a reproducible artifact.  The reader cannot
reuse that module's *declarations* directly -- they are typed attributes on a
dataclass, addressed one at a time, while reading needs the whole set per
element -- so the sets are restated here and a test asserts that the sets cover
exactly the names the recorded editor-generated project contains.  A name the
editor starts writing shows up as a test failure rather than as a silently
dropped attribute.

Two facts make this table look asymmetric, and both are measured:

* the same tag names carry two different roles -- ``image``, ``component``,
  ``movieclip`` and ``font`` are *resource declarations* under ``<resources>``
  and *display objects* under ``<displayList>``.  Which role applies is decided
  by the parent element, never by an attribute heuristic, because both roles
  appear in the same file.
* attributes are declared per tag, not per tag-and-parent, except where the
  display role adds its own (``src``, ``xy``, ``size``, ``gear*`` targets).  The
  union is what a reader can check membership against; a role-specific split
  would encode an assumption the measured project does not support.
"""

from __future__ import annotations

from collections.abc import Mapping

#: Resource declarations, keyed by tag, with the attributes each carries.
RESOURCE_ATTRS: Mapping[str, frozenset[str]] = {
    "component": frozenset({"id", "name", "path", "exported"}),
    "image": frozenset(
        {"id", "name", "path", "exported", "scale", "scale9grid", "duplicatePadding"}
    ),
    "movieclip": frozenset({"id", "name", "path", "exported"}),
    "font": frozenset(
        {"id", "name", "path", "exported", "texture", "renderMode", "samplePointSize"}
    ),
    "sound": frozenset({"id", "name", "path", "exported"}),
    "swf": frozenset({"id", "name", "path"}),
}

#: Display objects inside ``<displayList>``, keyed by tag.
DISPLAY_ATTRS: Mapping[str, frozenset[str]] = {
    "component": frozenset(
        {
            "id",
            "name",
            "src",
            "xy",
            "size",
            "group",
            "aspect",
            "touchable",
            "grayed",
            "pivot",
            "rotation",
            "scale",
            "filter",
            "filterData",
            "fileName",
            "controller",
        }
    ),
    "graph": frozenset(
        {
            "id",
            "name",
            "xy",
            "size",
            "type",
            "lineSize",
            "lineColor",
            "fillColor",
            "corner",
            "points",
            "sides",
            "startAngle",
            "distances",
            "group",
            "touchable",
            "pivot",
            "rotation",
            "skew",
            "anchor",
            "visible",
        }
    ),
    "group": frozenset({"id", "name", "xy", "size", "advanced", "locked"}),
    "image": frozenset(
        {
            "id",
            "name",
            "src",
            "xy",
            "size",
            "aspect",
            "color",
            "flip",
            "alpha",
            "rotation",
            "grayed",
            "scale",
            "group",
            "pivot",
            "anchor",
            "fillMethod",
            "fillClockwise",
            "visible",
            "locked",
            "filter",
            "filterData",
            "fileName",
        }
    ),
    "jta": frozenset(
        {
            "id",
            "name",
            "src",
            "xy",
            "size",
            "color",
            "frame",
            "playing",
            "pivot",
            "alpha",
            "rotation",
            "grayed",
            "group",
            "visible",
        }
    ),
    "list": frozenset(
        {
            "id",
            "name",
            "xy",
            "size",
            "layout",
            "overflow",
            "scroll",
            "margin",
            "clipSoftness",
            "lineGap",
            "colGap",
            "defaultItem",
            "selectionMode",
            "scrollBar",
            "scrollBarFlags",
            "treeView",
            "indent",
            "clickToExpand",
            "autoItemSize",
            "pageController",
            "selectionController",
            "ptrRes",
            "touchable",
            "align",
            # `visible` and `group` are declared although the recorded project
            # has no `<list>` inside an advanced group (0 of its 25 lists).  The
            # runtime reads neither name from the package -- `GObject.cs:1984`
            # resolves a member's group by child index -- so both are display
            # object attributes the publisher consumes generically, and this
            # generator writes them on a list the artist grouped or hid.
            "visible",
            "group",
        }
    ),
    "loader": frozenset(
        {
            "id",
            "name",
            "xy",
            "size",
            "url",
            "fill",
            "scale",
            "align",
            "vAlign",
            "grayed",
            "pivot",
        }
    ),
    "movieclip": frozenset(
        {"id", "name", "src", "xy", "fileName", "filter", "filterData"}
    ),
    "richtext": frozenset(
        {
            "id",
            "name",
            "xy",
            "size",
            "text",
            "fontSize",
            "font",
            "color",
            "ubb",
            "autoSize",
            "singleLine",
            "leading",
            "restrictSize",
            "strokeColor",
            "shadowColor",
            "shadowOffset",
            "underlaySoftness",
        }
    ),
    "text": frozenset(
        {
            "id",
            "name",
            "xy",
            "size",
            "text",
            "fontSize",
            "font",
            "color",
            "align",
            "vAlign",
            "autoSize",
            "singleLine",
            "leading",
            "bold",
            "italic",
            "underline",
            "letterSpacing",
            "strokeColor",
            "strokeSize",
            "faceDilate",
            "shadowColor",
            "shadowOffset",
            "underlaySoftness",
            "ubb",
            "input",
            "prompt",
            "demoText",
            "group",
        }
    ),
}

#: Editor-only children that are carried verbatim: gears, relations, list items,
#: transition items.  The PSD writer needs none of them yet, and dropping them
#: during the read would make a later slice unable to answer what a page shows.
CHILD_ATTRS: Mapping[str, frozenset[str]] = {
    "relation": frozenset({"target", "sidePair"}),
    "gearDisplay": frozenset({"controller", "pages"}),
    "gearDisplay2": frozenset({"controller", "pages", "condition"}),
    "gearXY": frozenset(
        {"controller", "pages", "values", "default", "tween", "ease", "duration"}
    ),
    "gearSize": frozenset(
        {"controller", "pages", "values", "default", "tween", "ease", "duration"}
    ),
    "gearColor": frozenset({"controller", "pages", "values", "default", "tween"}),
    "gearLook": frozenset(
        {"controller", "pages", "values", "default", "tween", "ease", "duration"}
    ),
    "gearText": frozenset({"controller", "pages", "values", "default"}),
    "gearFontSize": frozenset({"controller", "pages", "values", "default"}),
    "gearIcon": frozenset({"controller", "pages", "values", "default"}),
    "gearAni": frozenset({"controller", "pages", "values", "default"}),
    "item": frozenset(
        {
            "title",
            "icon",
            "url",
            "level",
            "name",
            "value",
            "type",
            "target",
            "tween",
            "startValue",
            "endValue",
            "duration",
            "repeat",
            "yoyo",
            "ease",
            "label",
            "label2",
            "path",
            "time",
        }
    ),
}

#: Extension markers on a component root: the settings a control needs.
EXTENSION_ATTRS: Mapping[str, frozenset[str]] = {
    "Button": frozenset(
        {
            "title",
            "icon",
            "controller",
            "page",
            "checked",
            "selectedTitle",
            "mode",
            "downEffect",
            "downEffectValue",
            "sound",
        }
    ),
    "Slider": frozenset({"value", "max", "titleType", "reverse"}),
    "ComboBox": frozenset({"visibleItemCount", "dropdown"}),
    "ProgressBar": frozenset({"value", "max", "titleType", "reverse"}),
    "Label": frozenset({"title", "icon", "titleColor"}),
}

#: Attributes on the file roots and on the two structural containers.
COMPONENT_ROOT_ATTRS: frozenset[str] = frozenset(
    {
        "size",
        "extention",
        "overflow",
        "mask",
        "reversedMask",
        "designImageLayer",
        "bgColor",
        "bgColorEnabled",
        "designImageAlpha",
        "designImageOffsetX",
        "designImageOffsetY",
        "opaque",
        "hitTest",
        "idnum",
        "margin",
        "scroll",
        "scrollBar",
        "scrollBarFlags",
        "scrollBarMargin",
        "pivot",
        "anchor",
        "initName",
    }
)

#: Attributes of the other component-root children.
CONTROLLER_ATTRS: frozenset[str] = frozenset({"name", "pages", "selected", "exported"})
TRANSITION_ATTRS: frozenset[str] = frozenset({"name", "autoPlay", "autoPlayRepeat"})
ATLAS_ATTRS: frozenset[str] = frozenset({"name", "index"})
PACKAGE_ATTRS: frozenset[str] = frozenset({"id", "jpegQuality", "compressPNG"})
PUBLISH_ATTRS: frozenset[str] = frozenset({"name"})
PROJECT_ATTRS: frozenset[str] = frozenset({"id", "type", "version"})


def all_attrs() -> Mapping[str, frozenset[str]]:
    """Every declared tag-to-attributes entry, merged by tag.

    Merged rather than role-split on purpose: a check that a name is declared
    somewhere is what guards against typos, and it must not depend on the reader
    having classified the element's role correctly first -- that would make the
    guard circular.
    """
    merged: dict[str, set[str]] = {}
    for table in (
        RESOURCE_ATTRS,
        DISPLAY_ATTRS,
        CHILD_ATTRS,
        EXTENSION_ATTRS,
    ):
        for tag, attrs in table.items():
            merged.setdefault(tag, set()).update(attrs)
    merged.setdefault("component", set()).update(COMPONENT_ROOT_ATTRS)
    merged.setdefault("controller", set()).update(CONTROLLER_ATTRS)
    merged.setdefault("transition", set()).update(TRANSITION_ATTRS)
    merged.setdefault("atlas", set()).update(ATLAS_ATTRS)
    merged.setdefault("packageDescription", set()).update(PACKAGE_ATTRS)
    merged.setdefault("publish", set()).update(PUBLISH_ATTRS)
    merged.setdefault("projectDescription", set()).update(PROJECT_ATTRS)
    merged.setdefault("resources", set())
    merged.setdefault("displayList", set())
    return {tag: frozenset(attrs) for tag, attrs in merged.items()}
