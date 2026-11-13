"""Font probing, availability and fallback mapping (design contract 3, plan T-07)."""

from __future__ import annotations

from psd2ui.parse import fonts


def test_postscript_names_are_reported_as_family_names():
    assert fonts.display_name("Impact") == "Impact"
    assert fonts.display_name("MyriadPro-Regular") == "Myriad Pro"
    assert fonts.display_name("MicrosoftYaHeiUI") == "Microsoft YaHei UI"
    assert fonts.display_name("AdobeHeitiStd-Regular") == "Adobe Heiti Std"
    # Already-formatted names pass through unchanged.
    assert fonts.display_name("Myriad Pro") == "Myriad Pro"


def test_font_present_on_the_machine_is_reported_as_system():
    resolution = fonts.resolve("Impact")

    assert resolution.source == "system"
    assert resolution.font == "Impact"
    assert resolution.requested is None


def test_missing_font_gets_a_substitute_and_keeps_the_request():
    myriadd = fonts.resolve("MyriadPro-Regular")
    assert myriadd.source == "fallback"
    assert myriadd.font == "Helvetica Neue"
    assert myriadd.requested == "Myriad Pro"

    yahei = fonts.resolve("MicrosoftYaHeiUI")
    assert yahei.source == "fallback"
    assert yahei.font == "PingFang SC"
    assert yahei.requested == "Microsoft YaHei UI"


def test_document_fonts_are_the_union_of_the_text_engine_font_sets(demo_psd):
    resolved = fonts.document_fonts(demo_psd)

    assert resolved["Impact"].source == "system"
    assert resolved["Microsoft YaHei UI"].source == "fallback"
    assert resolved["Myriad Pro"].source == "fallback"
    assert list(resolved) == sorted(resolved)


def test_missing_font_list_carries_the_substitute(demo_psd):
    missing = fonts.missing_fonts(fonts.document_fonts(demo_psd))

    assert {"requested_font": "Myriad Pro", "fallback_font": "Helvetica Neue"} in missing
    assert {
        "requested_font": "Microsoft YaHei UI",
        "fallback_font": "PingFang SC",
    } in missing
    assert all(entry["requested_font"] != "Impact" for entry in missing)
    assert missing == sorted(missing, key=lambda entry: entry["requested_font"])


def test_probe_reports_the_directories_it_actually_read():
    directories = fonts.system_font_directories()

    assert directories
    assert all(directory.is_dir() for directory in directories)


# --- the two tiers must agree on what a font file is called ------------------
#
# Photoshop stores PostScript names, which carry the weight suffix
# ("SourceHanSansCN-Medium").  Keying the probe on the raw file stem meant a font
# sitting in the project directory resolved as *missing*, while the UGUI stage --
# which derives the family name -- found the very same file.  The project ships
# its own fonts, so this is the difference between "the design renders in its own
# typeface" and "every Chinese glyph becomes a box".


def _seed_font(directory, filename: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_bytes(b"not a real font, only a name")


def test_a_project_font_is_found_by_its_family_name(tmp_path, monkeypatch):
    _seed_font(tmp_path, "SourceHanSansCN-Medium.otf")
    monkeypatch.setattr(fonts, "PROJECT_FONT_DIRECTORIES", (tmp_path,))
    fonts._asset_font_keys.cache_clear()

    resolution = fonts.resolve("SourceHanSansCN-Medium")

    assert resolution.source == fonts.ASSET
    assert resolution.font == "Source Han Sans CN"
    assert resolution.requested is None


def test_the_family_name_also_finds_a_weight_named_file(tmp_path, monkeypatch):
    """A layer naming the family, not the PostScript face, must still hit."""
    _seed_font(tmp_path, "SourceHanSansCN-Medium.otf")
    monkeypatch.setattr(fonts, "PROJECT_FONT_DIRECTORIES", (tmp_path,))
    fonts._asset_font_keys.cache_clear()

    assert fonts.resolve("Source Han Sans CN").source == fonts.ASSET


def test_a_plainly_named_font_is_still_found(tmp_path, monkeypatch):
    _seed_font(tmp_path, "Impact.ttf")
    monkeypatch.setattr(fonts, "PROJECT_FONT_DIRECTORIES", (tmp_path,))
    fonts._asset_font_keys.cache_clear()

    assert fonts.resolve("Impact").source == fonts.ASSET


def teardown_module() -> None:
    fonts._asset_font_keys.cache_clear()
    fonts._system_font_keys.cache_clear()
