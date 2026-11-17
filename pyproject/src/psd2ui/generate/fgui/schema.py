"""FairyGUI editor-project schema, pinned to reproducible evidence (design D-1, FRD AC-7).

Every element name, attribute name and literal value the generator writes is
declared on the Schema dataclass, and SCHEMA_SOURCES records which reproducible
artifact each declaration was read from.  EVIDENCE records the absolute
path and SHA256 of every one of those artifacts.  tests/fgui/test_evidence.py
fails when a declaration loses its source, when an evidence file disappears, or
when its bytes change, so an unverified name cannot be introduced silently.

Two kinds of evidence are used, both reproducible on this machine:

editor-type-definitions
    The object model the editor ships inside its own application bundle.  It
    proves the editor project is an editor-owned text format: it declares
    FairyEditor.FProject / FPackage / FPackageItem and the Serialize /
    ReadSettings / WriteSettings / ConstructFromXML interfaces.  It is also the
    source for the project directory names.

editor-generated-project
    A project directory written by the editor and published in the official
    runtime repository (github.com/fairygui/FairyGUI-unity, tag v5.2.0).  Those
    are the bytes the editor itself emits, so they are the authority for element
    names, attribute names and literal values.

Deliberately *not* used: community reverse-engineering of the published package
format.  That is a different format from the editor project and cannot be
reproduced here.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Iterable, Sequence

#: Version of the editor whose type definitions and generated project are recorded.
EDITOR_VERSION = "6.1.4"

#: Where the editor installs its own type definitions.
EDITOR_BUNDLE = "/Applications/FairyGUI-Editor.app"

#: Where the recorded editor-generated project lives, and which release it is.
SAMPLE_PROJECT_ROOT = "/Users/andy/Workspace/github/unity/FairyGUI-unity-5.2.0/UIProject"
SAMPLE_PROJECT_SOURCE = "https://github.com/fairygui/FairyGUI-unity (tag v5.2.0)"

EDITOR_TYPE_DEFINITION_PATH = (
    EDITOR_BUNDLE + "/Contents/Resources/Data/StreamingAssets/Scripts/Puerts/editor.d.ts"
)
EDITOR_INFO_PLIST = EDITOR_BUNDLE + "/Contents/Info.plist"

_TYPE_DEFINITIONS = "editor-type-definitions"
_BUNDLE_VERSION = "editor-bundle-version"
_PROJECT_DESCRIPTION = "editor-project-description"
_SETTINGS_ADAPTION = "editor-settings-adaption"
_SETTINGS_COMMON = "editor-settings-common"
_SETTINGS_CUSTOM = "editor-settings-custom-properties"
_SETTINGS_PUBLISH = "editor-settings-publish"
_SETTINGS_I18N = "editor-settings-i18n"
_PACKAGE = "editor-package-description"
_COMPONENT = "editor-component"
#: A component description that references a component of *another* package.
#: The recorded sample project has no cross-package reference at all, so a
#: reference's three attributes had no evidence until this one was pinned.
#: Measured: 1224 references in that project, every one carrying src + fileName
#: + pkg, the pkg naming the target package's ``package.xml`` id.
CROSS_PACKAGE_SAMPLE = (
    "/Users/andy/Workspace/github/unity/OpenFairyGUI/packages/test-utils/test/fixtures"
    "/FairyGUI-Editor/ui/assets/Builder/HierarchyView.xml"
)
_COMPONENT_CROSS_PACKAGE = "editor-cross-package-component"
_COMPONENT_TEXT = "editor-component-text"
_COMPONENT_EXTENSION = "editor-component-extension"
_COMPONENT_BUTTON = "editor-component-button"
_COMPONENT_CHECK_BUTTON = "editor-component-check-button"
_COMPONENT_SLIDER = "editor-component-slider"
_COMPONENT_BUTTON_STATES = "editor-component-button-states"
_COMPONENT_BUTTON_INSTANCE = "editor-component-button-instance"
_COMPONENT_TEXT_RIGHT = "editor-component-text-right"
_COMPONENT_IMAGE_ALPHA = "editor-component-image-alpha"
_COMPONENT_BUTTON_CHILDREN = "editor-component-button-children"
#: A component describing a list: the display object, its item template and the
#: per-item overrides.  Every recorded `<list>` in the sample project carries
#: `defaultItem` (25 of 25), which is what makes "a list without an item
#: template" something the editor never writes.
_COMPONENT_LIST = "editor-component-list"
#: A component that *draws* a frame animation, and the package description that
#: declares the `.jta` behind it.
_COMPONENT_MOVIE = "editor-component-movie"
#: An *advanced* group: the one group kind that survives publishing.  Its members
#: stay siblings and name it by id, and the element itself stands after them --
#: the group draws nothing, so its position in the displayList only has to come
#: after the members it owns.  Measured in the recorded project: 27 groups, 13 of
#: them advanced, none of them nested.
_COMPONENT_GROUP = "editor-component-advanced-group"

@dataclass(frozen=True)
class Evidence:
    """One reproducible artifact the schema was read from."""

    id: str
    kind: str
    path: str
    sha256: str
    note: str


def _sample(relative: str) -> str:
    return SAMPLE_PROJECT_ROOT + "/" + relative


EVIDENCE: tuple[Evidence, ...] = (
    Evidence(
        id=_TYPE_DEFINITIONS,
        kind="editor-type-definitions",
        path=EDITOR_TYPE_DEFINITION_PATH,
        sha256="8be4d3cff89ad4a2f204e1f7900abe9b66385e17752fb85f0ae5f9636c340cd4",
        note=(
            "editor.d.ts declares FairyEditor.FProject, FairyEditor.FPackage and "
            "FairyEditor.FPackageItem with Serialize/ReadSettings/WriteSettings, and "
            "exposes FProject.ASSETS_PATH / SETTINGS_PATH / OBJS_PATH."
        ),
    ),
    Evidence(
        id=_BUNDLE_VERSION,
        kind="editor-bundle-version",
        path=EDITOR_INFO_PLIST,
        sha256="31011243e127414c03dc9e0a334f67ee08194c9fd0810b21e9330d2633204910",
        note="CFBundleShortVersionString of the installed editor; equals EDITOR_VERSION.",
    ),
    Evidence(
        id=_PROJECT_DESCRIPTION,
        kind="editor-generated-project",
        path=_sample("FairyGUI-Unity-Examples.fairy"),
        sha256="022cefdb0ecd38a87f05bda7c36febc5eeabc86356caea6bc4ca167f69b3d07a",
        note="Project description written by the editor. " + SAMPLE_PROJECT_SOURCE,
    ),
    Evidence(
        id=_SETTINGS_ADAPTION,
        kind="editor-generated-settings",
        path=_sample("settings/Adaptation.json"),
        sha256="816cffedbff3d7ba86e756dd67dc7646dcda31c26d47e88755d8955909303183",
        note="Design resolution is stored here, not on the component root.",
    ),
    Evidence(
        id=_SETTINGS_COMMON,
        kind="editor-generated-settings",
        path=_sample("settings/Common.json"),
        sha256="be74cc4935fb54fe7f64706bc84595d315793d6dd0c6d255dbb93ddb7fdf89f0",
        note="Establishes the settings file set a project carries.",
    ),
    Evidence(
        id=_SETTINGS_CUSTOM,
        kind="editor-generated-settings",
        path=_sample("settings/CustomProperties.json"),
        sha256="f8a5a26e3056eb6fb06deeb3dbccfd88ae74900200c98c70b5966bbb7ec9d4de",
        note="Establishes the settings file set a project carries.",
    ),
    Evidence(
        id=_SETTINGS_PUBLISH,
        kind="editor-generated-settings",
        path=_sample("settings/Publish.json"),
        sha256="d45cb47c940c5cd9eef52ab089a1a22e84f92df294ff490869aa1d4b7cb57031",
        note="Establishes the settings file set a project carries.",
    ),
    Evidence(
        id=_SETTINGS_I18N,
        kind="editor-generated-settings",
        path=_sample("settings/i18n.json"),
        sha256="2236805b7eb7f49ed52393f8767f33361d8973846217a185d14ddae73b5f7077",
        note="Establishes the settings file set a project carries.",
    ),
    Evidence(
        id=_PACKAGE,
        kind="editor-generated-package",
        path=_sample("assets/Basics/package.xml"),
        sha256="915929ad9916a2f8673f849839a55e269b22cab2f3fd8a188547d474c1bb3eac",
        note="Package description and the scale/scale9grid nine-slice marking.",
    ),
    Evidence(
        id=_COMPONENT_CROSS_PACKAGE,
        kind="editor-written-component",
        path=CROSS_PACKAGE_SAMPLE,
        sha256="60f1756ac95cc9a57a6a4e89c2e6c9fdd8b20e5cf88d35a175c82985b74a18dc",
        note=(
            "A component description the editor wrote, holding a reference to a "
            "component of package nk9ejx23: "
            '<component id="n34_jvd5" name="expand" src="gj1q8u" '
            'fileName="Button/ToggleIconButton.xml" pkg="nk9ejx23" .../>. '
            "The same file's package.xml declares gj1q8u as ToggleIconButton.xml "
            "under /Button/, exported=true -- which is what makes src an item id, "
            "pkg a package id and fileName path+name."
        ),
    ),
    Evidence(
        id=_COMPONENT,
        kind="editor-generated-component",
        path=_sample("assets/Basics/Demo_Component.xml"),
        sha256="88a81f186951a93c536c44ae02401d1451fa7b2c75c133e6627a5ca8d86e75c9",
        note="Component root, displayList and display component instances.",
    ),
    Evidence(
        id=_COMPONENT_TEXT,
        kind="editor-generated-component",
        path=_sample("assets/Basics/Demo_Text.xml"),
        sha256="6b96ab6104031545602bf43043b3d998eb7fecdd409e9139fd63d4f2a7111920",
        note="Text element attributes, input fields, and plain system font names.",
    ),
    Evidence(
        id=_COMPONENT_EXTENSION,
        kind="editor-generated-component",
        path=_sample("assets/Basics/components/ComboBox.xml"),
        sha256="3a17428869030c32d3d03d078a8793a6b7698f5c623eb1784a4666598068f3cd",
        note="Extention attribute plus the ComboBox extension element.",
    ),
    Evidence(
        id=_COMPONENT_BUTTON,
        kind="editor-generated-component",
        path=_sample("assets/Cooldown/Button1.xml"),
        sha256="260c94bd4e47395bb00598760f3f07604f5abf4c5a45ac7e8e1ada9a3b019e32",
        note="Extention attribute plus a bare Button extension element.",
    ),
    Evidence(
        id=_COMPONENT_CHECK_BUTTON,
        kind="editor-generated-component",
        path=_sample("assets/TreeView/TreeExpandButton.xml"),
        sha256="bc940e84ecb52fd3fe45cc0575290cbc1a7660475219b2b05bc9428a6a342457",
        note="Checkable button: Button mode=Check.",
    ),
    Evidence(
        id=_COMPONENT_SLIDER,
        kind="editor-generated-component",
        path=_sample("assets/Filter/Slider2.xml"),
        sha256="8dbae8312b18776ce8cb838b220b8be2907b5bef7383e0ff2883357263460c90",
        note="Extention attribute plus a bare Slider extension element.",
    ),
    Evidence(
        id=_COMPONENT_BUTTON_STATES,
        kind="editor-generated-component",
        path=_sample("assets/Guide/Button1.xml"),
        sha256="8638e4929c224fcbdbb1870bf4ad7a21d2ef26b1cf3ca4609750eeca238775fb",
        note=(
            "Button-state controller with the up/down/over/selectedOver pages "
            "and one gearDisplay per state artwork."
        ),
    ),
    Evidence(
        id=_COMPONENT_BUTTON_INSTANCE,
        kind="editor-generated-component",
        path=_sample("assets/Basics/Demo_Button.xml"),
        sha256="5755f5d86e7b117ba41b42b9f5da4612742f194bc4d186e01261b72c54ba36f7",
        note=(
            "Button extension attributes on component instances: checked, "
            "title and icon."
        ),
    ),
    Evidence(
        id=_COMPONENT_TEXT_RIGHT,
        kind="editor-generated-component",
        path=_sample("assets/Basics/components/Button3.xml"),
        sha256="5b07cd2a63cbbf64e4098caa8da1dc07985e064bfdc99c42548918e286a1474e",
        note="A text display object with align=\"right\".",
    ),
    Evidence(
        id=_COMPONENT_IMAGE_ALPHA,
        kind="editor-generated-component",
        path=_sample("assets/Basics/Demo_Image.xml"),
        sha256="864ed3c8ecb5ebc1571d74a1d802ecfaef132fab42898cee213d46368b587b78",
        note="The alpha attribute of a display object, written as a fraction.",
    ),
    Evidence(
        id=_COMPONENT_LIST,
        kind="editor-generated-component",
        path=_sample("assets/Basics/Demo_List.xml"),
        sha256="c44a913db6f94b82bc40c9a76721838b4eeae3239d7ce01654f1d98f108736bb",
        note=(
            "A list display object: <list id name xy size overflow=\"scroll\" "
            "defaultItem=\"ui://<pkg><item>\"> holding <item title= icon=/> "
            "per row. The defaultItem names a component of the same package."
        ),
    ),
    Evidence(
        id=_COMPONENT_MOVIE,
        kind="editor-generated-component",
        path=_sample("assets/Guide/BagButton.xml"),
        sha256="b36bcaf2843fe2da290676ce4a475c3d42f121b821c1fb7a4e2a78793c5dfc4a",
        note=(
            '<jta id name src xy/> is how a component draws a frame animation; '
            'src names a <movieclip ... name="x.jta"/> resource of package.xml.'
        ),
    ),
    Evidence(
        id=_COMPONENT_GROUP,
        kind="editor-generated-component",
        path=_sample("assets/Basics/Main.xml"),
        sha256="cc9994f029256f4a02caa6a8666d1fd83ed03c833bf0f89e7aee596c1c923811",
        note=(
            'An advanced group: <group id name xy size advanced="true"/> after its '
            'members, each member a sibling carrying group="n23".  A plain group is '
            'editor-only and is never published.'
        ),
    ),
    Evidence(
        id=_COMPONENT_BUTTON_CHILDREN,
        kind="editor-generated-component",
        path=_sample("assets/Basics/popupmenu/PopupMenuItem.xml"),
        sha256="6b0ab6ed0f2e509f4754ff28bdf47d25f8539b6bdee9c87ed7852bc4c4bf662b",
        note="A button's icon child: a loader display object named icon.",
    ),
)

EDITOR_TYPE_DEFINITIONS = EVIDENCE[0]
PROJECT_DESCRIPTION_EVIDENCE = EVIDENCE[2]


@dataclass(frozen=True)
class Schema:
    """Element names, attribute names and literal values written by the generator."""

    # -- project description (<project>.fairy) ----------------------------------
    project_root_tag: str
    project_id_attr: str
    project_type_attr: str
    project_version_attr: str
    project_type_value: str
    project_version_value: str
    project_file_suffix: str
    assets_dirname: str
    settings_dirname: str

    # -- settings/Adaptation.json ----------------------------------------------
    settings_adaption_file: str
    adaption_width_key: str
    adaption_height_key: str
    adaption_devices_key: str
    adaption_scale_mode_key: str
    adaption_scale_mode_value: str
    adaption_screen_math_key: str
    adaption_screen_math_value: str

    # -- the remaining settings files ------------------------------------------
    settings_common_file: str
    settings_custom_properties_file: str
    settings_publish_file: str
    settings_i18n_file: str

    # -- package description (package.xml) -------------------------------------
    package_root_tag: str
    package_id_attr: str
    package_resources_tag: str
    package_component_tag: str
    package_image_tag: str
    #: A frame animation is declared as ``<movieclip id name="x.jta" path/>``.
    package_movieclip_tag: str
    package_publish_tag: str
    package_publish_name_attr: str
    resource_id_attr: str
    resource_name_attr: str
    resource_path_attr: str
    resource_path_value: str
    #: The two subdirectories a package keeps its files in.  Art asked for
    #: components and pictures to be separated: a package with 90 pictures beside
    #: 20 descriptions is unreadable in the editor's resource list, and the split
    #: is what the editor's own samples do (assets/Basics).
    resource_path_components: str
    resource_path_images: str
    resource_exported_attr: str
    resource_exported_value: str
    package_image_scale_attr: str
    package_image_scale_value: str
    package_image_scale9grid_attr: str

    # -- component description (<node>.xml) ------------------------------------
    component_root_tag: str
    component_size_attr: str
    component_extension_attr: str
    component_overflow_attr: str
    component_overflow_scroll_value: str
    display_list_tag: str
    #: The list *display object* (a GList inside a displayList).  Distinct from
    #: :attr:`display_list_tag`, which is the wrapper element's name.
    display_list_object_tag: str
    #: Names the item-template component: a ``ui://<package id><item id>`` URL.
    display_list_default_item_attr: str
    display_list_item_tag: str
    display_list_item_icon_attr: str
    display_list_item_title_attr: str
    #: The display object that draws a frame animation.
    display_movie_tag: str
    display_image_tag: str
    display_group_tag: str
    display_group_attr: str
    display_group_advanced_attr: str
    display_group_advanced_value: str
    display_component_tag: str
    display_text_tag: str
    display_id_attr: str
    display_name_attr: str
    display_src_attr: str
    #: Present only on a reference into another package, together with
    #: :attr:`display_pkg_attr`.
    display_file_name_attr: str
    display_pkg_attr: str
    display_xy_attr: str
    display_size_attr: str
    display_visible_attr: str
    display_visible_false_value: str
    text_font_attr: str
    text_font_size_attr: str
    text_color_attr: str
    text_auto_size_attr: str
    text_auto_size_none_value: str
    text_single_line_attr: str
    text_single_line_true_value: str
    text_value_attr: str
    text_input_attr: str
    extension_button_tag: str
    extension_button_mode_attr: str
    extension_button_mode_check_value: str
    extension_slider_tag: str
    extension_combobox_tag: str
    extension_button_value: str
    extension_slider_value: str
    extension_combobox_value: str
    # -- button state controller and per-artwork display gears ---------------
    controller_tag: str
    controller_name_attr: str
    controller_button_name_value: str
    controller_pages_attr: str
    gear_display_tag: str
    gear_display_controller_attr: str
    gear_display_pages_attr: str
    extension_button_checked_attr: str
    extension_button_checked_true_value: str
    # -- relations: artwork that covers its component follows its size ---------
    relation_tag: str
    relation_target_attr: str
    relation_target_parent_value: str
    relation_side_pair_attr: str
    relation_full_side_pair_value: str
    # -- text display fidelity: alignment and transparency ---------------------
    text_align_attr: str
    text_align_center_value: str
    text_align_right_value: str
    text_valign_attr: str
    text_valign_middle_value: str
    display_alpha_attr: str
    # -- button title and icon slots lifted to the instance --------------------
    display_loader_tag: str
    display_title_name_value: str
    display_icon_name_value: str
    extension_button_title_attr: str
    extension_button_icon_attr: str
    loader_url_scheme_value: str


SCHEMA = Schema(
    project_root_tag="projectDescription",
    project_id_attr="id",
    project_type_attr="type",
    project_version_attr="version",
    project_type_value="Unity",
    project_version_value="3.0",
    project_file_suffix=".fairy",
    assets_dirname="assets",
    settings_dirname="settings",
    settings_adaption_file="Adaptation.json",
    adaption_width_key="designResolutionX",
    adaption_height_key="designResolutionY",
    adaption_devices_key="devices",
    adaption_scale_mode_key="scaleMode",
    adaption_scale_mode_value="ScaleWithScreenSize",
    adaption_screen_math_key="screenMathMode",
    adaption_screen_math_value="MatchWidthOrHeight",
    settings_common_file="Common.json",
    settings_custom_properties_file="CustomProperties.json",
    settings_publish_file="Publish.json",
    settings_i18n_file="i18n.json",
    package_root_tag="packageDescription",
    package_id_attr="id",
    package_resources_tag="resources",
    package_component_tag="component",
    package_image_tag="image",
    #: A frame animation is declared as ``<movieclip id name="x.jta" path/>``.
    package_movieclip_tag="movieclip",
    package_publish_tag="publish",
    package_publish_name_attr="name",
    resource_id_attr="id",
    resource_name_attr="name",
    resource_path_attr="path",
    resource_path_value="/",
    resource_path_components="/components/",
    resource_path_images="/images/",
    resource_exported_attr="exported",
    resource_exported_value="true",
    package_image_scale_attr="scale",
    package_image_scale_value="9grid",
    package_image_scale9grid_attr="scale9grid",
    component_root_tag="component",
    component_size_attr="size",
    component_extension_attr="extention",
    component_overflow_attr="overflow",
    component_overflow_scroll_value="scroll",
    display_list_tag="displayList",
    display_list_object_tag="list",
    display_list_default_item_attr="defaultItem",
    display_list_item_tag="item",
    display_list_item_icon_attr="icon",
    display_list_item_title_attr="title",
    display_movie_tag="jta",
    display_image_tag="image",
    display_group_tag="group",
    display_group_attr="group",
    display_group_advanced_attr="advanced",
    display_group_advanced_value="true",
    display_component_tag="component",
    display_text_tag="text",
    display_id_attr="id",
    display_name_attr="name",
    display_src_attr="src",
    display_file_name_attr="fileName",
    display_pkg_attr="pkg",
    display_xy_attr="xy",
    display_size_attr="size",
    # The editor writes the attribute only to say "hidden"; a visible object omits
    # it, which is why the value is pinned as a value and not as a boolean pair.
    display_visible_attr="visible",
    display_visible_false_value="false",
    text_font_attr="font",
    text_font_size_attr="fontSize",
    text_color_attr="color",
    text_auto_size_attr="autoSize",
    text_auto_size_none_value="none",
    text_single_line_attr="singleLine",
    text_single_line_true_value="true",
    text_value_attr="text",
    text_input_attr="input",
    extension_button_tag="Button",
    extension_button_mode_attr="mode",
    extension_button_mode_check_value="Check",
    extension_slider_tag="Slider",
    extension_combobox_tag="ComboBox",
    extension_button_value="Button",
    extension_slider_value="Slider",
    extension_combobox_value="ComboBox",
    controller_tag="controller",
    controller_name_attr="name",
    controller_button_name_value="button",
    controller_pages_attr="pages",
    gear_display_tag="gearDisplay",
    gear_display_controller_attr="controller",
    gear_display_pages_attr="pages",
    extension_button_checked_attr="checked",
    extension_button_checked_true_value="true",
    relation_tag="relation",
    relation_target_attr="target",
    relation_target_parent_value="",
    relation_side_pair_attr="sidePair",
    relation_full_side_pair_value="width-width,height-height",
    text_align_attr="align",
    text_align_center_value="center",
    text_align_right_value="right",
    text_valign_attr="vAlign",
    text_valign_middle_value="middle",
    display_alpha_attr="alpha",
    display_loader_tag="loader",
    display_title_name_value="title",
    display_icon_name_value="icon",
    extension_button_title_attr="title",
    extension_button_icon_attr="icon",
    loader_url_scheme_value="ui://",
)

#: Declaration name -> evidence id (or "+"-joined evidence ids).
SCHEMA_SOURCES: dict[str, str] = {
    "project_root_tag": _PROJECT_DESCRIPTION,
    "project_id_attr": _PROJECT_DESCRIPTION,
    "project_type_attr": _PROJECT_DESCRIPTION,
    "project_version_attr": _PROJECT_DESCRIPTION,
    "project_type_value": _PROJECT_DESCRIPTION,
    "project_version_value": _PROJECT_DESCRIPTION,
    "project_file_suffix": _PROJECT_DESCRIPTION,
    "assets_dirname": _TYPE_DEFINITIONS + "+" + _PROJECT_DESCRIPTION,
    "settings_dirname": _TYPE_DEFINITIONS + "+" + _SETTINGS_ADAPTION,
    "settings_adaption_file": _SETTINGS_ADAPTION,
    "adaption_width_key": _SETTINGS_ADAPTION,
    "adaption_height_key": _SETTINGS_ADAPTION,
    "adaption_devices_key": _SETTINGS_ADAPTION,
    "adaption_scale_mode_key": _SETTINGS_ADAPTION,
    "adaption_scale_mode_value": _SETTINGS_ADAPTION,
    "adaption_screen_math_key": _SETTINGS_ADAPTION,
    "adaption_screen_math_value": _SETTINGS_ADAPTION,
    "settings_common_file": _SETTINGS_COMMON,
    "settings_custom_properties_file": _SETTINGS_CUSTOM,
    "settings_publish_file": _SETTINGS_PUBLISH,
    "settings_i18n_file": _SETTINGS_I18N,
    "package_root_tag": _PACKAGE,
    "package_id_attr": _PACKAGE,
    "package_resources_tag": _PACKAGE,
    "package_component_tag": _PACKAGE,
    "package_image_tag": _PACKAGE,
    "package_movieclip_tag": _PACKAGE,
    "package_publish_tag": _PACKAGE,
    "package_publish_name_attr": _PACKAGE,
    "resource_id_attr": _PACKAGE,
    "resource_name_attr": _PACKAGE,
    "resource_path_attr": _PACKAGE,
    "resource_path_value": _PACKAGE,
    "resource_path_components": _PACKAGE,
    "resource_path_images": _PACKAGE,
    "resource_exported_attr": _PACKAGE,
    "resource_exported_value": _PACKAGE,
    "package_image_scale_attr": _PACKAGE,
    "package_image_scale_value": _PACKAGE,
    "package_image_scale9grid_attr": _PACKAGE,
    "component_root_tag": _COMPONENT,
    "component_size_attr": _COMPONENT,
    "component_extension_attr": _COMPONENT_BUTTON + "+" + _COMPONENT_EXTENSION + "+" + _COMPONENT_SLIDER,
    "component_overflow_attr": _COMPONENT,
    "component_overflow_scroll_value": _COMPONENT,
    "display_list_tag": _COMPONENT,
    "display_list_object_tag": _COMPONENT_LIST,
    "display_list_default_item_attr": _COMPONENT_LIST,
    "display_list_item_tag": _COMPONENT_LIST,
    "display_list_item_icon_attr": _COMPONENT_LIST,
    "display_list_item_title_attr": _COMPONENT_LIST,
    "display_movie_tag": _COMPONENT_MOVIE,
    "display_image_tag": _COMPONENT,
    "display_group_tag": _COMPONENT_GROUP,
    "display_group_attr": _COMPONENT_GROUP,
    "display_group_advanced_attr": _COMPONENT_GROUP,
    "display_group_advanced_value": _COMPONENT_GROUP,
    "display_component_tag": _COMPONENT,
    "display_text_tag": _COMPONENT_TEXT,
    "display_id_attr": _COMPONENT,
    "display_name_attr": _COMPONENT,
    "display_src_attr": _COMPONENT,
    "display_file_name_attr": _COMPONENT_CROSS_PACKAGE,
    "display_pkg_attr": _COMPONENT_CROSS_PACKAGE,
    "display_xy_attr": _COMPONENT,
    "display_size_attr": _COMPONENT,
    "display_visible_attr": _COMPONENT,
    "display_visible_false_value": _COMPONENT,
    "text_font_attr": _COMPONENT_TEXT,
    "text_font_size_attr": _COMPONENT_TEXT,
    "text_color_attr": _COMPONENT_TEXT,
    "text_auto_size_attr": _COMPONENT_TEXT,
    "text_auto_size_none_value": _COMPONENT_TEXT,
    "text_single_line_attr": _COMPONENT_TEXT,
    "text_single_line_true_value": _COMPONENT_TEXT,
    "text_value_attr": _COMPONENT_TEXT,
    "text_input_attr": _COMPONENT_TEXT,
    "extension_button_tag": _COMPONENT_BUTTON,
    "extension_button_mode_attr": _COMPONENT_CHECK_BUTTON,
    "extension_button_mode_check_value": _COMPONENT_CHECK_BUTTON,
    "extension_slider_tag": _COMPONENT_SLIDER,
    "extension_combobox_tag": _COMPONENT_EXTENSION,
    "extension_button_value": _COMPONENT_BUTTON + "+" + _COMPONENT_CHECK_BUTTON,
    "extension_slider_value": _COMPONENT_SLIDER,
    "extension_combobox_value": _COMPONENT_EXTENSION,
    "controller_tag": _COMPONENT_BUTTON_STATES,
    "controller_name_attr": _COMPONENT_BUTTON_STATES,
    "controller_button_name_value": _COMPONENT_BUTTON_STATES,
    "controller_pages_attr": _COMPONENT_BUTTON_STATES,
    "gear_display_tag": _COMPONENT_BUTTON_STATES,
    "gear_display_controller_attr": _COMPONENT_BUTTON_STATES,
    "gear_display_pages_attr": _COMPONENT_BUTTON_STATES,
    "extension_button_checked_attr": _COMPONENT_BUTTON_INSTANCE,
    "extension_button_checked_true_value": _COMPONENT_BUTTON_INSTANCE,
    "relation_tag": _COMPONENT_BUTTON_STATES,
    "relation_target_attr": _COMPONENT_BUTTON_STATES,
    "relation_target_parent_value": _COMPONENT_BUTTON_STATES,
    "relation_side_pair_attr": _COMPONENT_BUTTON_STATES,
    "relation_full_side_pair_value": _COMPONENT_BUTTON_STATES,
    "text_align_attr": _COMPONENT_TEXT,
    "text_align_center_value": _COMPONENT_TEXT,
    "text_align_right_value": _COMPONENT_TEXT_RIGHT,
    "text_valign_attr": _COMPONENT_TEXT,
    "text_valign_middle_value": _COMPONENT_TEXT,
    "display_alpha_attr": _COMPONENT_IMAGE_ALPHA,
    "display_loader_tag": _COMPONENT_BUTTON_CHILDREN,
    "display_title_name_value": _COMPONENT_BUTTON_STATES,
    "display_icon_name_value": _COMPONENT_BUTTON_CHILDREN,
    "extension_button_title_attr": _COMPONENT_BUTTON_INSTANCE,
    "extension_button_icon_attr": _COMPONENT_BUTTON_INSTANCE,
    "loader_url_scheme_value": _COMPONENT_BUTTON_INSTANCE,
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_evidence(evidence: Sequence[Evidence] = EVIDENCE) -> list[str]:
    """Return every reason *evidence* is not reproducible, empty when it is."""
    violations: list[str] = []
    for item in evidence:
        path = Path(item.path)
        if not path.is_file():
            violations.append(item.id + ": missing evidence file " + item.path)
            continue
        actual = _sha256(path)
        if actual != item.sha256:
            violations.append(item.id + ": sha256 " + actual + " != recorded " + item.sha256)
    return violations


def verify_declarations() -> list[str]:
    """Return every declaration without a resolvable source, empty when complete."""
    declared = {field.name for field in fields(Schema)}
    sourced = set(SCHEMA_SOURCES)
    known = {item.id for item in EVIDENCE}
    violations = [
        name + ": declaration has no recorded source" for name in sorted(declared - sourced)
    ]
    violations += [
        name + ": source recorded for an unknown declaration" for name in sorted(sourced - declared)
    ]
    for name in sorted(declared & sourced):
        for evidence_id in SCHEMA_SOURCES[name].split("+"):
            if evidence_id not in known:
                violations.append(name + ": unknown evidence id " + evidence_id)
    return violations


def evidence_records() -> list[dict[str, str]]:
    """The evidence list in the shape the generation report carries."""
    return [
        {
            "id": item.id,
            "kind": item.kind,
            "path": (
                f"evidence/{item.id}/{Path(item.path).name}"
                if Path(item.path).is_absolute()
                else item.path
            ),
            "sha256": item.sha256,
        }
        for item in EVIDENCE
    ]


def evidence_ids() -> Iterable[str]:
    return (item.id for item in EVIDENCE)
