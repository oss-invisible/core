"""No seed gives a value that no real machine has: the invariants of a seed's machine, each with its source (#419).

    python tests/_no_impossible_value.py wide     the 200,000 seeds of the judge's `wide`, in parallel

An invariant is a fact about a real Windows machine running Firefox that every seed keeps, whatever its tables weigh:
a vendor that is its renderer's, a thread count that a processor with that GPU has, a work area that ends at the
taskbar. It is read where a page reads it, in the prefs of the Windows engine (the Linux engine's differ by the
platform alone, which the judge holds), and on the two things the prefs carry only in part, the device and the
browsing history. `test_no_seed_gives_an_impossible_value.py` checks the 2,000 seeds of the gate and shows each
invariant red on a machine that breaks it; the `wide-judge` job of CI runs `wide`.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Optional

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent / "src"))  # the command reads this checkout, not the package that is installed

import _every_value_of_a_seed as judge  # noqa: E402
from invisible_core import _retail, _webgl_personas, generate_profile  # noqa: E402
from invisible_core._fpforge.generate import TABLES
from invisible_core._fpforge.profile import Profile  # noqa: E402
from invisible_core.window_frame import offers_scale  # noqa: E402

P = "zoom.stealth."
RENDERER, VENDOR, THREADS = P + "webgl.renderer", P + "webgl.vendor", P + "hw_concurrency"
SOURCES = HERE.parent / "scripts" / "tables" / "sources"

#: {family: {"ids": [...], "processors": [{"name", "cores", "threads"}]}}, the processors of each integrated GPU
#: family.
FAMILIES = json.loads((SOURCES / "integrated-gpu-processors.json").read_text(encoding="utf-8"))["families"]
#: {family: the thread counts its processors have}.
FAMILY_THREADS = {name: {p["threads"] for p in family["processors"]} for name, family in FAMILIES.items()}
#: {renderer: [device]}, the real devices of each renderer.
DEVICES = _webgl_personas._gfx_devices()
FAMILY = {d["label"]: d["family"] for devices in DEVICES.values() for d in devices}
#: The families of Core Ultra, and the thread counts that came to Intel's processors with it.
CORE_ULTRA = ("gen12-mtl", "gen12-arl", "gen12-lnl")
CORE_ULTRA_THREADS = (10, 14, 18, 22)
#: The taskbar of Windows 11, in CSS pixels at every scale.
TASKBAR_CSS = 48
QUOTA_MB = _retail.table("storage_quota")["quota_mb"]
CLEAN_RENDER_SEEDS = frozenset(o.value for o in TABLES["webgl_render_noise_seeds"].rows([]))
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


def _screen(prefs):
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
    if profile.gpu.device not in [d["label"] for d in DEVICES.get(prefs[RENDERER], [])]:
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


def _family_threads(profile, prefs):
    family = FAMILY.get(profile.gpu.device)
    if family and prefs[THREADS] not in FAMILY_THREADS.get(family, ()):
        return "%r threads with %s, of the family %s" % (prefs[THREADS], profile.gpu.device, family)


def _core_ultra(profile, prefs):
    family = FAMILY.get(profile.gpu.device) or ""
    if family.startswith("gen") and family not in CORE_ULTRA and prefs[THREADS] in CORE_ULTRA_THREADS:
        return "%d threads with %s, of the family %s" % (prefs[THREADS], profile.gpu.device, family)


def _scale(profile, prefs):
    width, height, scale = _screen(prefs)
    if not offers_scale(scale, width, height):
        return "%d%% on a screen of %dx%d" % (round(scale * 100), width, height)


def _css_size(profile, prefs):
    width, height, scale = _screen(prefs)
    read = (prefs[P + "screen.width"], prefs[P + "screen.height"])
    if read != (_half_up(width / scale), _half_up(height / scale)):
        return "a screen of %dx%d CSS pixels on a panel of %dx%d at %d%%" % (*read, width, height, round(scale * 100))


def _work_area(profile, prefs):
    width, height, scale = _screen(prefs)
    read = (prefs[P + "screen.avail_device_width"], prefs[P + "screen.avail_device_height"])
    if read != (width, height - _half_up(TASKBAR_CSS * scale)):
        return "a work area of %dx%d on a panel of %dx%d at %d%%" % (*read, width, height, round(scale * 100))


def _codecs(profile, prefs):
    off = [name for name in CODECS if prefs.get(name) is not True]
    return ("off: " + ", ".join(off)) if off else None


def _msaa(profile, prefs):
    samples = (prefs.get("webgl.msaa-samples"), profile.webgl.msaa_samples)
    if samples != (4, 4):
        return "%r samples in the pref, %r in the profile" % samples


def _quota(profile, prefs):
    if prefs.get(P + "storage.quota_mb") != QUOTA_MB:
        return "a quota of %r MB" % (prefs.get(P + "storage.quota_mb"),)


def _touch(profile, prefs):
    points, events = prefs[P + "max_touch_points"], prefs["dom.w3c_touch_events.enabled"]
    coarse = bool(prefs[P + "pointer.all"] & 1)
    if events != int(points > 0) or coarse != (points > 0):
        return "%d touch points, touch events %r, a coarse pointer %s" % (points, events, coarse)


def _render_seed(profile, prefs):
    seed = prefs.get(P + "fpp.hw_seed")
    if type(seed) is not int or seed <= 0 or seed not in CLEAN_RENDER_SEEDS:
        return "the render-noise seed %r" % (seed,)


def _history(profile, prefs):
    names = [site["name"] for site in profile.browsing_history]
    twice = sorted(name for name, times in collections.Counter(names).items() if times > 1)
    return ("twice: " + ", ".join(twice)) if twice else None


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
              "apify-fingerprint-datapoints, releases of 2025-03 to 2026-11: none of the 1,092 Windows machines under "
              "Firefox's userAgent has an odd count (the odd counts under Chrome's are Brave's, which reports a random "
              "one), and Windows 11 asks for 2 cores", _even),
    Invariant("family", "an integrated GPU comes with a thread count of a processor of its family",
              "scripts/tables/sources/integrated-gpu-processors.json: the processors of each GPU family, with their "
              "cores and threads, from gpu-db's families and the processor lists of Wikipedia and Intel",
              _family_threads),
    Invariant("core-ultra", "no thread count that came with Core Ultra sits beside an older integrated Intel GPU",
              "the lists of Intel's processors (scripts/tables/sources/integrated-gpu-processors.json names them): of "
              "those with an integrated GPU, only Core Ultra has 10, 14, 18 or 22 threads", _core_ultra),
    Invariant("scale", "the scale is one Windows offers on that screen",
              "src/invisible_core/window_frame.py: Windows offers 100% to 500% in fixed steps, and on a screen only "
              "those that leave 800x600 effective pixels (win32kfull.sys and dxgkrnl.sys 10.0.26100.9974, by "
              "disassembly)", _scale),
    Invariant("css-size", "a page reads the panel divided by the scale, rounded half up",
              "retail Firefox 151 on Windows, 2026-10-08: a panel of 2048x1280 at 125% reports 1638x1024", _css_size),
    Invariant("work-area", "the work area is the whole width, and the height down to a taskbar of 48 CSS pixels",
              "retail Firefox 151 on Windows 11: availHeight is 48 CSS pixels under height at every scale "
              "(src/invisible_core/constants.py, TASKBAR_PX)", _work_area),
    Invariant("codecs", "AV1, WebM, MP4 and the WebM encoder are on",
              "modules/libpref/init/StaticPrefList.yaml of Firefox 159: media.av1.enabled, media.encoder.webm.enabled, "
              "media.webm.enabled and media.mp4.enabled are true, with no condition", _codecs),
    Invariant("msaa", "WebGL asks for 4 MSAA samples",
              "modules/libpref/init/StaticPrefList.yaml of Firefox 159: webgl.msaa-samples is 4", _msaa),
    Invariant("quota", "the storage quota is the one of a retail Firefox on a large disk",
              "src/invisible_core/data/retail/storage_quota.json (capture R37): the 10 GiB group cap on a disk of 100 "
              "GiB or more", _quota),
    Invariant("touch", "the touch points, the Touch interfaces and any-pointer: coarse tell one story",
              "docs/decisions/core-14-screen-scale-and-touch-are-declared-by-the-persona.md: a machine has a "
              "touchscreen on the three surfaces or on none", _touch),
    Invariant("render-seed", "the render-noise seed is one measured as clean, and not 0",
              "webgl_render_noise_seeds.json, the calibrated list; the engine reads 0 as spoofing off "
              "(maxTouchPoints, pointer and hover, the audio noise)", _render_seed),
    Invariant("history", "no site is in the browsing history twice",
              "browsing_history.json lists each site once, and a history is the set of the sites visited", _history),
)


def machine(seed, pin=None):
    """(profile, the prefs of the Windows engine) of a seed, as the invariants read them."""
    profile = generate_profile(seed, pin=pin)
    return profile, judge._prefs(profile, "win32")


def impossible(seed):
    """[(the invariant's name, the value that breaks it)] for the machine of a seed; empty on a possible machine."""
    profile, prefs = machine(seed)
    return [(i.name, value) for i in INVARIANTS for value in [i.broken(profile, prefs)] if value]


def _chunk(seeds):
    return [(seed, name, value) for seed in seeds for name, value in impossible(seed)]


def sweep(seeds, jobs=1):
    """[(seed, the invariant's name, the value)] over the seeds; `jobs` None is one for each processor."""
    if jobs == 1:
        return _chunk(seeds)
    cuts = [seeds[i:i + 500] for i in range(0, len(seeds), 500)]
    with ProcessPoolExecutor(jobs) as pool:
        return [found for chunk in pool.map(_chunk, cuts) for found in chunk]


def wide():
    seeds = judge._seeds(200_000)
    found = sweep(seeds, jobs=None)
    seeds_of = collections.Counter(name for _, name, _ in found)
    for i in INVARIANTS:
        print("%-12s %s" % ("%d seeds" % seeds_of[i.name] if seeds_of[i.name] else "holds", i.what))
    for seed, name, value in found[:20]:
        print("    seed %d, %s: %s" % (seed, name, value))
    print("%d seeds, %d with an impossible value" % (len(seeds), len({seed for seed, _, _ in found})))
    return not found


if __name__ == "__main__":
    if sys.argv[1:] == ["wide"]:
        raise SystemExit(not wide())
    raise SystemExit(__doc__)
