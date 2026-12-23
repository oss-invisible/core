"""The invariants of a seed's machine, each with its source: what every real Windows machine running Firefox keeps (#419).

An invariant is a fact about a real machine that every machine of the generator keeps, whatever its tables weigh: a
vendor that is its renderer's, a thread count that a processor with that GPU has, a work area that ends at the taskbar.
It is read where a page reads it, in the prefs of the engine (the Linux engine's differ from the Windows engine's by the
platform alone, and no invariant reads that), and on the two things the prefs carry only in part, the device and the
browsing history.

There is one list and three readers of it:

    `check_possible`   a pin that makes a machine with a broken invariant is refused where it is given
                       (`_fpforge/possible.py`, which `generate_profile` is);
    the suite          (`tests/test_every_rule_holds_on_every_combination.py`, and the 2,000 seeds of
                       `tests/test_no_seed_gives_an_impossible_value.py`): no seed, without a pin, gives a machine
                       that breaks one.

A value outside the domain of its own field (`_fpforge/declare.py`: `one_of`, `between`, `matching`) is refused earlier,
by the generator, and so is a screen whose scale its panel does not offer; an invariant is about the machine as a whole,
what no field says alone.

A value that no invariant names, such as the dark theme or the audio, stays free to pin. The storage quota is not free:
a small disk is a real machine (under 100 GiB Firefox's quota is a tenth of the disk), but zero, a negative or more than
the 10 GiB cap is not.

This module reads the prefs, so it is imported when a pin is given and not before: the prefs import the profile, and
the generator does not import them.
"""
from __future__ import annotations

import collections
import re
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Tuple

from . import _webgl_personas
from .data import RETAIL as _RETAIL, read as _read_data
from ._fpforge import generate
from ._fpforge.generate import TABLES
from ._fpforge.profile import Profile
from .constants import TASKBAR_PX
from ._webgl_personas import WEBGL_PERSONA_PREF, parse_webgl_persona
from .prefs import translate_profile_to_prefs
from .window_frame import css_of_device, offers_scale

P = "zoom.stealth."
RENDERER, VENDOR, THREADS = P + "webgl.renderer", P + "webgl.vendor", P + "hw_concurrency"

#: The families of Core Ultra, and the thread counts that came to Intel's processors with it.
CORE_ULTRA = ("gen12-mtl", "gen12-arl", "gen12-lnl")
CORE_ULTRA_THREADS = (10, 14, 18, 22)
#: The first build of Windows 11. The version a seed declares (`profile.windows_version`) is 10.0.<build>.<revision>.
WINDOWS_11_BUILD = 22000
#: The most a quota can be: Firefox caps the group limit at 10 GiB (`storage_quota.json`, capture R37); a small disk
#: gives less.
_QUOTA_CAP_MB = _read_data("storage_quota", _RETAIL)["quota_mb"]
CODECS = ("media.av1.enabled", "media.encoder.webm.enabled", "media.webm.enabled", "media.mp4.enabled")

_ANGLE = re.compile(r"ANGLE \(([^,]+), [^,]+ Direct3D11 vs_5_0 ps_5_0, D3D11\)")
_SOFTWARE = re.compile(r"basic render|llvmpipe|softpipe|swiftshader|software rasteriz|mesa offscreen|generic renderer|"
                       r"virgl|vmware svga", re.I)


class Invariant(NamedTuple):
    name: str
    #: What holds on every real machine.
    what: str
    #: Where that is known from.
    source: str
    #: The value of this machine that breaks it, as text, or None.
    broken: Callable[[Profile, Mapping[str, Any]], Optional[str]]


# ── what the invariants read, from the files of the package, once ─────────

_DEVICES: Dict[str, List[Dict[str, Any]]] = _webgl_personas._gfx_devices()
"""{renderer: [device]}, the real devices of each renderer."""

_FAMILY_OF_DEVICE: Dict[str, str] = {d["label"]: d["family"] for devices in _DEVICES.values() for d in devices}
"""{the label of a device: its family}."""


def _family_threads(family: str) -> FrozenSet[int]:
    """The thread counts the processors of an integrated GPU family have: the options of `threads.json`, which
    `scripts/tables/processor_threads.py` writes from the processors of `integrated-gpu-processors.json`."""
    return frozenset(o.value for o in TABLES["threads"].rows([family]) if o.p)


_CLEAN_RENDER_SEEDS: FrozenSet[int] = frozenset(o.value for o in TABLES["webgl_render_noise_seeds"].rows([]))


def _screen(prefs: Mapping[str, Any]) -> Tuple[int, int, float]:
    return (prefs[P + "screen.device_width"], prefs[P + "screen.device_height"],
            float(prefs["layout.css.devPixelsPerPx"]))


def _half_up(value: float) -> int:
    return int(value + 0.5)


def _vendor(profile, prefs):
    angle = _ANGLE.fullmatch(prefs[RENDERER])
    if not angle:
        return "the renderer %r" % prefs[RENDERER]
    if prefs[VENDOR] != "Google Inc. (%s)" % angle.group(1):
        return "the vendor %r with the renderer %r" % (prefs[VENDOR], prefs[RENDERER])


def _software(profile, prefs):
    if _SOFTWARE.search(prefs[RENDERER] + " " + prefs[VENDOR]):
        return "the renderer %r" % prefs[RENDERER]


def _device(profile, prefs):
    if profile.gpu.device not in [d["label"] for d in _DEVICES.get(prefs[RENDERER], [])]:
        return "the device %s behind the renderer %r" % (profile.gpu.device, prefs[RENDERER])


def _page(profile, prefs):
    width, height, scale = _screen(prefs)
    read = {"gpu.renderer": prefs[RENDERER], "gpu.vendor": prefs[VENDOR], "hardware.concurrency": prefs[THREADS],
            "screen.width": width, "screen.height": height, "screen.dpr": scale}
    said = {"gpu.renderer": profile.gpu.renderer, "gpu.vendor": profile.gpu.vendor,
            "hardware.concurrency": profile.hardware.concurrency, "screen.width": profile.screen.width,
            "screen.height": profile.screen.height, "screen.dpr": profile.screen.dpr}
    off = ["%s: the page reads %r, the profile says %r" % (key, read[key], said[key]) for key in said
           if read[key] != said[key]]
    return "; ".join(off) or None


def _even(profile, prefs):
    count = prefs[THREADS]
    if type(count) is not int or count < 2 or count % 2:
        return "%r threads" % (count,)


def _family_has_threads(profile, prefs):
    family = _FAMILY_OF_DEVICE.get(profile.gpu.device)
    if family and prefs[THREADS] not in _family_threads(family):
        return "%r threads with %s, of the family %s" % (prefs[THREADS], profile.gpu.device, family)


def _core_ultra(profile, prefs):
    family = _FAMILY_OF_DEVICE.get(profile.gpu.device) or ""
    if family.startswith("gen") and family not in CORE_ULTRA and prefs[THREADS] in CORE_ULTRA_THREADS:
        return "%d threads with %s, of the family %s" % (prefs[THREADS], profile.gpu.device, family)


def _scale(profile, prefs):
    width, height, scale = _screen(prefs)
    if not offers_scale(scale, width, height):
        return "%d%% on a screen of %dx%d" % (round(scale * 100), width, height)


def _css_size(profile, prefs):
    width, height, scale = _screen(prefs)
    read = (prefs[P + "screen.width"], prefs[P + "screen.height"])
    if read != (css_of_device(width, scale), css_of_device(height, scale)):
        return "a screen of %dx%d CSS pixels on a panel of %dx%d at %d%%" % (*read, width, height, round(scale * 100))


def _taskbar_css(windows_version):
    """The height of the taskbar of the declared version of Windows, in CSS pixels, or None when none is known."""
    version = re.fullmatch(r"10\.0\.(\d+)\.\d+", str(windows_version))
    if version and int(version.group(1)) >= WINDOWS_11_BUILD:
        return TASKBAR_PX


def _work_area(profile, prefs):
    width, height, scale = _screen(prefs)
    taskbar = _taskbar_css(profile.windows_version)
    if taskbar is None:
        return "the Windows version %r, which has no taskbar height known" % (profile.windows_version,)
    read = (prefs[P + "screen.avail_device_width"], prefs[P + "screen.avail_device_height"])
    docked = (width, height - _half_up(taskbar * scale))
    if read not in (docked, (width, height)):
        return "a work area of %dx%d on a panel of %dx%d at %d%%, where a taskbar of %d CSS pixels leaves %dx%d, or " \
               "the whole panel when it hides" % (*read, width, height, round(scale * 100), taskbar, *docked)


def _codecs(profile, prefs):
    off = [name for name in CODECS if prefs.get(name) is not True]
    return ("off: " + ", ".join(off)) if off else None


def _msaa(profile, prefs):
    samples = (prefs.get("webgl.msaa-samples"), profile.webgl.msaa_samples)
    if samples != (4, 4):
        return "%r samples in the pref, %r in the profile" % samples


def _touch(profile, prefs):
    points, events = prefs[P + "max_touch_points"], prefs["dom.w3c_touch_events.enabled"]
    coarse = bool(prefs["ui.allPointerCapabilities"] & 1)
    if events != int(points > 0) or coarse != (points > 0):
        return "%d touch points, touch events %r, a coarse pointer %s" % (points, events, coarse)


def _render_seed(profile, prefs):
    seed = prefs.get(P + "fpp.hw_seed")
    if type(seed) is not int or seed <= 0 or seed not in _CLEAN_RENDER_SEEDS:
        return "the render-noise seed %r" % (seed,)


def _history(profile, prefs):
    names = [site["name"] for site in profile.browsing_history]
    twice = sorted(name for name, times in collections.Counter(names).items() if times > 1)
    return ("twice: " + ", ".join(twice)) if twice else None


def _quota(profile, prefs):
    quota, volume = profile.hardware.storage_quota_mb, prefs.get(P + "storage.disk_capacity_kib")
    if type(quota) is not int or not 10 <= quota <= _QUOTA_CAP_MB:
        # 10 MB: the least Firefox gives one site, std::max<int64_t>(x, 10 MB) in GetGroupLimitForLimit
        # (dom/quota/ActorsParent.cpp:8389).
        return ("a quota of %r MB, at least 10, the least Firefox gives one site (GetGroupLimitForLimit), and at most %d"
                % (quota, _QUOTA_CAP_MB))
    if type(volume) is not int or min(volume // 10240, _QUOTA_CAP_MB) != quota:
        return ("a quota of %d MB (hardware.storage_quota_mb) on a volume of %r KiB (hardware.disk_capacity_kib): Firefox "
                "gives one site a tenth of the volume, at most %d MB, so below that the volume is ten times the quota"
                % (quota, volume, _QUOTA_CAP_MB))


INVARIANTS = (
    Invariant("vendor", "the vendor a page reads is its renderer's",
              'ANGLE on Direct3D 11 writes the renderer as "ANGLE (<vendor>, <adapter> Direct3D11 vs_5_0 ps_5_0, '
              'D3D11)" and the vendor as "Google Inc. (<vendor>)" (third_party/angle/src/libANGLE of Firefox 159: '
              "Context.cpp, Display.cpp)", _vendor),
    Invariant("software", "the renderer is a GPU's, not a software rasterizer's",
              "Windows names the adapter of a machine with no GPU driver Microsoft Basic Render Driver, and llvmpipe, "
              "softpipe and SwiftShader are rasterizers on the processor", _software),
    Invariant("device", "the device behind the renderer is one Firefox shows as that renderer",
              "win_gfx_devices.json: the devices of each bucket of dom/canvas/SanitizeRenderer.cpp, measured on retail "
              "Firefox 159 (tests/test_gfx_device_is_declared.py holds each device to its bucket)", _device),
    Invariant("page", "a page reads the GPU, the thread count and the screen the profile says",
              "docs/decisions/core-02-identity-is-declared-by-the-core.md: the prefs are the profile, read once",
              _page),
    Invariant("even", "the thread count is even, and at least 2",
              "a public dataset of real browser fingerprints, releases of 2025-03 to 2026-11: none of the 1,092 Windows machines under "
              "Firefox's userAgent has an odd count (the odd counts under Chrome's are Brave's, which reports a random "
              "one), and Windows 11 asks for 2 cores", _even),
    Invariant("family", "an integrated GPU comes with a thread count of a processor of its family",
              "scripts/tables/sources/integrated-gpu-processors.json: the processors of each GPU family, with their "
              "cores and threads, from a public database of GPU families and the processor lists of Wikipedia and "
              "Intel",
              _family_has_threads),
    Invariant("core-ultra", "no thread count that came with Core Ultra sits beside an older integrated Intel GPU",
              "the lists of Intel's processors (scripts/tables/sources/integrated-gpu-processors.json names them): of "
              "those with an integrated GPU, only Core Ultra has 10, 14, 18 or 22 threads", _core_ultra),
    Invariant("scale", "the scale is one Windows offers on that screen",
              "src/invisible_core/window_frame.py: Windows offers 100% to 500% in fixed steps, and on a screen only "
              "those that leave 800x600 effective pixels (win32kfull.sys and dxgkrnl.sys 10.0.26100.9974, by "
              "disassembly)", _scale),
    Invariant("css-size", "a page reads the panel divided by the scale it lives (60 / app units per device pixel), "
              "rounded half up",
              "retail Firefox 151 on Windows, 2026-10-08: a panel of 2048x1280 at 125% reports 1638x1024; retail 159, "
              "r14: a panel of 1600x1200 at 175% reports 907x680 (gfx/src/nsDeviceContext.cpp L52-55, L202-217)",
              _css_size),
    Invariant("work-area", "the work area is the whole width, and the height down to the taskbar of the declared "
              "Windows (48 pixels for the scale Windows names on Windows 11, rounded to device pixels) or the whole "
              "height when the taskbar hides",
              "retail Firefox 151 on Windows 11: the taskbar is 48 pixels for the scale Windows names, rounded to "
              "device pixels (84 at 1.75, measured on the raw captures of round r14; 108 at 2.25 by the same "
              "formula), and a page reads the difference after the conversion with the scale it lives, so "
              "availHeight is about 48 CSS pixels under height and not always exactly 48 (2880x1800 at 2.25: "
              "height 810, availHeight 761, by the same formula) "
              "(src/invisible_core/constants.py, TASKBAR_PX); the taskbar does not grow, \"Show smaller taskbar "
              "buttons\" shrinks its icons and not its height "
              "(https://www.windowscentral.com/microsoft/windows-11/how-to-use-smaller-icons-in-the-taskbar-for-windows-11); "
              "with \"Automatically hide the taskbar\" the work area is the whole screen "
              "(https://learn.microsoft.com/dotnet/api/system.windows.forms.screen.workingarea)", _work_area),
    Invariant("codecs", "AV1, WebM, MP4 and the WebM encoder are on",
              "modules/libpref/init/StaticPrefList.yaml of Firefox 159: media.av1.enabled, media.encoder.webm.enabled, "
              "media.webm.enabled and media.mp4.enabled are true, with no condition", _codecs),
    Invariant("msaa", "WebGL asks for 4 MSAA samples",
              "modules/libpref/init/StaticPrefList.yaml of Firefox 159: webgl.msaa-samples is 4", _msaa),
    Invariant("touch", "the touch points, the Touch interfaces and any-pointer: coarse tell one story",
              "docs/decisions/core-14-screen-scale-and-touch-are-declared-by-the-persona.md: a machine has a "
              "touchscreen on the three surfaces or on none", _touch),
    Invariant("render-seed", "the render-noise seed is one measured as clean, and not 0",
              "webgl_render_noise_seeds.json, the calibrated list; the engine reads 0 as spoofing off "
              "(maxTouchPoints, pointer and hover, the audio noise)", _render_seed),
    Invariant("history", "no site is in the browsing history twice",
              "browsing_history.json lists each site once, and a history is the set of the sites visited", _history),
    Invariant("quota", "the storage quota is the one the declared volume gives: a tenth of it, at least 10 MB and "
              "at most the 10 GiB group cap of Firefox",
              "src/invisible_core/data/retail/storage_quota.json (capture R37): the 10 GiB group cap, "
              "std::min(limit / 5, 10 GB) in dom/quota/ActorsParent.cpp, so a disk under 100 GiB gives less "
              "(tests/test_prefs.py)", _quota),
)


def prefs_read(profile: Profile) -> Dict[str, Any]:
    """The prefs of the engine for the profile, as the invariants read them. The zone and the language are any: no
    invariant reads them."""
    return translate_profile_to_prefs(profile, locale="en-US", timezone="America/New_York")


def _as_read(prefs: Mapping[str, Any]) -> Mapping[str, Any]:
    """The prefs as the invariants read them: the GPU a page reads is ONE pref (`WEBGL_PERSONA_PREF`), and the invariants name its renderer,
    its vendor and its integer parameters; they are taken out of it here, once."""
    if WEBGL_PERSONA_PREF not in prefs:
        return prefs
    gpu = parse_webgl_persona(prefs[WEBGL_PERSONA_PREF])
    return {**prefs, RENDERER: gpu["renderer"], VENDOR: gpu["vendor"], P + "webgl.int_params": gpu["int_params"]}


def broken_invariants(profile: Profile, prefs: Optional[Mapping[str, Any]] = None) -> List[Tuple[Invariant, str]]:
    """[(the invariant, the value of the machine that breaks it)]; empty on a possible machine. `prefs` are those of
    the profile unless a caller reads others."""
    read = _as_read(prefs_read(profile) if prefs is None else prefs)
    return [(i, value) for i in INVARIANTS for value in [i.broken(profile, read)] if value]


def _culprits(profile: Profile, pin: Mapping[str, object]) -> List[str]:
    """The pins that the machine is possible without, one at a time; all of them when none is alone (a pin that is
    one of several that must be given together, as a screen's width, height and scale, leaves no machine when it is
    taken out)."""
    out = []
    for key in pin:
        rest = {k: v for k, v in pin.items() if k != key}
        try:
            if not broken_invariants(generate.generate_profile(profile.seed, rest)):
                out.append(key)
        except ValueError:
            continue
    return out or list(pin)


def check_possible(profile: Profile, pin: Mapping[str, object]) -> None:
    """A ValueError when the machine that `pin` makes breaks an invariant. It names the pins the machine is possible
    without and each invariant with the value that breaks it. The machine of a seed with no pin keeps every invariant
    (`tests/test_no_seed_gives_an_impossible_value.py`), so a broken one comes from a pin."""
    try:
        broken = broken_invariants(profile)
    except ValueError:
        return  # the prefs refuse this profile, as they do where it is declared, with their own message
    if not broken:
        return
    moved = _culprits(profile, pin)
    named = ", ".join("%r: %r" % (key, pin[key]) for key in moved)
    what = "; ".join("%s (%s): %s" % (i.name, i.what, value) for i, value in broken)
    raise ValueError("pin%s %s break%s the invariant%s %s" % (
        "s" if len(moved) > 1 else "", named, "" if len(moved) > 1 else "s", "s" if len(broken) > 1 else "", what))
