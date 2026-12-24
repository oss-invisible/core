"""The prefs of the fonts and of how their glyphs are drawn (page-05, page-06, core-16).

The font list itself has no pref: the engine reads only the bundle and the manifest below.
"""
from __future__ import annotations

from .._fpforge.declare import fixed, pref

#: The CSS system-font keywords Gecko resolves through ui.font.*, and the -moz- widget fonts.
_UI_FONT_ELEMENTS = (
    "caption", "icon", "menu", "message-box", "small-caption", "status-bar",
    "-moz-pull-down-menu", "-moz-button", "-moz-list", "-moz-field",
)

#: The three Windows builds from the message font renamed "MS Shell Dlg 2" (nsLookAndFeel::GetLookAndFeelFont);
#: the other seven keep the shell font.
_DIALOG_FONT_ELEMENTS = ("-moz-button", "-moz-list", "-moz-field")

#: The language groups whose monospace default Firefox sets differently on Windows (13) and in its Unix block (12).
_MONOSPACE_LANG_GROUPS = ("ar", "el", "he", "x-cyrillic", "x-unicode", "x-western")


def _ladder(steps: tuple) -> str:
    return ",".join(str(int(v)) for v in steps)


NODES = (
    *(pref(f"ui.font.{element}",
           ("font.dialog_family" if element in _DIALOG_FONT_ELEMENTS else "font.ui_family",))
      for element in _UI_FONT_ELEMENTS),
    # The size stays the string the profile carries: Preferences::GetFloat reads a float pref from its text form.
    *(pref(f"ui.font.{element}.size", ("font.ui_size",)) for element in _UI_FONT_ELEMENTS),
    *(pref(f"font.size.monospace.{lang}", ("font.monospace_size",)) for lang in _MONOSPACE_LANG_GROUPS),
    fixed("font.minimum-size.th", 10, source="Firefox all.js, XP_WIN block; the Unix block says 13"),
    # The glyph-edge coverage ladder of the declared ClearType gamma and contrast, for the FreeType engine: it leaves
    # 256 levels where DirectWrite leaves a few. An empty string disables the snap, and the engine refuses one.
    pref("zoom.stealth.text.coverage_ladder", ("font.alpha_ladder",), _ladder, on="linux"),
    # On Windows DirectWrite draws as in retail and nothing may follow it: each byte keeps its value.
    fixed("zoom.stealth.text.coverage_ladder", ",".join(map(str, range(256))), on="win32",
          source="DWrite.dll 10.0.26100.9711, ApplyGrayscaleFilter 0x180015bbc: coverage (n*255+N/2)/N, then Skia's "
                 "preblend for the luminance of the paint; one ladder for black text is not that function"),
    # Families, per-face vertical metrics, aliases and per-script fallbacks, in place of the binary's own copy.
    pref("zoom.stealth.fonts.manifest", ("font.manifest",), lambda manifest: manifest or None),
    # Linux only: it scans <GRE>/fonts with fontconfig (gfxFcPlatformFontList.cpp:1763, :1945), which a page cannot
    # read; on Windows it feeds the bundled collection DirectWrite draws from (gfxDWriteFontList.cpp:1684).
    fixed("gfx.bundled-fonts.activate", 0, source="gfxFcPlatformFontList.cpp:1763", on="linux"),
    # A retail Firefox in use has loaded the other family names and answers every one at the first read. At 0 the
    # engine never defers that load (gfxPlatformFontList.cpp, InitOtherFamilyNames).
    fixed("gfx.font_loader.delay", 0, source="gfxPlatformFontList.cpp, InitOtherFamilyNames"),
    # Rasterisation: with the engine on these are read instead of the system's ClearType tuning.
    pref("gfx.font_rendering.cleartype_params.gamma", ("font.cleartype_gamma",)),
    pref("gfx.font_rendering.cleartype_params.enhanced_contrast", ("font.cleartype_contrast",)),
    pref("gfx.font_rendering.cleartype_params.cleartype_level", ("font.cleartype_level",)),
    pref("gfx.font_rendering.cleartype_params.pixel_structure", ("font.cleartype_pixel_structure",)),
    pref("gfx.font_rendering.cleartype_params.rendering_mode", ("font.cleartype_rendering_mode",)),
    # Skia's glyph mask gamma on Linux defaults to linear, against DWrite's 2.2.
    pref("gfx.font_rendering.freetype.gamma", ("font.freetype_gamma",)),
    pref("gfx.font_rendering.freetype.enhanced_contrast", ("font.freetype_contrast",)),
    # Whether the ClearType parameters apply at all, in place of SystemParametersInfo.
    pref("zoom.stealth.text.system_quality", ("font.system_text_quality",)),
)

_FREETYPE = "FC_HINT_SLIGHT, the outline DirectWrite's natural symmetric mode keeps (core-16)"

BASELINE = (
    # Read only by the FreeType engine, and declared so that /etc/fonts does not decide how the bundled faces are drawn
    # (a page reads those bytes from a canvas). The namespace is `text`, not `font`: no font is configured by a pref.
    fixed("zoom.stealth.text.freetype_hintstyle", 1, source=_FREETYPE),
    fixed("zoom.stealth.text.freetype_antialias", 1, source=_FREETYPE),
)
