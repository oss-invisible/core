"""The prefs of the machine's processors, disk quota, pointer, touch, accessibility, theme, colours and desktop
settings (core-02, core-14, page-02, page-10)."""
from __future__ import annotations

from typing import Dict

from .._fpforge.declare import fixed, pref, pref_block
from ..data import RETAIL, read

# PointerCapabilities (ServoTypes.h): Coarse 1, Fine 2, Hover 4. The primary pointer of a touch laptop is still the
# mouse, so only the union gains Coarse.
_FINE_HOVER = 2 | 4
_COARSE = 1


def _palette_prefs(palette: str) -> Dict[str, str]:
    """`desktop.palette` as prefs: `ui.<name>` from each record's light part, `ui.<name>.dark` from its dark part when
    there is one. A record of another shape is refused, not skipped: a pinned palette with a typo would otherwise lose
    that colour to the host in silence."""
    out: Dict[str, str] = {}
    for number, line in enumerate(palette.splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split("|")
        if len(parts) != 3 or not parts[0].startswith("ui.") or not parts[1]:
            raise ValueError(
                "desktop.palette line %d is not 'ui.<name>|<light>|<dark or "
                "nothing>': %r" % (number, line))
        name, light, dark = parts
        out[name] = light
        if dark:
            out[name + ".dark"] = dark
    return out


#: The quota Firefox gives at most, in MB: the 10 GiB group cap (storage_quota.json).
_QUOTA_CAP_MB = read("storage_quota", RETAIL)["quota_mb"]


def _declared_volume_kib(quota_mb: int, volume_kib: int) -> int:
    """The volume the engine starts its limits from. At the cap it is the machine's own volume. Another quota is what
    a disk of ten times its size gives: Firefox answers a tenth of the volume (half is the storage limit, a fifth of
    it one site's), and never more than the cap."""
    return volume_kib if quota_mb == _QUOTA_CAP_MB else quota_mb * 10 * 1024


def quota_of_volume_kib(volume_kib: int) -> int:
    """The quota, in MB, a volume of that size gives."""
    return min(int(volume_kib) // 10240, _QUOTA_CAP_MB)


NODES = (
    pref("zoom.stealth.hw_concurrency", ("hardware.concurrency",), live="processors"),
    pref("zoom.stealth.storage.disk_capacity_kib", ("hardware.storage_quota_mb", "hardware.disk_capacity_kib"),
         _declared_volume_kib, live="storage_quota_mb"),
    # Touch is one declaration for three surfaces: maxTouchPoints, the Touch interfaces and `any-pointer: coarse`.
    pref("zoom.stealth.max_touch_points", ("hardware.max_touch_points",)),
    # 1 = on, 0 = off, never 2: at 2 the engine asks the host (dom/events/TouchEvent.cpp).
    pref("dom.w3c_touch_events.enabled", ("hardware.max_touch_points",), lambda points: 1 if points > 0 else 0),
    fixed("zoom.stealth.pointer.primary", _FINE_HOVER, source="core-14: the primary pointer is the mouse"),
    pref("zoom.stealth.pointer.all", ("hardware.max_touch_points",),
         lambda points: _FINE_HOVER | _COARSE if points > 0 else _FINE_HOVER),
    # The accessibility media features: Firefox reads these generic prefs before the platform code (nsXPLookAndFeel).
    pref("ui.prefersReducedMotion", ("hardware.reduced_motion",), int, live="reduced_motion"),
    pref("ui.prefersReducedTransparency", ("hardware.reduced_transparency",), int,
         live="reduced_transparency"),
    pref("ui.invertedColors", ("hardware.inverted_colors",), int),
    # `forced-colors` and, derived from the colours, `prefers-contrast`; without it the host answers.
    pref("ui.useAccessibilityTheme", ("hardware.accessibility_theme",), int),
    # The theme is told to both readers: LookAndFeel, and `prefers-color-scheme` (0 dark, 1 light; the default, 2,
    # asks the host).
    pref("ui.systemUsesDarkTheme", ("dark_theme",), int),
    pref("layout.css.prefers-color-scheme.content-override", ("dark_theme",), lambda dark: 0 if dark else 1),
    # An int, in percent: nsXPLookAndFeel::GetFloatValue reads it with GetInt and divides by 100, and it multiplies
    # the device pixel ratio.
    pref("ui.textScaleFactor", ("desktop.text_scale",), int),
    pref("ui.hourCycle", ("desktop.hour_cycle",), int),
    pref("ui.selectTextfieldsOnKeyFocus", ("desktop.select_on_focus",), int),
    # Both colour schemes, for every persona: a page asks for a scheme per element (`color-scheme: dark`).
    pref_block(("desktop.palette",), _palette_prefs, names=("ui.",)),
    pref("widget.non-native-theme.use-theme-accent", ("desktop.theme_accent",), bool),
    # requestAnimationFrame's cadence: a positive rate runs the software vsync instead of the host's display.
    pref("layout.frame_rate", ("screen.refresh_hz",), int),
    pref("ui.useOverlayScrollbars", ("desktop.overlay_scrollbars",), int),
    pref("widget.non-native-theme.scrollbar.style", ("desktop.scrollbar_style",), int),
    pref("ui.systemScrollbarSize", ("desktop.scrollbar_size",), int),
    pref("ui.dragThresholdX", ("desktop.drag_threshold",), int),
    pref("ui.dragThresholdY", ("desktop.drag_threshold",), int),
    pref("ui.scrollToClick", ("desktop.scroll_to_click",), int),
    pref("browser.display.document_color_use", ("desktop.document_colors",), int),
    pref("dom.forms.select.customstyling", ("desktop.select_styling",), bool),
    pref("layout.word_select.eat_space_to_next_word", ("desktop.word_select_eats_space",), bool),
    pref("gfx.color_management.force_srgb", ("desktop.srgb_output",), bool),
    pref("security.osclientcerts.autoload", ("desktop.os_client_certs",), bool),
    # LookAndFeel integers that are constants of the Windows code and that the GTK build would answer from the host's
    # theme. All ints (nsXPLookAndFeel reads them with GetInt).
    fixed("ui.scrollArrowStyle", 4097, source="widget/windows/nsLookAndFeel.cpp:569 eScrollArrowStyle_Single"),
    fixed("ui.caretAspectRatio", 0, source="widget/windows/nsLookAndFeel.cpp:726 has no case; nsCaret.cpp:93 gives 0"),
    fixed("ui.scrollButtonLeftMouseButtonAction", 0, source="widget/windows/nsLookAndFeel.cpp:515"),
    fixed("ui.scrollButtonMiddleMouseButtonAction", 3, source="widget/windows/nsLookAndFeel.cpp:518"),
    fixed("ui.scrollButtonRightMouseButtonAction", 3, source="widget/windows/nsLookAndFeel.cpp:518"),
    fixed("ui.scrollbarButtonAutoRepeatBehavior", 0, source="widget/windows/nsLookAndFeel.cpp:614"),
    fixed("ui.allowOverlayScrollbarsOverlap", 0, source="widget/windows/nsLookAndFeel.cpp:626"),
)
