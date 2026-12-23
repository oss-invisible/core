import json
import sys
import types
from unittest import mock
from pathlib import Path

import pytest

from _exit_support import an_exit
from invisible_core import compose_session_prefs, generate_profile
from invisible_core.launch import write_user_js, build_launch_env, build_launch_plan


def test_write_user_js_float_is_quoted(tmp_path):
    # Firefox has no float pref type; a fractional value must be a STRING or the
    # user.js fails to parse from that line on. Regression: device-pixel-ratio
    # 1.25 was emitted as a bare `1.25` -> "prefs parse error: unexpected char".
    out = write_user_js(tmp_path / "p", {"zoom.stealth.screen.dpr": 1.25})
    assert out.read_text(encoding="utf-8") == ('user_pref("zoom.stealth.screen.dpr", "1.25");\n'
                                               'user_pref("zoom.stealth.securitystate.generated_at", 0);\n')


def test_build_launch_plan_writes_userjs_env_and_argv(tmp_path, monkeypatch):
    import invisible_core.download as _dl
    import invisible_core._geo as _geo
    import invisible_core._fpforge as _fp
    import invisible_core.prefs as _prefs
    import invisible_core._proxy as _proxy
    from invisible_core._geo import SessionGeo
    from invisible_core._locale import decide_session_locale

    asked = []

    def fake_geo(tz, proxy, locale="auto", **_kw):
        # The language is the geo decision's: build_launch_plan hands it what
        # the caller asked for and keeps no "auto" branch of its own.
        asked.append(locale)
        return SessionGeo("America/New_York", an_exit("198.51.100.4"),
                          locale=decide_session_locale("en-US"))

    monkeypatch.setattr(_dl, "ensure_binary", lambda ver=None: "/fake/firefox")
    monkeypatch.setattr(_geo, "prepare_session_geo", fake_geo)
    # the profile the plan reads holds the Windows version it declares (a row of the table `windows_versions`)
    monkeypatch.setattr(_fp, "generate_profile",
                        lambda seed, pin=None, viewport=None: types.SimpleNamespace(windows_version="10.0.26300.9711"))
    # include a float pref to exercise the serialization end to end
    monkeypatch.setattr(_prefs, "translate_profile_to_prefs",
                        lambda fp, **kw: {"zoom.stealth.screen.dpr": 1.25})
    monkeypatch.setattr(_proxy, "configure_proxy", lambda proxy, prefs: None)

    pdir = tmp_path / "p"
    plan = build_launch_plan(42, profile_dir=pdir, timezone="auto", locale="auto")

    assert plan.binary == "/fake/firefox"
    assert asked == ["auto"], "the requested language must reach the geo decision"
    # ⛔ NO URL AT THE END, and it is the class that matters, not the string: a
    # URL on the command line takes precedence over the startup page, so the
    # "about:blank" default that used to sit here suppressed about:home
    # regardless of the prefs. Removed 2026-08-20 with the newtab revert.
    assert plan.argv == ["/fake/firefox", "-no-remote", "-profile", str(pdir)]
    # And whoever wants one passes it: the parameter is still there.
    explicit = build_launch_plan(42, profile_dir=pdir, timezone="auto",
                                 locale="auto", url="https://example.invalid/")
    assert explicit.argv[-1] == "https://example.invalid/"
    text = (pdir / "user.js").read_text(encoding="utf-8")
    assert 'user_pref("zoom.stealth.screen.dpr", "1.25");' in text            # float -> string
    assert 'user_pref("toolkit.startup.max_resumed_crashes", -1);' in text    # no Safe Mode prompt
    assert 'user_pref("browser.sessionstore.resume_from_crash", false);' in text
    assert plan.env["STEALTHFOX_WEBRTC_NETWORK"].startswith("v4=")  # every session declares its network
    # and its Windows version, in both variables, from the one draw of the seed
    assert plan.env["STEALTHFOX_WINDOWS_VERSION"] == "10.0.26300.9711"
    assert plan.env["MOZ_GFX_SPOOF_WINDOWS_VERSION"] == "10,0,26300,9711"
    # the prefs of this launch hold no machine (a pref of the GPU, the thread count): no persona file is written for them, as the served browser does
    assert not (pdir / "persona.json").exists()


@pytest.mark.parametrize("platform", ["win32", "linux"])
@pytest.mark.parametrize("seed", [3, 42, 777])
def test_the_launch_plan_of_a_normal_launch_writes_the_persona_file_on_windows_and_on_linux(tmp_path, monkeypatch, platform, seed):
    """The plan composes the prefs of a real machine (no stand-in for the profile or its prefs) and writes the persona file for them: a refusal is silent
    (`values_from_declaration` gives None, no file, no error), so a legitimate composition that were refused would switch the file off with no round noticing."""
    import invisible_core.download as _dl
    import invisible_core._geo as _geo
    from invisible_core._geo import SessionGeo
    from invisible_core._locale import decide_session_locale
    from invisible_core.persona_file import parse_persona, read_machine

    monkeypatch.setattr(_dl, "ensure_binary", lambda ver=None: "/fake/firefox")
    monkeypatch.setattr(_geo, "prepare_session_geo", lambda tz, proxy, locale="auto", **_kw: SessionGeo(
        "America/New_York", an_exit("198.51.100.4"), locale=decide_session_locale("en-US")))
    pdir = tmp_path / "p"
    with mock.patch.object(sys, "platform", platform):
        build_launch_plan(seed, profile_dir=pdir, timezone="auto", locale="auto")
    written = parse_persona((pdir / "persona.json").read_bytes())
    assert written.seed == seed and written.timezone == "America/New_York", (platform, seed)
    assert read_machine(pdir).seed == seed, (platform, seed)


def test_write_user_js_emits_user_pref_lines(tmp_path):
    prefs = {"intl.accept_languages": "it-IT, it", "network.proxy.type": 1, "stealthfox.humanize": True}
    out = write_user_js(tmp_path / "prof", prefs)
    assert out == tmp_path / "prof" / "user.js"
    lines = out.read_text(encoding="utf-8").splitlines()
    assert 'user_pref("intl.accept_languages", "it-IT, it");' in lines
    assert 'user_pref("network.proxy.type", 1);' in lines
    assert 'user_pref("stealthfox.humanize", true);' in lines


def test_write_user_js_writes_lf_bytes_in_insertion_order(tmp_path):
    """The one writer since 38.34.0: the Juggler client's own wrote bytes, this
    one wrote text and got CRLF on Windows. The file has to match Playwright's
    driver byte for byte, which writes LF and keeps the caller's order."""
    out = write_user_js(tmp_path / "p", {"z.last": 1, "a.first": "x", "m.mid": False})
    assert out.read_bytes() == (b'user_pref("z.last", 1);\nuser_pref("a.first", "x");\n'
                                b'user_pref("m.mid", false);\n'
                                b'user_pref("zoom.stealth.securitystate.generated_at", 0);\n')


def test_write_user_js_refuses_a_type_firefox_has_no_pref_for(tmp_path):
    """`None` came out as `null`, which Firefox cannot parse - and a parse
    error drops every line after it. Refused at its birth, naming the pref."""
    import pytest

    with pytest.raises(TypeError, match="'some.pref'"):
        write_user_js(tmp_path / "p", {"ok": 1, "some.pref": None})


def test_write_user_js_creates_dir_and_overwrites(tmp_path):
    d = tmp_path / "nested" / "prof"
    write_user_js(d, {"a": 1})
    write_user_js(d, {"b": 2})
    text = (d / "user.js").read_text(encoding="utf-8")
    assert text == ('user_pref("b", 2);\n'
                    'user_pref("zoom.stealth.securitystate.generated_at", 0);\n')  # overwritten, not appended


def test_build_launch_env_no_font_env_but_webrtc():
    # Fonts are handled entirely in the binary (always bundle-only, self-contained),
    # so build_launch_env must NOT set any STEALTHFOX_FONTLIST/SYSTEMUI env - even
    # when legacy font prefs are passed. The declared network is still wired.
    prefs = {"zoom.stealth.font.fontlist": "Arial,Calibri", "zoom.stealth.font.system_ui": "Segoe UI"}
    env = build_launch_env(prefs, network_declared="v4=192.168.1.5;v6=0", base_env={}, exit_has_no_ipv4=False)
    assert "STEALTHFOX_FONTLIST" not in env
    assert "STEALTHFOX_SYSTEMUI" not in env
    assert env["STEALTHFOX_WEBRTC_NETWORK"] == "v4=192.168.1.5;v6=0"


@pytest.mark.parametrize("zone", ["America/Phoenix", "America/New_York", "Asia/Tokyo"])
def test_the_launch_writes_no_tz(zone):
    """B: the requirement changed with the firefox-50 engine
    (28-valori-dell-host.md, the firefox-50 plan, point 6). Until then this
    file asserted a POSIX TZ for a session with a zone, and that TZ was the
    defect: on Windows no value satisfies both the C runtime and ICU, so
    America/Phoenix gave the machine's zone in a Worker ([B334]). The engine
    now takes the zone from juggler.timezone.override in every realm. The
    known-bad input is a session WITH a zone, the only case that wrote one."""
    env = build_launch_env({"juggler.timezone.override": zone}, base_env={}, exit_has_no_ipv4=False)
    assert "TZ" not in env, "the launch wrote TZ: %r" % env.get("TZ")
    prefs = compose_session_prefs(generate_profile(seed=7), locale="en-US",
                                  timezone=zone).prefs
    assert prefs["juggler.timezone.override"] == zone, (
        "positive reality: the zone is declared, in the one place the engine reads")


def test_build_launch_env_applies_the_surface_env_over_a_cleared_slot():
    """The hidden surface's ``launch_env()`` is applied HERE, last: variables
    to set, and - with ``None`` - variables the browser must not carry; the
    desktop slot is cleared first whatever the caller's environment says.
    Until 34.26.0 only the wrapper's twin knew this half of the contract, so a
    consumer on this builder could not express a removal. The known-bad input
    is an ``update()`` of the dict: it would keep ``WAYLAND_DISPLAY``, hand a
    ``None`` to the subprocess and let a stale desktop name through."""
    base = {"PATH": "/usr/bin", "WAYLAND_DISPLAY": "wayland-0",
            "INVPW_DESKTOP": "invpw_stale", "DISPLAY": ":0"}
    env = build_launch_env({}, base_env=base,
                           display_env={"DISPLAY": ":123", "GDK_BACKEND": "x11",
                                        "WAYLAND_DISPLAY": None}, exit_has_no_ipv4=False)
    assert env["DISPLAY"] == ":123"
    assert env["GDK_BACKEND"] == "x11"
    assert "WAYLAND_DISPLAY" not in env
    assert "INVPW_DESKTOP" not in env, "a stale desktop name reached the browser"
    assert all(v is not None for v in env.values())
    assert base["WAYLAND_DISPLAY"] == "wayland-0", "the caller's mapping was written into"

    windows = build_launch_env({}, base_env={"INVPW_DESKTOP": "invpw_stale"},
                               display_env={"INVPW_DESKTOP": "invpw_fresh"}, exit_has_no_ipv4=False)
    assert windows["INVPW_DESKTOP"] == "invpw_fresh"
    assert "INVPW_DESKTOP" not in build_launch_env({}, base_env={"INVPW_DESKTOP": "x"}, exit_has_no_ipv4=False)


@pytest.mark.parametrize("display_env", [
    None,                                    # a headed session: no surface at all
    {"DISPLAY": ":123", "WAYLAND_DISPLAY": None},   # a hidden one, on Xvfb
])
def test_every_session_declares_the_x11_backend(display_env):
    """A9 of 28-valori-dell-host.md. Until 49.46.0 only the Xvfb's
    ``launch_env()`` carried these two, so a HEADED session inherited the
    host's backend: on a Wayland desktop it ran on Wayland. The known-bad
    input is the host's own choice in ``base_env``, which must not survive.
    No platform is set here: the environment is the same on both builds,
    and the Windows one has no GTK to read it."""
    base = {"PATH": "/usr/bin", "GDK_BACKEND": "wayland", "MOZ_ENABLE_WAYLAND": "1",
            "WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}
    env = build_launch_env({}, base_env=base, display_env=display_env, exit_has_no_ipv4=False)
    assert env["GDK_BACKEND"] == "x11"
    assert env["MOZ_ENABLE_WAYLAND"] == "0"


def test_build_launch_env_no_proxy_no_webrtc_no_tz():
    env = build_launch_env({}, base_env={}, exit_has_no_ipv4=False)
    assert "STEALTHFOX_WEBRTC_NETWORK" not in env
    assert "TZ" not in env


def test_build_launch_env_caller_webrtc_wins():
    env = build_launch_env({}, network_declared="v4=192.168.1.9;v6=0",
                           base_env={"STEALTHFOX_WEBRTC_NETWORK": "v4=10.0.0.2;v6=0"}, exit_has_no_ipv4=False)
    assert env["STEALTHFOX_WEBRTC_NETWORK"] == "v4=10.0.0.2;v6=0"
