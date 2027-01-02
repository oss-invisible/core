"""Every value a seed gives, as one sha256 per surface. `test_every_value_of_a_seed_is_held.py` holds the digests; this
module takes them, and is the command that takes them wider or says what moved:

    python tests/_every_value_of_a_seed.py wide                 200,000 seeds, in parallel, against their own digests
    python tests/_every_value_of_a_seed.py wide-as-before       the same, with the GPU pref put back as the three prefs of before, against the digests of before
    python tests/_every_value_of_a_seed.py against <checkout>   how many seeds differ from that checkout's, and in what

The 200,000 seeds are taken in intervals of 10,000, so several machines can share them: the digest of a surface over the
200,000 is the sha256 of the sha256 of each interval, in order. The wide judge of CI runs one piece on each machine and
one verdict over what the pieces wrote, red if the intervals are not every seed once:

    python tests/_every_value_of_a_seed.py wide-piece <wide|wide-as-before> <piece> <pieces> <out.json>
    python tests/_every_value_of_a_seed.py wide-verdict <wide|wide-as-before> <folder of the pieces' files>

It calls only what the rest of the package and its clients call (`generate_profile`, `translate_profile_to_prefs`,
`persona_cookies`, `network_to_declare`, `declared_position`, the hand as `Actions` builds it), so the generator can be
rebuilt under it (`generate_profile` here is the generator's loop: the package's refuses some of the pins below). And
it takes nothing the host decides: the prefs are asked for both engines whatever the host is, and the one path among
them is read from the package's folder.

The hand is read whole, so it is the one surface that depends on the system. Its plans compute with exp and cos, whose
last bit is the libm's, and Windows' and Linux' are not the same: over the 2,000 seeds of the gate the plans of 1,045
differ between the two, every difference a float within 32 units in the last place, which no page reads. The hand's
digests are held for each system, {sys.platform: digest}, and `on_this_system` reads the one of the system it runs on.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import random
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import fields, is_dataclass, replace
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent / "src"))  # the command reads this checkout, not the package that is installed

from invisible_core import translate_profile_to_prefs  # noqa: E402
from invisible_core.constants import UA_VERSION  # noqa: E402
# The loop of the generator and not `generate_profile` of the package, which refuses a pin that makes an impossible
# machine: the pins below hold what each pin reaches, the taskbar, a codec and the thread count among them.
from invisible_core._fpforge.generate import REGISTRY, generate_profile  # noqa: E402
from invisible_core._fpforge.pick import option, options_of, pick_option  # noqa: E402
from invisible_core._cookies import persona_cookies  # noqa: E402
from invisible_core._exit import Exit, Forms, UNMEASURED  # noqa: E402
from invisible_core._geoposition import declared_position  # noqa: E402
from invisible_core._webrtc_network import network_to_declare  # noqa: E402
from invisible_core.juggler import _behaviour as hand  # noqa: E402
from invisible_core.juggler.actions import Actions  # noqa: E402


def _seeds(count):
    """Small seeds, then the edges where a seed's arithmetic wraps, up to the last seed (a seed outside 0 .. 2**31 - 1 is
    refused, #419), then seeds as a session without one draws them. A longer list starts with the shorter one."""
    edges = [1_000_003, 2**31 - 1]
    drawn = random.Random(412)
    return [*range(1000), *edges, *(drawn.getrandbits(31) for _ in range(count - 1000 - len(edges)))]


SEEDS = _seeds(2_000)

#: Pins that the draws of other fields read (the GPU; the device, which the thread count is drawn for), one that keeps
#: the options that agree with it (the whole screen), two that replace a value (a codec, the thread count), and two
#: that other values are derived from (the taskbar, the gamma of the text).
PINS = {
    "no pin": {},
    "gpu.renderer": {"gpu.renderer": "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)"},
    "screen": {"screen.width": 2560, "screen.height": 1440, "screen.dpr": 1.0},
    "gpu.device": {"gpu.renderer": "ANGLE (Intel, Intel(R) HD Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)",
                   "gpu.device": "arl_6629"},
    "screen.taskbar_px": {"screen.taskbar_px": 60},
    "codec": {"codec.av1_enabled": False},
    "hardware.concurrency": {"hardware.concurrency": 6},
    "font": {"font.cleartype_gamma": 2200},
}

#: The eight values the render-noise seed was drawn from before it was any positive int32 of the seed's own stream. With this variable
#: set (or `AS_THREE`), every seed gets back the one of those eight it had, pinned: `values` then gives the bytes of before.
NOISE_AS_BEFORE = "EVERY_VALUE_OF_A_SEED_NOISE_SEED_OF_EIGHT"
EIGHT_NOISE_SEEDS = (5, 6, 9, 11, 16, 19, 20, 28)


#: With this variable set (or `AS_THREE`), the two codec prefs say HEVC as they did before it was "no" on every seed.
HEVC_AS_BEFORE = "EVERY_VALUE_OF_A_SEED_HEVC_DECODED"


def hevc_of_before(prefs):
    """The two codec prefs with HEVC decoded in software and hardware and its two rows of decodingInfo all true, as
    every seed declared it before it was "no" (test_codec_tables_are_retail_on_every_persona.py)."""
    prefs = dict(prefs)
    support = prefs["zoom.stealth.media.decode_support"].split(chr(10))
    support[support.index("video/hevc|no")] = "video/hevc|swhw"
    info = prefs["zoom.stealth.media.decoding_info"].split(chr(10))
    for family in ("hev1", "hvc1"):
        info[info.index("video/mp4|%s|000" % family)] = "video/mp4|%s|111" % family
    prefs["zoom.stealth.media.decode_support"] = chr(10).join(support)
    prefs["zoom.stealth.media.decoding_info"] = chr(10).join(info)
    return prefs


def noise_seed_of_before(seed):
    return pick_option(seed, "webgl.render_noise_seed", [option(value, 1) for value in EIGHT_NOISE_SEEDS])


def pins_of(seed, pins):
    pin = dict(PINS[pins])
    if os.environ.get(NOISE_AS_BEFORE) or os.environ.get(AS_THREE):
        pin["webgl.render_noise_seed"] = noise_seed_of_before(seed)
    return pin


LOCALE, ZONE, NOW = "en-US", "America/New_York", 1_700_000_000
#: An exit with IPv4 alone, measured on no form of destination and no stability: the WebRTC network of a direct launch.
EXIT = Exit(seen="198.51.100.7", v4="198.51.100.7", v6=None, udp=None, seen_error=None,
            forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None)
CITY = (40.7128, -74.006)
VIEWPORT, BOX = (1280.0, 720.0), (620.0, 240.0, 180.0, 40.0)


# ── the values ─────────────────────────────────────────────────────────────

#: The prefs of the times a page's call takes when the engine answers it (F447, F459), added after the GPU pref.
PLATFORM_AUTHENTICATOR_PREFS = ("zoom.stealth.webauthn.platform_authenticator",
                                "zoom.stealth.webauthn.uvpaa_first_ms", "zoom.stealth.webauthn.uvpaa_ms")
SPEECH_TIME_PREFS = ("zoom.stealth.speech.available_first_ms", "zoom.stealth.speech.available_ms")


#: The Firefox the digests held here were first taken with. It is written where the declared user agent carries the version
#: of the seal's Firefox, and nowhere else: a port of the engine, which changes that one text of that one pref, moves no
#: digest. The pref itself is held against the seal by `test_the_user_agent_carries_the_version_of_the_seal`.
HELD_FIREFOX = "159.0"


def with_the_held_firefox(prefs):
    prefs["general.useragent.override"] = prefs["general.useragent.override"].replace(UA_VERSION, HELD_FIREFOX)
    return prefs


def _prefs(profile, platform):
    with mock.patch.object(sys, "platform", platform):
        prefs = with_the_held_firefox(translate_profile_to_prefs(profile, locale=LOCALE, timezone=ZONE))
    prefs["zoom.stealth.branding.archive"] = prefs["zoom.stealth.branding.archive"].rpartition("/invisible_core/")[2]
    if os.environ.get(HEVC_AS_BEFORE) or os.environ.get(AS_THREE):
        prefs = hevc_of_before(prefs)
    if not os.environ.get(AS_THREE):
        return prefs
    prefs = with_the_stream_wait_of_before(prefs)
    prefs = {k: v for k, v in as_before_the_prefs_added_last(prefs).items() if k not in PLATFORM_AUTHENTICATOR_PREFS + SPEECH_TIME_PREFS}
    prefs = without_the_data_of_engine_162(prefs)
    before = with_the_fonts_of_before(prefs_of_before(without_the_windows_build_prefs(prefs_before_the_finale(prefs))))
    return with_the_ladder_of_before(lambda profile, platform: before)(profile, platform)


#: The prefs added after the GPU pref so that a Linux build behaves as the Windows one (F127, F128, F132, F176): the same value for every seed.
WINDOWS_BUILD_PREFS = (
    "middlemouse.paste", "middlemouse.scrollbarPosition", "general.autoScroll", "clipboard.autocopy", "middlemouse.openNewWindow",
    "layout.scrollbars.click_and_hold_track.continue_to_end", "slider.snapMultiplier",
    "full-screen-api.transition-duration.enter", "full-screen-api.transition-duration.leave", "gfx.font_loader.delay",
    "content.sink.pending_event_mode", "dom.webgpu.service-workers.enabled",
    "browser.cache.disk.smart_size.enabled", "browser.cache.disk.capacity", "browser.cache.memory.capacity",
)


def without_the_windows_build_prefs(prefs):
    """The prefs without `WINDOWS_BUILD_PREFS`, each of which has to be there: a name that is not puts nothing back."""
    prefs = dict(prefs)
    for name in WINDOWS_BUILD_PREFS:
        del prefs[name]
    return prefs


#: The prefs one build of Firefox has and the other does not, declared with the value of the Windows one (F374 and its class): the same value
#: for every seed.
ONE_BUILD_PREFS = (
    "browser.drag_out_of_frame_style", "helpers.global_mime_types_file", "helpers.private_mime_types_file",
    "network.tcp.keepalive.probe_count", "network.http.http3.max_gso_segments",
)


#: The pref added after the prefs of the engine of 162: the report period of the mouse, the same value for every seed.
REPORT_PERIOD_PREF = "zoom.stealth.input.report_period_ms"


def without_the_report_period(prefs):
    """The prefs without `REPORT_PERIOD_PREF`, which has to be there. Every digest of before is taken without it."""
    prefs = dict(prefs)
    del prefs[REPORT_PERIOD_PREF]
    return prefs


#: The prefs added last: what a profile already in use holds, so that no bar of its second launch covers the page (F508).
#: The same value for every seed.
PROFILE_IN_USE_PREFS = ("browser.startup.couldRestoreSession.count", "security.sandbox.warn_unprivileged_namespaces")


def without_the_prefs_of_a_profile_in_use(prefs):
    """The prefs without `PROFILE_IN_USE_PREFS`, each of which has to be there. Every digest of before is taken without them."""
    prefs = dict(prefs)
    for name in PROFILE_IN_USE_PREFS:
        del prefs[name]
    return prefs


#: The pref of the rollout of Firefox that streams a fetch upload, declared so that the first page reads what the retail reads:
#: the same value for every seed.
UPLOAD_STREAMING_PREF = "dom.fetch.streaming_upload"


def without_the_upload_streaming_rollout(prefs):
    """The prefs without `UPLOAD_STREAMING_PREF`, which has to be there. Every digest of before is taken without it."""
    prefs = dict(prefs)
    del prefs[UPLOAD_STREAMING_PREF]
    return prefs


#: The pref the core no longer declares: it made the DevTools debugger of the engine return before it attached to a page.
#: The same value, true, for every seed.
FORCE_DETACH_PREF = "zoom.stealth.debugger.force_detach"


def with_the_forced_detach(prefs):
    """The prefs with `FORCE_DETACH_PREF`, which has to be missing. Every digest of before is taken with it."""
    assert FORCE_DETACH_PREF not in prefs
    return {**prefs, FORCE_DETACH_PREF: True}


def as_before_the_prefs_added_last(prefs):
    """The prefs as every digest of before was taken: without the report period, the profile in use and the upload streaming
    rollout, and with the forced detach."""
    return with_the_forced_detach(without_the_report_period(without_the_prefs_of_a_profile_in_use(without_the_upload_streaming_rollout(prefs))))


def without_the_one_build_prefs(prefs):
    """The prefs without `ONE_BUILD_PREFS`, each of which has to be there."""
    prefs = dict(prefs)
    for name in ONE_BUILD_PREFS:
        del prefs[name]
    return prefs


def without_the_data_of_engine_162(prefs):
    """The prefs without what reading Firefox 162.0.2 changed in them: the build has compression dictionaries on by
    itself, so the core declares that rollout no more; the release has one graphics feature more,
    WEBRENDER_ANGLE_GL, on in the row of every card; and its version is shown a notice of the updated privacy terms,
    so the core declares it as seen, with a later time of acceptance and the first acceptance beside it. Each has to be
    there to be taken back."""
    prefs = dict(prefs)
    assert prefs["termsofuse.acceptedDate"] == "1797336000000"
    prefs["termsofuse.acceptedDate"] = "1785573000000"
    del prefs["termsofuse.firstAcceptedDate"]
    assert "network.http.dictionaries.enable" not in prefs
    prefs["network.http.dictionaries.enable"] = True
    name = "zoom.stealth.gfx.feature_status"
    features = prefs[name].split(",")
    features.remove("WEBRENDER_ANGLE_GL|1")
    prefs[name] = ",".join(features)
    return prefs


#: When this variable is set, the prefs are the ones of before the GPU a page reads became ONE pref, without the prefs added since: `wide-as-before` sets it, and the processes of the pool inherit it.
AS_THREE = "EVERY_VALUE_OF_A_SEED_GPU_PREF_AS_THREE"


def prefs_of_before(prefs):
    """The prefs as they were named before: the GPU as three prefs, and the quota in place of the volume it gives."""
    from invisible_core.prefs.desktop import quota_of_volume_kib
    prefs = gpu_pref_as_three(prefs)
    prefs["zoom.stealth.storage.quota_mb"] = quota_of_volume_kib(prefs.pop("zoom.stealth.storage.disk_capacity_kib"))
    return prefs


#: The disk sizes and their weights before the capacity of the C: drive gave them: the total drive space of a PC in the
#: Steam survey, every disk added up (2000 GB on 48.8% of the seeds).
DISK_SIZES_BEFORE = ((256, 0.053707), (512, 0.205411), (1000, 0.126052), (1024, 0.126052), (2000, 0.488778))


def tables_with_the_disk_of_before():
    """The generator's tables with the disk sizes of before in place of today's."""
    from invisible_core._fpforge import generate as generator
    before = {(): options_of("disk_sizes", DISK_SIZES_BEFORE)}
    return {**generator.TABLES, "disk_sizes": replace(generator.TABLES["disk_sizes"], options=before)}


#: The Windows versions of the capture on Firefox 159, from before the data was captured on the versions of the engine, 162.
WINDOWS_VERSIONS_OF_159 = Path(__file__).resolve().parent / "data" / "windows_versions_of_159.json"


def tables_with_the_windows_versions_of_159(tables):
    """`tables` with the Windows versions of before in place of today's, and a row of the platform authenticator for each
    of them (its options are the same in every row)."""
    from invisible_core._fpforge import tables as table_files
    versions = table_files.parse("windows_versions", json.loads(WINDOWS_VERSIONS_OF_159.read_bytes()))
    authenticator = tables["platform_authenticator"]
    options, = set(authenticator.options.values())
    return {**tables, "windows_versions": versions,
            "platform_authenticator": replace(authenticator, options={(o.text,): options for o in versions.options[()]})}


#: The output latency of every seed before it was drawn from the seed.
LATENCY_BEFORE_ITS_DRAW = 20


def av1_of_before(prefs):
    """The two codec prefs with AV1 decoded in hardware by every card, which they said before they followed the card
    (F136, 6ee54375; data/machine/video_decode.json)."""
    prefs = dict(prefs)
    support = prefs["zoom.stealth.media.decode_support"]
    if support.split(chr(10))[-1].split("|") == ["video/av1", "sw"]:
        prefs["zoom.stealth.media.decode_support"] = support[:-len("sw")] + "swhw"
    prefs["zoom.stealth.media.decoding_info"] = prefs["zoom.stealth.media.decoding_info"].replace("|av01|110", "|av01|111")
    return prefs


def gpu_pref_as_three(prefs):
    """The prefs with `zoom.stealth.webgl.persona` put back as the three it replaced (`.renderer`, `.vendor`, `.int_params`),
    with the `force_srgb` pref the core wrote until the engine declared the output colour profile, with the output latency
    before it was drawn, without the two bounds of the start delay, which did not exist, and without the two prefs of the
    minimum track size, which the core declared after (their values: tests/test_window_frame_formulas.py).
    The two pointer capabilities get back the names they had before Firefox's prefs carried them (a3886f47).
    So do the sample rate, under its name before Firefox's pref (61039d29), the audio noise switch, off and gone with
    the noise (b7edc1ca), and the overrides of the baseline protection without the motion sensors (333e1224).
    The card decoding AV1 in hardware is put back too, which the two codec prefs said before they followed the card
    (data/machine/video_decode.json)."""
    from invisible_core._webgl_personas import PERSONA_RECORD_KEYS, WEBGL_PERSONA_PREF, parse_webgl_persona
    prefs = dict(prefs)
    prefs["gfx.color_management.force_srgb"] = True
    for name in ("zoom.stealth.screen.min_track_width", "zoom.stealth.screen.min_track_height"):
        del prefs[name]
    gpu = parse_webgl_persona(prefs.pop(WEBGL_PERSONA_PREF))
    prefs.update(zip(PERSONA_RECORD_KEYS, (gpu["renderer"], gpu["vendor"], gpu["int_params"])))
    prefs["zoom.stealth.audio.output_latency_ms"] = LATENCY_BEFORE_ITS_DRAW
    del prefs["zoom.stealth.audio.start_delay_min_ms"], prefs["zoom.stealth.audio.start_delay_max_ms"]
    for part in ("primary", "all"):
        prefs["zoom.stealth.pointer." + part] = prefs.pop("ui.%sPointerCapabilities" % part)
    prefs["zoom.stealth.audio.sample_rate"] = prefs.pop("media.cubeb.force_sample_rate")
    prefs["zoom.stealth.audio.fp_noise"] = False
    name = "privacy.baselineFingerprintingProtection.overrides"
    assert prefs[name].endswith(",+DeviceSensors"), prefs[name]
    prefs[name] = prefs[name][:-len(",+DeviceSensors")]
    return av1_of_before(prefs)


#: The generic-family table the core declared until the 78, as the pref `zoom.stealth.fonts.generics` and the profile field `hardware.generics`: the
#: CSS generics now come from the Windows font prefs of the engine's all.js. Kept here only to find the digests of before again: it was the same for
#: every seed.
GENERICS = chr(10).join([
    "-moz-default||Arial",
    "cursive||Comic Sans MS",
    "serif|x-math|Cambria Math",
    "sans-serif|ja|Yu Gothic UI",
    "serif|ja|Yu Gothic UI",
    "monospace|ja|Yu Gothic UI",
    "sans-serif|ko|Malgun Gothic",
    "serif|ko|Malgun Gothic",
    "monospace|ko|Malgun Gothic",
    "sans-serif|zh-CN|Microsoft YaHei UI",
    "serif|zh-CN|Microsoft YaHei UI",
    "monospace|zh-CN|Microsoft YaHei UI",
    "sans-serif|zh-TW|Microsoft JhengHei UI",
    "serif|zh-TW|Microsoft JhengHei UI",
    "monospace|zh-TW|Microsoft JhengHei UI",
    "sans-serif|zh-HK|Microsoft JhengHei UI",
    "serif|zh-HK|Microsoft JhengHei UI",
    "monospace|zh-HK|Microsoft JhengHei UI",
    "serif||Times New Roman",
    "sans-serif||Arial",
    "monospace||Consolas",
])


#: The font manifest the core declared until the 78, when it listed the fonts of an older Windows: the same for every seed. Kept only to find the
#: digests of before again.
MANIFEST_BEFORE = (HERE / "_font_manifest_before.list").read_bytes().decode("utf-8")


def with_the_fonts_of_before(prefs):
    """The prefs with the generic-family table and the font manifest of before put back."""
    return dict(prefs, **{"zoom.stealth.fonts.generics": GENERICS, "zoom.stealth.fonts.manifest": MANIFEST_BEFORE})


#: The families of the variable fonts as the manifest listed them before F357, one face over the whole weight and width range of each file.
_FACE_OF_BAHNSCHRIFT = "|bahnschrift.ttf|0|300|700|75|100|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102".lstrip("|")
_FACE_OF_SEGOE_VARIABLE = "SegUIVar.ttf|0|300|700|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102"
_FACES_OF_SITKA = ["SitkaVF-Italic.ttf|0|400|700|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112",
                   "SitkaVF.ttf|0|400|700|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112"]


def manifest_before_the_optical_names(manifest):
    """The font manifest as it was before F357, the same for every seed: the families are those of the named instances of the variable fonts, one face for each
    weight and width, in place of one family with the whole range, and the optical sizes of Sitka and Segoe UI Variable were aliases of the family."""
    header = "#   reference Windows (windows-font-source.json), Mozilla's sDirectWriteSubs\n#   and the localized names of the bundled fonts (name table, UTF-8).\n"
    assert manifest.count(header) == 1
    manifest = manifest.replace(header, "#   reference Windows (windows-font-source.json), Mozilla's sDirectWriteSubs,\n"
                                        "#   the optical sizes of the bundled variable fonts and their localized names\n"
                                        "#   (name table, UTF-8).\n")
    blocks = re.split(r"(?m)^(?=F\|)", manifest)
    put = {"Bahnschrift": "F|Bahnschrift\nf|%s\n" % _FACE_OF_BAHNSCHRIFT,
           "Segoe UI Variable Display": "F|Segoe UI Variable\nf|%s\n" % _FACE_OF_SEGOE_VARIABLE,
           "Segoe UI Variable Small": "", "Segoe UI Variable Text": "",
           "Sitka Banner": "F|Sitka\n" + "".join("f|%s\n" % f for f in _FACES_OF_SITKA),
           "Sitka Display": "", "Sitka Heading": "", "Sitka Small": "", "Sitka Subheading": "",
           "Sitka Text": "F|Sitka Text\n" + "".join("f|%s\n" % f for f in _FACES_OF_SITKA)}
    names = [b[2:b.index("\n")] if b.startswith("F|") else "" for b in blocks]
    assert sorted(n for n in names if n in put) == sorted(put), names
    manifest = "".join(put.get(n, b) for n, b in zip(names, blocks))
    rows = [("Segoe UI Variable %s" % s, "Segoe UI Variable") for s in ("Display", "Small", "Text")]
    rows += [("Sitka %s" % s, "Sitka") for s in ("Banner", "Display", "Heading", "Small", "Subheading")]
    assert manifest.count("\nA|Small Fonts|") == 1
    return manifest.replace("\nA|Small Fonts|", "".join("\nA|%s|%s" % row for row in rows) + "\nA|Small Fonts|")


def prefs_with_the_manifest_of_before_the_optical_names(prefs):
    name = "zoom.stealth.fonts.manifest"
    return dict(prefs, **{name: manifest_before_the_optical_names(prefs[name])})


def manifest_before_the_localized_names(manifest):
    """The font manifest without what `e7da90bb` gave it, the same for every seed: the seven optical-size aliases of
    Sitka and Segoe UI Variable, the names the bundled files declare in other languages (the only rows that are not
    ascii), and the two lines of the header that say so. What came after it goes first: the instances of the variable fonts."""
    manifest = manifest_before_the_optical_names(manifest)
    header = ("#   the optical sizes of the bundled variable fonts and their localized names\n"
              "#   (name table, UTF-8).\n")
    assert manifest.count(header) == 1
    manifest = manifest.replace(header, "#   and the optical sizes of the bundled variable fonts.\n")
    optical = ["A|Segoe UI Variable %s|Segoe UI Variable" % s for s in ("Display", "Small")]
    optical += ["A|Sitka %s|Sitka" % s for s in ("Banner", "Display", "Heading", "Small", "Subheading")]
    rows = manifest.split("\n")
    assert all(rows.count(row) == 1 for row in optical), optical
    return "\n".join(row for row in rows if row not in optical and not (row.startswith("A|") and not row.isascii()))


def prefs_with_the_manifest_of_before_the_localized_names(prefs):
    name = "zoom.stealth.fonts.manifest"
    return dict(prefs, **{name: manifest_before_the_localized_names(prefs[name])})


#: The coverage ladder the core declared until the engine stopped reading one (the text rasterizer computes the edge from
#: the declared gamma and contrast): the pref `zoom.stealth.text.coverage_ladder` and the profile field `font.alpha_ladder`,
#: the 17 levels of a (gamma, contrast) key. Kept here only to find the digests of before again, for the two keys the
#: seeds of the gate declare: the one of every persona, and the gamma 2200 of the pin set "font".
LADDERS_BEFORE = {
    (1800, 100): (0, 18, 35, 53, 70, 87, 104, 121, 138, 153, 169, 185, 200, 215, 230, 243, 255),
    (2200, 100): (0, 15, 29, 44, 59, 74, 89, 105, 120, 135, 151, 167, 183, 200, 217, 235, 255),
}
LADDER_PREF = "zoom.stealth.text.coverage_ladder"


def with_the_ladder_of_before(prefs_of):
    """`prefs_of` with the coverage ladder Windows had before 400ad180 put back: the one of the declared ClearType, which
    the Linux engine took too, until the engine stopped reading the pref."""
    def prefs(profile, platform):
        ladder = LADDERS_BEFORE[(profile.font.cleartype_gamma, profile.font.cleartype_contrast)]
        return dict(prefs_of(profile, platform), **{LADDER_PREF: ",".join(str(v) for v in ladder)})
    return prefs


def manifest_before_the_finale(manifest):
    """The font manifest as it was before two changes of the fonts, both the same for every seed: Candara Light said
    weight 400 (c6a4230a declares the 300 DirectWrite gives it), and the seven optical-size aliases retail does not
    resolve were listed (0d81955d)."""
    manifest = manifest_before_the_localized_names(manifest)
    manifest, weights = re.subn(r"(?m)^(f\|Candarali?\.ttf\|0)\|300\|300\|", r"\1|400|400|", manifest)
    assert weights == 4, weights
    for before, rows in (("A|Segoe UI Variable Text|", [("Segoe UI Variable %s" % s, "Segoe UI Variable") for s in ("Display", "Small")]),
                         ("A|Small Fonts|", [("Sitka %s" % s, "Sitka") for s in ("Banner", "Display", "Heading", "Small", "Subheading")])):
        assert manifest.count("\n" + before) == 1, before
        manifest = manifest.replace("\n" + before, "".join("\nA|%s|%s" % row for row in rows) + "\n" + before)
    return manifest


def prefs_before_the_finale(prefs):
    """The prefs with what the last changes of the 78 did taken back, each the same for every seed or a formula of
    the panel and the scale that no draw enters:

    - b417843f declares the two bars of the restored browser window (`screen.normal_ui`, `screen.compact_ui`);
    - adecef47 declares the touch points with Firefox's pref in place of ours, 0 both;
    - b22e410f takes the readback noise out: no edge tolerance, no switch of the pixel substitution;
    - 40b96da5 and 17de0bc8 load the other family names at birth (`gfx.font_loader.delay` 0 in place of 60000);
    - the two changes of the fonts (`manifest_before_the_finale`).

    What came after them goes first: the prefs of one build (`ONE_BUILD_PREFS`)."""
    prefs = without_the_one_build_prefs(prefs)
    for name in ("zoom.stealth.screen.normal_ui", "zoom.stealth.screen.compact_ui", "dom.maxtouchpoints.testing.value"):
        del prefs[name]
    prefs["zoom.stealth.max_touch_points"] = 0
    prefs["zoom.stealth.canvas.edge_tolerance"] = 4
    prefs["zoom.stealth.canvas.substitute_pixels"] = True
    prefs["gfx.font_loader.delay"] = 60000
    prefs["zoom.stealth.fonts.manifest"] = manifest_before_the_finale(prefs["zoom.stealth.fonts.manifest"])
    return prefs


def _hand(seed):
    """Who the two hands of a session are, and one plan from every stream they draw from. The acts are numbered as a
    page numbers them, and the page is a popup, because the number of a popup comes out of the seeds' mixer too."""
    acts = hand.PageActs(hand.popup_number(0, 1))
    session = Actions(None, "judge", None, None, acts=acts, session_seed=seed)
    pointer, typist, latency, motion = (session.pointer_persona, session.typing_persona, session.input_latency,
                                        session.motion)

    def render(start, end, *, kind, lead_ms, bounds=None, target_w=None):
        return hand.steps_from_waypoints(motion.path(*start, *end, target_w=target_w), kind=kind, lead_ms=lead_ms,
                                         bounds=bounds)

    at = hand.initial_pointer(seed, VIEWPORT)
    plans = {
        "origin": at,
        "idle": hand.plan_idle(seed, pointer, at, VIEWPORT, 8000.0, nonce=acts.next("idle"), render=render),
        "scroll": hand.plan_scroll(seed, pointer, at, VIEWPORT, ticks=3, nonce=acts.next("scroll"), render=render),
        "approach": hand.plan_approach(seed, pointer, at, BOX, VIEWPORT, nonce=acts.next("approach"), render=render),
        "aimless": hand.plan_aimless_move(seed, pointer, at, VIEWPORT, avoid=[BOX], nonce=acts.next("aimless"),
                                          render=render),
        "click": hand.plan_click(pointer, 2, nonce=acts.next("click")),
        "press": hand.plan_press_settle(pointer, nonce=acts.next("press-settle")),
        "typing": hand.plan_typing("A hand, 12", typist, nonce=acts.next("typing")),
        "shift": hand.plan_shift(typist, 2, nonce=acts.next("typing-shift")),
        "hesitation": hand.plan_hesitation(typist, "field", nonce=acts.next("field")),
        "latency": latency.draw(acts.next("latency")),
        # The two draws for the keys nobody timed (`Keyboard._emit`): a key's dwell, and a lead with a lag.
        "typing-chord": [hand.plan_typing("x", typist, nonce=acts.next("typing-chord"), act="typing-chord"),
                         hand.plan_shift(typist, 1, nonce=acts.next("typing-chord"), act="typing-chord")],
    }
    return {"pointer": pointer, "typist": typist, "latency": latency, "style": motion.style,
            "plans": _plain(plans)}


#: The two ends of the time the silent output took to open before F554 gave every opening a card's time: the same for every seed.
STREAM_WAIT_OF_BEFORE = {"audio.start_delay_min_ms": 137, "audio.start_delay_max_ms": 552}


def with_the_stream_wait_of_before(prefs):
    """The prefs with `STREAM_WAIT_OF_BEFORE` put back. Each pref has to be there: a name that is not puts nothing back."""
    prefs = dict(prefs)
    for field_name, value in STREAM_WAIT_OF_BEFORE.items():
        name = "zoom.stealth." + field_name
        if name not in prefs:
            raise KeyError(name)
        prefs[name] = value
    return prefs


def _field(profile, f):
    return getattr(getattr(profile, f.group), f.name) if f.group else getattr(profile, f.name)


def values(seed, pins="no pin"):
    """{surface: its value} for a seed. The fields are read from their declarations: with no pin each is a surface of
    its own, so a red names the field, with the prefs of the Linux engine, which differ from Windows' by the platform
    alone, and what a seed gives outside its profile; with a pin the fields are one surface, the profile."""
    profile = generate_profile(seed, pin=pins_of(seed, pins))
    fields = {f.key: _field(profile, f) for f in REGISTRY.fields}
    out = {"prefs": _prefs(profile, "win32")}
    if pins == "no pin":
        out.update(fields)
        out["prefs on Linux"] = _prefs(profile, "linux")
        out["cookies"] = persona_cookies(profile, LOCALE, now=NOW)
        out["hand"] = _hand(seed)
        out["webrtc"] = network_to_declare(seed, EXIT, proxy=None)
        out["geoposition"] = declared_position(seed, *CITY)
    else:
        out["profile"] = fields
    return {surface: _plain(value) for surface, value in out.items()}


def _plain(value):
    """What JSON writes without losing a type: a dataclass by its fields, a tuple told apart from a list."""
    if is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, dict):
        return {key: _plain(v) for key, v in value.items()}
    if isinstance(value, (list, tuple)):
        plain = [_plain(v) for v in value]
        return plain if isinstance(value, list) else {"tuple": plain}
    return value


def on_this_system(held):
    """{surface: digest} of the system this runs on, from digests that are the same everywhere or held for each system
    ({sys.platform: digest}, the hand's). A system with no digest of its own reads None, which matches no digest."""
    return {surface: digest.get(sys.platform) if isinstance(digest, dict) else digest for surface, digest in held.items()}


# ── the digests ────────────────────────────────────────────────────────────

def _chunk(seeds, pins):
    """{surface: the sha256 of every seed, one after the other}. 1, 1.0, true and "1" are four texts, as they are four
    prefs; the keys are sorted, because an order is no value."""
    out = {}
    for seed in seeds:
        for surface, value in values(seed, pins).items():
            text = json.dumps(value, sort_keys=True).encode("ascii")
            out.setdefault(surface, []).append(hashlib.sha256(text).digest())
    return {surface: b"".join(shas) for surface, shas in out.items()}


def _each(seeds, pins, jobs=None):
    if jobs == 1:
        return _chunk(seeds, pins)
    cuts = [seeds[i:i + 100] for i in range(0, len(seeds), 100)]
    with ProcessPoolExecutor(jobs) as pool:
        chunks = list(pool.map(_chunk, cuts, [pins] * len(cuts)))
    return {surface: b"".join(chunk[surface] for chunk in chunks) for surface in chunks[0]}


def digests(seeds, pins="no pin", jobs=1):
    """{surface: the sha256 of the sha256 of every seed, in order}, the same for any number of jobs (None: one for each
    processor)."""
    return {surface: hashlib.sha256(shas).hexdigest() for surface, shas in _each(seeds, pins, jobs).items()}


# ── the command ────────────────────────────────────────────────────────────

WIDE_SEEDS = 200_000
INTERVAL = 10_000
INTERVALS = WIDE_SEEDS // INTERVAL
MODES = ("wide", "wide-as-before")


def piece_of(piece, pieces):
    """The intervals of piece `piece` (from 0) of `pieces`: contiguous, and each interval in one piece."""
    if not 0 <= piece < pieces:
        raise SystemExit("there is no piece %d of %d" % (piece, pieces))
    return range(INTERVALS * piece // pieces, INTERVALS * (piece + 1) // pieces)


def interval_seeds(seeds, index):
    return seeds[index * INTERVAL:(index + 1) * INTERVAL]


def write_record(out, judged, intervals):
    """What a piece writes: what it judged and {interval: entry}."""
    Path(out).write_text(json.dumps({"judged": judged, "intervals": intervals}), encoding="ascii")


def covered(folder, judged):
    """[the entry of every interval, in order] from the files under `folder`. Red unless each of the 200,000 seeds was
    judged exactly once: every interval from 0 is in one file, no other one is, and each says it hashed its seeds."""
    seen = {}
    for path in sorted(Path(folder).rglob("*.json")):
        record = json.loads(path.read_text(encoding="ascii"))
        if record["judged"] != judged:
            raise SystemExit("%s judged %s, not %s" % (path, record["judged"], judged))
        for index, entry in record["intervals"].items():
            if int(index) in seen:
                raise SystemExit("the seeds of interval %s were judged twice" % index)
            seen[int(index)] = entry
    missing = sorted(set(range(INTERVALS)) - seen.keys())
    if missing or len(seen) != INTERVALS:
        raise SystemExit("not the %d intervals of %d seeds: missing %s, unknown %s"
                         % (INTERVALS, WIDE_SEEDS, missing, sorted(seen.keys() - set(range(INTERVALS)))))
    short = [index for index in range(INTERVALS) if seen[index]["seeds"] != INTERVAL]
    if short:
        raise SystemExit("intervals %s did not judge their %d seeds" % (short, INTERVAL))
    return [seen[index] for index in range(INTERVALS)]


def joined(entries):
    """{surface: the sha256 of the sha256 of each interval, in order}."""
    surfaces = entries[0]["digests"].keys()
    if any(entry["digests"].keys() != surfaces for entry in entries):
        raise SystemExit("the intervals do not have the same surfaces")
    return {surface: hashlib.sha256(b"".join(bytes.fromhex(entry["digests"][surface]) for entry in entries)).hexdigest()
            for surface in surfaces}


def wide_intervals(mode, indexes, jobs=None):
    """{interval: {"seeds": how many were hashed, "digests": {surface: sha256}}}; `wide-as-before` puts the GPU pref, the generic-family table and the font manifest back."""
    if mode not in MODES:
        raise SystemExit("%r is none of %s" % (mode, ", ".join(MODES)))
    if mode == "wide-as-before":
        os.environ[AS_THREE] = "1"
    seeds = _seeds(WIDE_SEEDS)
    out = {}
    for index in indexes:
        shas = _each(interval_seeds(seeds, index), "no pin", jobs)
        out[index] = {"seeds": min(len(v) for v in shas.values()) // 32,
                      "digests": {surface: hashlib.sha256(v).hexdigest() for surface, v in shas.items()}}
    return out


def wide_compare(mode, got):
    """True where the digests of the 200,000 seeds are the held ones; prints each surface."""
    import test_every_value_of_a_seed_is_held as held_by
    if mode == "wide":
        held = on_this_system(held_by.HELD_WIDE)
        for surface, digest in got.items():
            print("%-15s %s  %s" % (surface, digest, "as held" if held.get(surface) == digest else "MOVED"))
        return got == held
    held = on_this_system(held_by.BEFORE_THE_GPU_PREF_WIDE)
    for surface in held:
        print("%-15s %s  %s" % (surface, got[surface], "as before" if got[surface] == held[surface] else "MOVED"))
    return all(got[surface] == digest for surface, digest in held.items())


def wide_whole(mode):
    entries = wide_intervals(mode, range(INTERVALS))
    return wide_compare(mode, joined([entries[index] for index in range(INTERVALS)]))


def each():
    """{pin set: {surface: the sha256 of every seed of the gate, in hex}}."""
    return {pins: {surface: shas.hex() for surface, shas in _each(SEEDS, pins).items()} for pins in PINS}


def against(checkout):
    """For each pin set and surface, how many seeds differ from another checkout's, and the values of the first one."""
    source = Path(checkout).resolve() / "src"
    if not (source / "invisible_core").is_dir():
        raise SystemExit("%s is not a checkout of this repository" % checkout)

    def there(call):
        code = ("import json, sys; sys.path[:0] = [%r, %r]; import _every_value_of_a_seed as judge; "
                "print(json.dumps(judge.%s))" % (str(source), str(HERE), call))
        return json.loads(subprocess.run([sys.executable, "-c", code], check=True, stdout=subprocess.PIPE).stdout)

    ours, theirs = each(), there("each()")
    for pins in PINS:
        for surface, a in ours[pins].items():
            b = theirs[pins][surface]
            moved = [seed for i, seed in enumerate(SEEDS) if a[64 * i:64 * i + 64] != b[64 * i:64 * i + 64]]
            if moved:
                print("%s, %s: %d of %d seeds. The first is %d:" % (pins, surface, len(moved), len(SEEDS), moved[0]))
                _show(values(moved[0], pins)[surface], there("values(%r, %r)" % (moved[0], pins))[surface])
    if ours == theirs:
        print("every value of %d seeds is the same" % len(SEEDS))
    return ours == theirs


def _show(here, there):
    """The values that differ, each from a little before the first character that does."""
    here, there = _flat(here), _flat(there)
    paths = sorted(path for path in here.keys() | there.keys() if here.get(path) != there.get(path))
    for path in paths[:20]:
        a, b = here.get(path, "nothing"), there.get(path, "nothing")
        start = max(0, len(os.path.commonprefix([a, b])) - 20)
        print("    %s: here %.80s, there %.80s" % (path, a[start:], b[start:]))
    if len(paths) > 20:
        print("    and %d more" % (len(paths) - 20))


def _flat(value, at=""):
    """{path: text} of every value inside `value`."""
    if isinstance(value, (dict, list)) and value:
        parts = value.items() if isinstance(value, dict) else enumerate(value)
        return {path: text for key, part in parts for path, text in _flat(part, "%s/%s" % (at, key)).items()}
    return {at: json.dumps(value)}


if __name__ == "__main__":
    if sys.argv[1:] in [[mode] for mode in MODES]:
        raise SystemExit(not wide_whole(sys.argv[1]))
    if sys.argv[1:2] == ["wide-piece"] and len(sys.argv) == 6:
        mode, piece, pieces, out = sys.argv[2:]
        write_record(out, mode, wide_intervals(mode, piece_of(int(piece), int(pieces))))
        raise SystemExit(0)
    if sys.argv[1:2] == ["wide-verdict"] and len(sys.argv) == 4:
        raise SystemExit(not wide_compare(sys.argv[2], joined(covered(sys.argv[3], sys.argv[2]))))
    if sys.argv[1:2] == ["against"] and len(sys.argv) == 3:
        raise SystemExit(not against(sys.argv[2]))
    raise SystemExit(__doc__)
