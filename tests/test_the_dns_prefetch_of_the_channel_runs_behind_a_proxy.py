"""The DNS prefetch of the channel stays on behind a proxy, and the connection and the prefetch use one set of origin attributes.

Page reading it protects: `domainLookupStart` and `domainLookupEnd` of Resource Timing and Navigation Timing for a request to a new name,
read behind a proxy. On a retail Firefox connected directly the two are real times, because they are born in the channel's DNS prefetch:
`nsHttpChannel::MaybeStartDNSPrefetch` starts an `nsDNSPrefetch` that stamps the start and the end of the lookup, and
`nsHttpChannel::OnStopRequest` copies them when the lookup ended before `connectStart`.

Why the core writes these four prefs as it does (the engine's code runs unchanged):

  * `network.dns.prefetch_via_proxy` true: Mozilla turns the prefetch off as soon as a proxy answers
    (`nsProtocolProxyService::MaybeDisableDNSPrefetch`) unless this pref is true. The core models a user at the exit of the proxy, who
    resolves the names, so the lookups of the prefetch go by DNS over HTTPS through the proxy of the context, as every other lookup of
    the session, and never to the system resolver.
  * `privacy.partition.network_state.connection_with_proxy` true: behind a proxy Mozilla gives the connection the origin attributes of
    the regular principal and the prefetch those of the network state (`nsHttpChannel::BeginConnect` against `MaybeStartDNSPrefetch`):
    two cache records for one name, so two DoH questions per type, and connections not partitioned by top-level site. With it true both
    use the network-state attributes, as on retail connected directly.
  * `network.dns.disablePrefetch` and `network.dns.disablePrefetchFromHTTPS` are NOT declared: they are at the engine default (false, as
    retail), and declaring them true turned the prefetch off, so the two times above were gone. They do not control speculative
    connections, so they are no remedy for those.

The test reads the user.js the launch writes, as written, and never a comment or the dict literal of the module.

It reads it for a session with no proxy and for one behind a SOCKS5 and behind an HTTP proxy: the engine relies on
`privacy.partition.network_state.connection_with_proxy` (one key for the prefetch, the core's lookup and the transport), so the pref has to stay
true where a proxy is. A session behind a proxy is composed by `compose_session_prefs` (what the client that holds the protocol connection
writes: `build_launch_plan` refuses a proxy, because it has no connection to send the proxy command on) and written by the same `write_user_js`;
the geo step is the fake of this module, so nothing asks a network.
"""
from __future__ import annotations

import json
import re
import types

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

_LINE = re.compile(r'^user_pref\((".*?"), (.*)\);$')


def _written_prefs(plan):
    out = {}
    for line in (plan.profile_dir / "user.js").read_text(encoding="utf-8").splitlines():
        m = _LINE.match(line)
        assert m, f"unparseable user.js line: {line}"
        out[json.loads(m.group(1))] = m.group(2)
    return out


PROXIES = {"no-proxy": None,
           "socks5": {"server": "socks5://192.0.2.3:1080"},
           "http": {"server": "http://192.0.2.1:8080"}}


@pytest.fixture(params=list(PROXIES))
def written(request, tmp_path, monkeypatch):
    monkeypatch.setattr(_dl, "ensure_binary", lambda ver=None: "/fake/firefox")
    from invisible_core._locale import decide_session_locale

    monkeypatch.setattr(_geo, "prepare_session_geo",
                        lambda tz, proxy, locale="auto", **_kw: SessionGeo(
                            TZ, an_exit("198.51.100.4"), locale=decide_session_locale(locale)))
    proxy = PROXIES[request.param]
    if proxy is None:
        return _written_prefs(build_launch_plan(SEED, profile_dir=tmp_path / "profile", timezone=TZ, locale=LOCALE))
    from invisible_core._fpforge import generate_profile
    from invisible_core.launch import write_user_js
    from invisible_core.prefs import compose_session_prefs

    geo = _geo.prepare_session_geo(TZ, proxy, LOCALE, seed=SEED)
    prefs = compose_session_prefs(generate_profile(seed=SEED), locale=geo.locale, timezone=geo.timezone, proxy=proxy,
                                  survive_hard_kill=True).prefs
    write_user_js(tmp_path / "profile", prefs, engine="/fake/firefox")
    return _written_prefs(types.SimpleNamespace(profile_dir=tmp_path / "profile"))


def test_the_launch_does_not_turn_the_dns_prefetch_off(written):
    declared = sorted(k for k in ("network.dns.disablePrefetch", "network.dns.disablePrefetchFromHTTPS") if k in written)
    assert declared == [], (
        f"the launch writes {declared}: the channel's DNS prefetch is off, so domainLookupStart/domainLookupEnd of a request to a "
        "new name are not the times retail connected directly shows")


@pytest.mark.parametrize("name", ["network.dns.prefetch_via_proxy", "privacy.partition.network_state.connection_with_proxy"])
def test_the_launch_keeps_the_prefetch_and_the_connection_in_one_set_of_attributes_behind_a_proxy(written, name):
    assert written.get(name) == "true", (
        f"{name} is {written.get(name)!r} in the user.js the launch writes: behind a proxy the DNS prefetch is off or it asks "
        "the DoH resolver with other origin attributes than the connection")
