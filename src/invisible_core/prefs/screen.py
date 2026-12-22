"""The prefs of the screen: the panel in device pixels, its scale, the taskbar and the window frame (core-14, page-09).

The engine builds Mozilla's own screens from the device sizes and derives the available rectangle and the window from
them; a page reads CSS pixels, the panel divided by the scale it lives as Windows Firefox divides it.
"""
from __future__ import annotations

from .._fpforge.declare import pref
from .._fpforge.profile import _above_the_taskbar, _css_pixels, _frame_at
from ..constants import declared_maximized_ui

_PANEL = ("screen.width", "screen.height", "screen.dpr")


def _maximized_ui(width: int, height: int, dpr: float, taskbar_px: int) -> int:
    """The chrome height of a maximized window: the density rule's value (ui_normal or ui_compact) for the work area."""
    avail = _css_pixels(_above_the_taskbar(height, taskbar_px, dpr), dpr)
    return declared_maximized_ui(_frame_at(dpr, width, height), avail)


NODES = (
    pref("zoom.stealth.screen.width", ("screen.width", "screen.dpr"), _css_pixels),
    pref("zoom.stealth.screen.height", ("screen.height", "screen.dpr"), _css_pixels),
    pref("zoom.stealth.screen.color_depth", ("screen.color_depth",)),
    pref("zoom.stealth.screen.taskbar_px", ("screen.taskbar_px",)),
    # The window frame at this scale, in device pixels: the engine divides by the window's own scale with Gecko's
    # rounding, so a maximized window reads screenX -7 at 125% and a popup answers its own frame.
    pref("zoom.stealth.screen.frame_border", _PANEL, lambda w, h, dpr: _frame_at(dpr, w, h).border),
    pref("zoom.stealth.screen.maximized_ui", _PANEL + ("screen.taskbar_px",), _maximized_ui),
    pref("zoom.stealth.screen.popup_ui", _PANEL, lambda w, h, dpr: _frame_at(dpr, w, h).popup_ui),
    # The client origin of a popup for an out-of-process frame before its first matrix (retail 159.0).
    pref("zoom.stealth.screen.popup_client_top", _PANEL, lambda w, h, dpr: _frame_at(dpr, w, h).popup_client_top),
    # The screen and its work area in device pixels: the whole width, and the height minus the taskbar at the scale.
    pref("zoom.stealth.screen.device_width", ("screen.width",)),
    pref("zoom.stealth.screen.device_height", ("screen.height",)),
    pref("zoom.stealth.screen.avail_device_width", ("screen.width",)),
    pref("zoom.stealth.screen.avail_device_height", ("screen.height", "screen.taskbar_px", "screen.dpr"),
         _above_the_taskbar),
    pref("layout.css.devPixelsPerPx", ("screen.dpr",), str),
)
