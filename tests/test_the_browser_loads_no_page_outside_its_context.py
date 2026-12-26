"""The browser loads no page outside its context.

The test reads the user.js the launch writes, as written, for a session with no proxy and for one behind a SOCKS5 and behind an HTTP
proxy: `browser.pagethumbnails.capturing_disabled` is true in each. Both entry points of `BackgroundPageThumbs` (`capture` and
`captureIfMissing`) read that pref through `PageThumbs._prefEnabled()`.

A session behind a proxy is composed by `compose_session_prefs` and written by `write_user_js`, as the client that holds the protocol
connection does it; the geo step is faked, so nothing asks a network.
"""
from __future__ import annotations

import json
import re

import pytest

from _exit_support import an_exit
import invisible_core._geo as _geo
import invisible_core.download as _dl
from invisible_core._geo import SessionGeo
from invisible_core.launch import build_launch_plan

pytestmark = pytest.mark.unit

SEED = 424242
LOCALE = "en-US"
TZ = "America/New_York"

PROXIES = {"no-proxy": None,
           "socks5": {"server": "socks5://192.0.2.3:1080"},
           "http": {"server": "http://192.0.2.1:8080"}}

_LINE = re.compile(r'^user_pref\((".*?"), (.*)\);$')


def _written_prefs(profile_dir):
    out = {}
    for line in (profile_dir / "user.js").read_text(encoding="utf-8").splitlines():
        m = _LINE.match(line)
        assert m, f"unparseable user.js line: {line}"
        out[json.loads(m.group(1))] = m.group(2)
    return out


@pytest.mark.parametrize("proxy", list(PROXIES.values()), ids=list(PROXIES))
def test_the_launch_turns_the_background_captures_off(proxy, tmp_path, monkeypatch):
    monkeypatch.setattr(_dl, "ensure_binary", lambda ver=None: "/fake/firefox")
    from invisible_core._locale import decide_session_locale

    monkeypatch.setattr(_geo, "prepare_session_geo",
                        lambda tz, proxy, locale="auto", **_kw: SessionGeo(
                            TZ, an_exit("198.51.100.4"), locale=decide_session_locale(locale)))
    profile_dir = tmp_path / "profile"
    if proxy is None:
        build_launch_plan(SEED, profile_dir=profile_dir, timezone=TZ, locale=LOCALE)
    else:
        from invisible_core._fpforge import generate_profile
        from invisible_core.launch import write_user_js
        from invisible_core.prefs import compose_session_prefs

        geo = _geo.prepare_session_geo(TZ, proxy, LOCALE, seed=SEED)
        prefs = compose_session_prefs(generate_profile(seed=SEED), locale=geo.locale, timezone=geo.timezone, proxy=proxy,
                                      survive_hard_kill=True).prefs
        write_user_js(profile_dir, prefs, engine="/fake/firefox")
    assert _written_prefs(profile_dir).get("browser.pagethumbnails.capturing_disabled") == "true"
