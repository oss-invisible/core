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


def quota_of_volume_kib(volume_kib: int) -> int:
    """The quota, in MB, a volume of that size gives."""
    return min(int(volume_kib) // 10240, _QUOTA_CAP_MB)


NODES = (
    pref("zoom.stealth.hw_concurrency", ("hardware.concurrency",), live="processors"),
    # The answer of isUserVerifyingPlatformAuthenticatorAvailable(), 0 or 1 (-1, not declared, is what the engine refuses to
    # start with). It holds from the next start: a Windows Hello is not set up while a browser runs.
    pref("zoom.stealth.webauthn.platform_authenticator", ("hardware.platform_authenticator",), int),
    # The time that answer takes, in ms: the first time, then a list each later call takes one of at random; 0 and empty, no wait.
    pref("zoom.stealth.webauthn.uvpaa_first_ms", ("hardware.uvpaa_first_ms",)),
    pref("zoom.stealth.webauthn.uvpaa_ms", ("hardware.uvpaa_ms",), lambda times: ",".join(map(str, times))),
    pref("zoom.stealth.storage.disk_capacity_kib", ("hardware.storage_quota_mb", "hardware.disk_capacity_kib"),
         lambda _quota_mb, volume_kib: volume_kib, live="storage_quota_mb"),
    # Touch is one declaration for three surfaces: maxTouchPoints, the Touch interfaces and `any-pointer: coarse`.
    # Firefox's own pref: BrowserParent::GetMaxTouchPoints hands its value to the content processes, cross-origin frames too.
    pref("dom.maxtouchpoints.testing.value", ("hardware.max_touch_points",)),
    # 1 = on, 0 = off, never 2: at 2 the engine asks the host (dom/events/TouchEvent.cpp).
    pref("dom.w3c_touch_events.enabled", ("hardware.max_touch_points",), lambda points: 1 if points > 0 else 0),
    fixed("ui.primaryPointerCapabilities", _FINE_HOVER, source="core-14: the primary pointer is the mouse"),
    pref("ui.allPointerCapabilities", ("hardware.max_touch_points",),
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

_MIDDLE = "the Windows default of all.js and firefox.js; the Linux build keeps the X11 habit"
_XP_WIN = "the XP_WIN default of StaticPrefList.yaml, all.js and firefox.js"
_CACHE = "netwerk/cache2 CacheFileIOManager.cpp SmartCacheSize and CacheObserver.cpp MemoryCacheCapacity on a PC with room"
_MIME_FILES = "uriloader/exthandler/unix/nsOSHelperAppService.cpp reads these files; the Windows handler reads none, and empty means no file"
_MOUSE = "juggler/_motion.py REPORT_PERIOD_MS, the period the hand samples its points on: 125 Hz, the default rate of a USB mouse"

BASELINE = (
    # The report period of the mouse, in ms. The hand sends one point on it, and the engine groups the points of a frame
    # by it, which is what getCoalescedEvents() of a pointermove gives a page: one sample per report, as on Windows.
    fixed("zoom.stealth.input.report_period_ms", 8, source=_MOUSE),
    # The middle button as on Windows. The Linux build defaults to the X11 habit (modules/libpref/init/all.js
    # `middlemouse.paste` and `middlemouse.scrollbarPosition` true, browser/app/profile/firefox.js `general.autoScroll`
    # false), which a page reads: the host's selection is pasted into its field, the page does not autoscroll, and a
    # middle click on a scrollbar jumps there. These are the Windows defaults of the same files.
    fixed("middlemouse.paste", False, source=_MIDDLE),
    fixed("middlemouse.scrollbarPosition", False, source=_MIDDLE),
    fixed("general.autoScroll", True, source=_MIDDLE),
    # The other preferences whose default differs from the Windows build and that a page can read through behaviour
    # (StaticPrefList.yaml, all.js and firefox.js, XP_WIN): the selection is not copied to the X11 primary selection, a
    # middle click on a link opens a tab, holding the button on a scrollbar track stops at the pointer, a thumb dragged
    # away from its bar snaps back, the fullscreen transition takes its 200 ms, and the parser yields to pending input while a page loads.
    fixed("clipboard.autocopy", False, source=_XP_WIN),
    fixed("middlemouse.openNewWindow", False, source=_XP_WIN),
    fixed("layout.scrollbars.click_and_hold_track.continue_to_end", False, source=_XP_WIN),
    fixed("slider.snapMultiplier", 6, source=_XP_WIN),
    fixed("full-screen-api.transition-duration.enter", "200 200", source=_XP_WIN),
    fixed("full-screen-api.transition-duration.leave", "200 200", source=_XP_WIN),
    fixed("content.sink.pending_event_mode", 1, source=_XP_WIN),
    # The HTTP cache, which Firefox sizes from the host's free disk and RAM and a page reads through what is still cached
    # (timing of a resource loaded before): the values of a PC with 40 GiB free or more and 8 GiB of RAM or more.
    # netwerk/cache2/CacheFileIOManager.cpp:4483-4526 SmartCacheSize gives the cap kMaxCacheSizeKB (:67, 1 GiB) above
    # 25 GB free; CacheObserver.cpp:99-137 MemoryCacheCapacity gives 32 MiB from 8 GiB of RAM.
    fixed("browser.cache.disk.smart_size.enabled", False, source=_CACHE),
    fixed("browser.cache.disk.capacity", 1048576, source=_CACHE),
    fixed("browser.cache.memory.capacity", 32768, source=_CACHE),
    # A drag that leaves the block it started in: all.js of the Linux build sets this to 1, the Windows build has no such
    # preference and layout/generic/nsIFrame.cpp (Preferences::GetInt) then uses 0. A page reads which from getSelection().
    fixed("browser.drag_out_of_frame_style", 0, source="no XP_WIN default in all.js: layout/generic/nsIFrame.cpp reads 0"),
    # The type of a chosen file (File.type, and the Content-Type of its part in an upload) for an extension Firefox does not
    # list itself: the Linux build looks it up in /etc/mime.types and ~/.mime.types of the host.
    fixed("helpers.global_mime_types_file", "", source=_MIME_FILES),
    fixed("helpers.private_mime_types_file", "", source=_MIME_FILES),
    # What a server reads from the connection. A silent connection gets ten keepalive probes on Windows, whatever is asked
    # (netwerk/base/nsSocketTransportService2.h kDefaultTCPKeepCount), and all.js of the Linux build asks for four. An HTTP/3
    # upload leaves the Windows build one datagram per send (bug 1979279) and the Linux build up to 64 segments at once.
    fixed("network.tcp.keepalive.probe_count", 10, source="netwerk/base/nsSocketTransportService2.h kDefaultTCPKeepCount, XP_WIN"),
    fixed("network.http.http3.max_gso_segments", 1, source=_XP_WIN),
)
