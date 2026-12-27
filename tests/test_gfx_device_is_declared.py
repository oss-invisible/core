"""The gfx blocklist outcome is declared per real device, not asked of the host adapter.

A pool renderer is a SanitizeRenderer bucket, and inside three buckets official
Firefox answers GetFeatureStatus differently per real device (video decoder
reuse, zero-copy decode, hardware encode, native GL WebGL). So every Windows persona
declares one real device of its bucket and that device's outcome for every live feature, measured on the
retail build with Mozilla's own MOZ_GFX_SPOOF_* variables (coord/gfxinfo):
`zoom.stealth.gfx.feature_status` = "NAME|STATUS[|failureId],...".

No persona is of the Direct3D 10 class (shader model 4): Windows 11 has no driver
for those GPUs.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
from pathlib import Path

import pytest

from invisible_core import _webgl_personas as W
from invisible_core._fpforge.tables import DATA
from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

from _engine_source import EngineSource

pytestmark = pytest.mark.unit

_DATA = json.loads((DATA / "win_gfx_devices.json").read_text(encoding="utf-8"))
_FEATURES = _DATA["_meta"]["features"]
_POOL = json.loads((DATA / "webgl_gpu_pool.json").read_text(encoding="utf-8"))["win"]
_SOURCE = EngineSource.pinned()


# ── Firefox 159, ported (tag FIREFOX_159_0_RELEASE) ──────────────────────────
# What a page sees as WEBGL_debug_renderer_info's renderer is not the adapter name but
# SanitizeRenderer's answer to the string ANGLE builds, and that string carries the
# device id in the ANGLE of Firefox 159 (not in that of Firefox 151). Three functions, one per step.

_ANGLE_VENDORS = {0x1002: "AMD", 0x10DE: "NVIDIA", 0x8086: "Intel"}


def _angle_renderer(d) -> str:
    """The GL_RENDERER string ANGLE gives a WebGL context on Direct3D 11 for device
    record `d`: "ANGLE (vendor, renderer, version)"
    - third_party/angle/src/libANGLE/Context.cpp:3580-3600: the frontend string, with
      the version taken as getBackendVersionString(!isWebGL()), so for a WebGL context
      without the driver;
    - third_party/angle/src/libANGLE/renderer/d3d/d3d11/Renderer11.cpp:2306-2318: the
      renderer is the adapter description, then " (" + FmtHex(DeviceId) + ")" (a UINT:
      0x and 8 upper-case hex digits), then " Direct3D11 vs_5_0 ps_5_0";
    - Renderer11.cpp:4291-4300: the version is "D3D11", the driver only when
      includeFullVersion, which a WebGL context does not ask;
    - third_party/angle/src/libANGLE/renderer/driver_utils.cpp:223: vendor names."""
    vendor = _ANGLE_VENDORS[int(d["vendor_id"], 16)]
    return "ANGLE (%s, %s (0x%08X) Direct3D11 vs_5_0 ps_5_0, D3D11)" % (
        vendor, d["windows_name"], int(d["device_id"], 16))


def _choose_device_replacement(s: str):
    """dom/canvas/SanitizeRenderer.cpp ChooseDeviceReplacement (lines 25-225 and
    289-292), the branches a desktop Windows adapter reaches, in Mozilla's order
    (nouveau, Adreno, Mali, PowerVR and the rest cannot come from one)."""
    if s.startswith("llvmpipe"):                                   # 27
        return "llvmpipe"
    if s.startswith("Apple"):                                      # 28
        return "Apple M1"

    # AMD (41-93)
    hd_3000, hd_5850, r9_290 = "Radeon HD 3200 Graphics", "Radeon HD 5850", "Radeon R9 200 Series"
    d3d_fl10_1 = hd_3000
    for part in ("REMBRANDT", "RENOIR", "Vega", "VII", "Fury"):    # 41-55
        if part in s:
            return r9_290
    m = re.search(r"Radeon.*?((R[579X]|HD) )?([0-9][0-9][0-9]+)", s)    # 57-74
    if m:
        model = int(m.group(3))
        if m.group(2) == "HD":
            if model >= 5000:
                return hd_5850
            return hd_3000 if model >= 3000 else d3d_fl10_1
        return r9_290
    m = re.search(r"FirePro.*?([VDW])[0-9][0-9][0-9]+", s)         # 76-83
    if m:
        return d3d_fl10_1 if m.group(1) == "V" else r9_290
    if "ARUBA" in s:                                               # 85-87
        return hd_5850
    if "AMD " in s or "FirePro" in s or "Radeon" in s:             # 89-92
        return d3d_fl10_1

    # NVIDIA (101-184)
    g8800, g480, g980 = "GeForce 8800 GTX", "GeForce GTX 480", "GeForce GTX 980"
    if "NVIDIA" in s or "GeForce" in s or "Quadro" in s:
        m = re.search(r"GeForce.*?([0-9][0-9][0-9]+)", s)          # 104-121
        if m:
            n = int(m.group(1))
            ret = g8800 if n >= 8000 else g980 if n >= 900 else g480 if n >= 400 else g8800
        elif re.search(r"Quadro.*?([KMPVT]?)[0-9][0-9][0-9]+", s):  # 123-140
            m = re.search(r"Quadro.*?([KMPVT]?)[0-9][0-9][0-9]+", s)
            if "RTX" in s:
                ret = g980
            elif m.group(1):
                ret = g980 if m.group(1)[0] in "MPVT" else g480
            else:
                ret = g8800
        elif re.search(r"TITAN( [BZXVR])?", s):                    # 157-172
            sub = re.search(r"TITAN( [BZXVR])?", s).group(1) or ""
            letter = sub[1] if sub else " "
            ret = g480 if letter in " BZ" else g980
        else:                                                      # 173-176: Tesla, unknown NV
            ret = g8800
        if s.startswith("NVIDIA"):                                 # 180-182
            ret = "NVIDIA " + ret
        return ret

    # Intel (197-225)
    if "Intel" in s:
        if "Intel(R) Arc(TM)" in s:                                # 205-207
            return "Intel(R) Arc(TM) A750 Graphics"
        m = re.search(r"Intel.*Graphics( P?([0-9][0-9][0-9]+))?", s)    # 209-222
        if m:
            if not m.group(1):
                return "Intel(R) HD Graphics"
            n = int(m.group(2))
            if n >= 5000:
                return "Intel(R) HD Graphics 400"
            return "Intel(R) HD Graphics" if n >= 1000 else "Intel(R) HD Graphics 400"
        return "Intel 945GM"                                       # 224

    if "Microsoft Basic Render Driver" in s:                       # 289-290
        return s
    return None                                                    # 292


def _sanitize(raw: str) -> str:
    """dom/canvas/SanitizeRenderer.cpp SanitizeRenderer, Direct3D ANGLE form only
    (lines 297-327 and 376-382): the pool holds nothing else."""
    m = re.fullmatch(r"ANGLE [(]([^,]*), ([^,]*)( Direct3D[^,]*), .*[)]", raw)   # 305-306, 315
    if not m:
        raise ValueError("not a Direct3D ANGLE renderer string: %r" % raw)
    vendor, renderer, d3d_suffix = m.group(1), m.group(2), m.group(3)
    replacement = _choose_device_replacement(renderer) or "Generic Renderer"      # 320-325
    return "ANGLE (" + vendor + ", " + replacement + d3d_suffix + "), or similar"  # 326-327, 382


def test_no_direct3d10_class_persona_left():
    for e in _POOL:
        assert "vs_4_" not in e["prefs"]["zoom.stealth.webgl.renderer"], e["renderer_out"]


def test_every_persona_has_a_real_device():
    for e in _POOL:
        renderer = e["prefs"]["zoom.stealth.webgl.renderer"]
        assert _DATA["by_renderer"].get(renderer), renderer


def test_the_port_gives_mozilla_s_own_answers():
    # dom/canvas/gtest/TestSanitizeRenderer.cpp at FIREFOX_159_0_RELEASE, verbatim
    vectors = [
        # TestAngleVega
        ("ANGLE (AMD, Radeon RX Vega Direct3D11 vs_5_0 ps_5_0, D3D11-27.20.22025.1006)",
         "ANGLE (AMD, Radeon R9 200 Series Direct3D11 vs_5_0 ps_5_0), or similar"),
        # TestAngleRadeon
        ("ANGLE (AMD, AMD Radeon(TM) Graphics Direct3D11 vs_5_0 ps_5_0, D3D11-27.20.1020.2002)",
         "ANGLE (AMD, Radeon HD 3200 Graphics Direct3D11 vs_5_0 ps_5_0), or similar"),
        # TestAngleWarp
        ("ANGLE (Unknown, Microsoft Basic Render Driver Direct3D11 vs_5_0 ps_5_0, D3D11-10.0.22000.1)",
         "ANGLE (Unknown, Microsoft Basic Render Driver Direct3D11 vs_5_0 ps_5_0), or similar"),
        # TestAngle3070
        ("ANGLE (NVIDIA, NVIDIA GeForce RTX 3070 Direct3D11 vs_5_0 ps_5_0, D3D11-10.0.22000.1)",
         "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0), or similar"),
        # TestAngleK600
        ("ANGLE (NVIDIA, NVIDIA Quadro K600 Direct3D11 vs_5_0 ps_5_0, somethig like D3D11-10.0.22000.1)",
         "ANGLE (NVIDIA, NVIDIA GeForce GTX 480 Direct3D11 vs_5_0 ps_5_0), or similar"),
        # TestIntelArcWindowsAngle
        ("ANGLE (Intel, Intel(R) Arc(TM) A770 Graphics Direct3D11 vs_5_0 ps_5_0, D3D11-31.0.101.5084)",
         "ANGLE (Intel, Intel(R) Arc(TM) A750 Graphics Direct3D11 vs_5_0 ps_5_0), or similar"),
        # TestCiWindows
        ("ANGLE (NVIDIA, NVIDIA Tesla M60 Direct3D11 vs_5_0 ps_5_0, D3D11-23.21.13.9181)",
         "ANGLE (NVIDIA, NVIDIA GeForce 8800 GTX Direct3D11 vs_5_0 ps_5_0), or similar"),
        # the mechanism: the same adapter as TestAngleRadeon, with the device id the ANGLE of
        # Firefox 159 writes (Renderer11.cpp:2306-2318). The id's digits are read as a model
        # number (SanitizeRenderer.cpp:57-74), so the bucket is R9 200, not HD 3200.
        ("ANGLE (AMD, AMD Radeon(TM) Graphics (0x00001636) Direct3D11 vs_5_0 ps_5_0, D3D11)",
         "ANGLE (AMD, Radeon R9 200 Series Direct3D11 vs_5_0 ps_5_0), or similar"),
    ]
    for raw, expected in vectors:
        assert _sanitize(raw) == expected, raw


def test_every_device_sanitizes_to_its_bucket():
    # the page sees the bucket Firefox 159 gives the ANGLE string (device id included) of
    # the device the persona declares; a device in another bucket contradicts its renderer
    problems = []
    for renderer, devs in _DATA["by_renderer"].items():
        for d in devs:
            shown = _sanitize(_angle_renderer(d))
            if shown != _sanitize(renderer):
                problems.append("bucket %r holds %s: %s shows %s, the bucket declares %s" % (
                    renderer, d["label"], _angle_renderer(d), shown, _sanitize(renderer)))
    for i, e in enumerate(_POOL):
        renderer = e["prefs"]["zoom.stealth.webgl.renderer"]
        for d in _DATA["by_renderer"].get(renderer, []):
            shown = _sanitize(_angle_renderer(d))
            if shown != _sanitize(renderer):
                problems.append("slot %d can declare %s: %s shows %s, the slot declares %s" % (
                    i, d["label"], _angle_renderer(d), shown, _sanitize(renderer)))
    assert not problems, "\n" + "\n".join(problems)


def test_feature_status_lists_every_live_feature():
    # retail 162.0.2 lists 64 (159.0 listed 63): WEBRENDER_ANGLE_GL, read on the retail build
    # (scripts/retail/gfx_features.py) and declared by widget/GfxInfoFeatureDefs.inc of that tag
    assert len(_FEATURES) == 64
    for devs in _DATA["by_renderer"].values():
        for d in devs:
            parts = [p.split("|") for p in d["feature_status"].split(",")]
            assert [p[0] for p in parts] == _FEATURES, d["label"]
            for p in parts:
                assert 1 <= int(p[1]) <= 11, (d["label"], p)
                # a failureId only when the status is not OK, as GetFeatureStatus gives it
                assert len(p) == (2 if p[1] == "1" else 3), (d["label"], p)


def test_webgl_is_never_blocked():
    # retail gives OK on every device measured: the declaration must keep it so
    for devs in _DATA["by_renderer"].values():
        for d in devs:
            st = dict(p.split("|")[:2] for p in d["feature_status"].split(","))
            for f in ("WEBGL", "WEBGL2", "WEBGL_ANGLE", "WEBGL_USE_HARDWARE", "DIRECT3D_11_ANGLE", "WEBGPU"):
                assert st[f] == "1", (d["label"], f)


@pytest.mark.skipif(_SOURCE.unavailable() is not None, reason=_SOURCE.unavailable() or "")
def test_features_are_the_engines():
    inc = _SOURCE.show("widget/GfxInfoFeatureDefs.inc")
    assert inc is not None
    live = [m.group(2) for m in re.finditer(r"^\s*(GFXINFO_FEATURE\w*)\((\w+)", inc, re.M)
            if m.group(1) != "GFXINFO_FEATURE_RETIRED" and m.group(2) not in ("ALL", "OPTIONAL")]
    assert live == _FEATURES


def _the_workflow():
    return (pathlib.Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def _refused(what, how):
    """Where, what, how to correct and which rule, for a round that lost a part."""
    return (".github/workflows/ci.yml, job branding-is-retail: %s. To correct: %s. Rule: a test that skips without the engine's tree is "
            "run by the job that rebuilds it, and a skip there is red." % (what, how))


def _lacks(text):
    return _refused("the step lacks %s" % text, "write %s back in that step" % text)


def test_a_round_that_has_the_engine_tree_runs_the_tests_that_need_it():
    """These tests skip without the engine's tree, which is every unit leg, so
    a table or a pref of another Firefox was green on every round. The job that
    rebuilds the tree runs them, and a skip there is red."""
    needing = ("tests/test_gfx_device_is_declared.py::test_features_are_the_engines",
               "tests/test_pref_types.py", "tests/test_prefs_surface.py",
               "tests/test_first_run_is_declared.py")
    root = pathlib.Path(__file__).resolve().parents[1]
    ci = _the_workflow()
    assert "\n  branding-is-retail:\n" in ci, _refused("there is no such job",
                                                       "give the job that rebuilds the engine's tree that name again")
    job = ci[ci.index("\n  branding-is-retail:\n") + 1:]
    nxt = re.search(r"^  [A-Za-z0-9_-]+:$", job[job.index("\n") + 1:], re.M)
    job = job[:job.index("\n") + 1 + nxt.start()] if nxt else job
    steps = [s for s in job.split("\n      - ") if needing[0] in s]
    assert len(steps) == 1, _refused("%d steps run %s" % (len(steps), needing[0]), "run it in exactly one step of the job")
    step = steps[0]
    for name in needing:
        assert re.search(re.escape(name) + r"(\s|$)", step), _refused(
            "the step does not run %s" % name, "add it to the pytest command of that step")
        assert (root / name.split("::")[0]).is_file(), _refused(
            "the step runs %s and there is no such file" % name, "write the new path of the test in the step and in this list")
    assert 'STEALTH_FIREFOX_SRC="$PWD/engine"' in step, _lacks('STEALTH_FIREFOX_SRC="$PWD/engine"')
    assert "STEALTH_FIREFOX_COMMIT=HEAD" in step, _lacks("STEALTH_FIREFOX_COMMIT=HEAD")
    assert "set -o pipefail" in step, _lacks("set -o pipefail")
    assert "[0-9]+ skipped|^SKIPPED" in step, _lacks("[0-9]+ skipped|^SKIPPED")
    assert "exit 1" in step, _lacks("exit 1")
    assert "-p no:rerunfailures" in step, _lacks("-p no:rerunfailures")


@pytest.mark.parametrize("taken_out, said", [
    ("\n  branding-is-retail:\n", "there is no such job"),
    ("tests/test_gfx_device_is_declared.py::test_features_are_the_engines", "0 steps run"),
    ("tests/test_pref_types.py", "does not run tests/test_pref_types.py"),
    ("STEALTH_FIREFOX_COMMIT=HEAD", "lacks STEALTH_FIREFOX_COMMIT=HEAD"),
    ("-p no:rerunfailures", "lacks -p no:rerunfailures"),
])
def test_a_round_that_lost_a_part_is_refused_with_where_what_and_how(monkeypatch, taken_out, said):
    ci = _the_workflow()
    assert taken_out in ci
    monkeypatch.setitem(globals(), "_the_workflow", lambda: ci.replace(taken_out, "\n"))
    with pytest.raises(AssertionError) as caught:
        test_a_round_that_has_the_engine_tree_runs_the_tests_that_need_it()
    message = str(caught.value)
    assert ".github/workflows/ci.yml, job branding-is-retail: " in message and said in message, message
    assert "To correct: " in message and "Rule: " in message, message


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_declared_from_the_profile_on_every_host(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    for seed in range(0, 400, 7):
        prof = generate_profile(seed=seed)
        dev = W.gfx_device_for(prof.gpu.renderer, prof.gpu.device)
        assert dev is not None and dev["label"] == prof.gpu.device
        prefs = translate_profile_to_prefs(prof, timezone="America/New_York")
        # the device's own outcomes, with the compositing features at the software decision
        # (test_software_compositing_is_declared)
        from test_software_compositing_is_declared import expected_declaration
        assert prefs["zoom.stealth.gfx.feature_status"] == expected_declaration(dev["feature_status"])


def _devices(renderer):
    """The devices the profile draws for a renderer, with their weights (`data/machine/gpu_devices.json`)."""
    from invisible_core._fpforge.generate import TABLES
    return TABLES["gpu_devices"].rows([renderer])


def test_every_device_of_a_bucket_is_reachable():
    for renderer, devs in _DATA["by_renderer"].items():
        assert {o.value for o in _devices(renderer)} == {d["label"] for d in devs}, renderer
        seen = {generate_profile(seed, pin={"gpu.renderer": renderer}).gpu.device for seed in range(400)}
        assert seen == {d["label"] for d in devs}, renderer


# ── the engine's contract for zoom.stealth.gfx.feature_status (2026-11-01) ───
# The engine stops at its first graphics decision when the pref is missing or breaks
# one of these, so every value the core can emit is held to them here.
_ALLOWLIST = {"HW_DECODED_VIDEO_ZERO_COPY"}   # GFXINFO_FEATURE_ALLOWLIST
_FAILURE = re.compile(r"[A-Za-z0-9_]{1,96}")


def contract_violations(value):
    out = []
    entries = value.split(",")
    if not value or any(e == "" or " " in e for e in entries):
        return ["empty entry or a space"]
    names = []
    for e in entries:
        f = e.split("|")
        if len(f) not in (2, 3) or any(x == "" for x in f):
            out.append("malformed %r" % e)
            continue
        name, st = f[0], f[1]
        names.append(name)
        if not st.isdigit() or int(st) not in (1, 3, 4, 5, 6, 7, 8, 9, 10, 11):
            out.append("%s: status %s" % (name, st))
            continue
        st = int(st)
        if name in _ALLOWLIST and st == 1:
            out.append("%s: an allowlist feature is never 1" % name)
        if name not in _ALLOWLIST and st in (8, 9, 10):
            out.append("%s: status %d is for the allowlist only" % (name, st))
        fail = f[2] if len(f) == 3 else None
        if st == 1 and fail is not None:
            out.append("%s: a failure with status 1" % name)
        if st not in (1, 8) and fail is None:
            out.append("%s: status %d needs a failure" % (name, st))
        if fail is not None and not _FAILURE.fullmatch(fail):
            out.append("%s: failure %r" % (name, fail))
    if sorted(names) != sorted(_FEATURES) or len(set(names)) != len(names):
        out.append("not each of the %d live features exactly once" % len(_FEATURES))
    return out


def test_the_contract_check_refuses_what_the_engine_refuses():
    good = next(iter(_DATA["by_renderer"].values()))[0]["feature_status"]
    assert contract_violations(good) == []
    first = good.split(",")[0]
    for bad in (good + "," + first,                                   # a duplicate
                good.replace(first, first.split("|")[0] + "|2", 1),   # status 2
                good.replace(first, first.split("|")[0] + "|1|X", 1), # failure with 1
                good.replace(first, first.split("|")[0] + "|4", 1),   # 4 without failure
                ",".join(good.split(",")[1:]),                        # a feature missing
                good + ",ALL|1",                                      # ALL
                good.replace(",", ", ", 1)):                          # a space
        assert contract_violations(bad), bad


def test_every_measured_device_meets_the_contract():
    for devs in _DATA["by_renderer"].values():
        for d in devs:
            assert contract_violations(d["feature_status"]) == [], d["label"]


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_every_session_emits_a_value_the_engine_accepts(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    for seed in range(1, 600, 3):
        prefs = translate_profile_to_prefs(generate_profile(seed=seed), timezone="America/New_York")
        assert contract_violations(prefs["zoom.stealth.gfx.feature_status"]) == [], seed
        # the engine's gate also refuses an empty renderer or vendor
        from _gpu_prefs import gpu_of  # here and not at the top: the proof of a registry row collects this file on the code before the fix
        assert gpu_of(prefs)["renderer"] and gpu_of(prefs)["vendor"], seed


def test_a_session_without_a_persona_is_refused_not_emptied():
    # until 2026-11-01 an unknown renderer emitted "" for both, and WebGL went to the host
    import dataclasses
    prof = generate_profile(seed=12)
    alien = dataclasses.replace(prof, gpu=dataclasses.replace(prof.gpu, renderer="ANGLE (Nobody, Nothing)", device=""))
    with pytest.raises(ValueError, match="no validated GPU persona"):
        translate_profile_to_prefs(alien, timezone="America/New_York")


def test_a_profile_without_a_device_of_its_bucket_is_refused():
    """The device is a field of the profile, drawn among its renderer's, and the prefs read it and nothing else."""
    import dataclasses
    prof = generate_profile(seed=12)
    for device in ("", "a-device-of-no-bucket"):
        other = dataclasses.replace(prof, gpu=dataclasses.replace(prof.gpu, device=device))
        with pytest.raises(ValueError, match="no device"):
            translate_profile_to_prefs(other, timezone="America/New_York")


# ── weights inside a persona (#419) ──────────────────────────────────────────
# gpu_devices.json, written by scripts/tables/mozilla_hardware.py from the week of Firefox's public hardware report kept
# in scripts/tables/sources/mozilla-hardware-report.json: a device with a family weighs its family's share, the cards
# of a vendor share equally what its share leaves beyond the families the report names for it.
_UNSUPPORTED_BY_WINDOWS_11 = ("hd4000", "hd520")   # Ivy Bridge, Skylake
_REPORT = json.loads((Path(__file__).resolve().parents[1] / "scripts" / "tables" / "sources"
                      / "mozilla-hardware-report.json").read_text(encoding="utf-8"))["figures"]


def test_no_device_of_a_cpu_windows_11_does_not_support():
    labels = [d["label"] for devs in _DATA["by_renderer"].values() for d in devs]
    assert not [l for l in labels if l.startswith(_UNSUPPORTED_BY_WINDOWS_11)]


def test_a_device_weighs_its_family_s_share_or_an_equal_part_of_its_vendor_s():
    """Known-bad: a weight of a device written by hand in win_gfx_devices.json, as before #419, or the UHD 620 of Kaby
    Lake Refresh weighed by a family the report does not count its id in (gen9-kabylake-gt2, twice its share)."""
    for renderer, devs in _DATA["by_renderer"].items():
        weights = {o.value: o.weight for o in _devices(renderer)}
        assert set(weights) == {d["label"] for d in devs}, renderer
        for d in devs:
            if d["family"]:
                assert weights[d["label"]] == float(_REPORT["gpuModel_" + d["family"]]), d["label"]
            assert "weight" not in d and "slot_only" not in d, d["label"]
        assert len({weights[d["label"]] for d in devs if not d["family"]}) <= 1, renderer


def test_the_draw_follows_the_weights():
    """The device is the profile's pick of `gpu.device` among its renderer's options, so the shares of 20,000 seeds
    are the weights of the table."""
    import collections

    from invisible_core._fpforge.pick import pick_option
    for renderer in _DATA["by_renderer"]:
        options = _devices(renderer)
        n = 20000
        got = collections.Counter(pick_option(s, "gpu.device", options) for s in range(n))
        total = sum(o.p / o.q for o in options)
        for o in options:
            assert abs(got[o.value] / n - o.p / o.q / total) < 0.015, (renderer, o.value)
