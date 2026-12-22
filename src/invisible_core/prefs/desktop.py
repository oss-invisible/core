"""The prefs of the machine's processors, disk quota, pointer, touch and accessibility settings (core-14, page-10)."""
from __future__ import annotations

from .._fpforge.declare import fixed, pref

# PointerCapabilities (ServoTypes.h): Coarse 1, Fine 2, Hover 4. The primary pointer of a touch laptop is still the
# mouse, so only the union gains Coarse.
_FINE_HOVER = 2 | 4
_COARSE = 1

NODES = (
    pref("zoom.stealth.hw_concurrency", ("hardware.concurrency",)),
    pref("zoom.stealth.storage.quota_mb", ("hardware.storage_quota_mb",)),
    # Touch is one declaration for three surfaces: maxTouchPoints, the Touch interfaces and `any-pointer: coarse`.
    pref("zoom.stealth.max_touch_points", ("hardware.max_touch_points",)),
    # 1 = on, 0 = off, never 2: at 2 the engine asks the host (dom/events/TouchEvent.cpp).
    pref("dom.w3c_touch_events.enabled", ("hardware.max_touch_points",), lambda points: 1 if points > 0 else 0),
    fixed("zoom.stealth.pointer.primary", _FINE_HOVER, source="core-14: the primary pointer is the mouse"),
    pref("zoom.stealth.pointer.all", ("hardware.max_touch_points",),
         lambda points: _FINE_HOVER | _COARSE if points > 0 else _FINE_HOVER),
    # The accessibility media features: Firefox reads these generic prefs before the platform code (nsXPLookAndFeel).
    pref("ui.prefersReducedMotion", ("hardware.reduced_motion",), int),
    pref("ui.prefersReducedTransparency", ("hardware.reduced_transparency",), int),
    pref("ui.invertedColors", ("hardware.inverted_colors",), int),
    # `forced-colors` and, derived from the colours, `prefers-contrast`; without it the host answers.
    pref("ui.useAccessibilityTheme", ("hardware.accessibility_theme",), int),
)
