"""The engine asks for its STUN observation of the exit from the STUN servers the core writes, and they are the ones the core measures the exit with.

The host IPv6 address of a PeerConnection is the address of the exit the core measured, carried by ``road.exit.v6``; it is not taken from
this observation. With ``v6=1`` in ``STEALTHFOX_WEBRTC_NETWORK`` the engine still sends a STUN binding on the exit (``StealthExitStun.cpp``), to the servers of the pref
``stealthfox.network.exit_stun_servers`` (``modules/libpref/init/StealthPrefList.yaml``): ``ip:port`` entries separated by commas, an
IPv6 literal between brackets; the engine uses the IPv6 literals and ignores the IPv4 ones; an empty list is no binding. There is ONE
list: the ``udp_stun_servers`` of the launch (``None`` is the defaults of the UDP measurement of the core), and the core writes the pref from
it at every launch, so the servers the engine asks are the servers the core asked.

What a page cannot see is not the point here; the pref is the boundary between the core and the engine, and a launch without it gives the
engine no server to observe its address from, so a session with IPv6 has no IPv6 host candidate.

The names this change adds are imported inside the tests, so that the file is collected on the code before the change and each test is red
there by its own assertion.
"""
from __future__ import annotations

import json
import re

import pytest

from _exit_support import an_exit
from invisible_core import _geo, build_launch_plan, config

pytestmark = pytest.mark.unit

PREF = "stealthfox.network.exit_stun_servers"
IPV6_DEFAULT = "[2606:4700:49::]:3478"
#: Two servers of a test: an IPv4 one (the engine ignores it) and an IPv6 one in 3fff::/20 (RFC 9637, documentation).
CUSTOM = ["198.51.100.1:3478", "[3fff:0:1::1]:3478"]


def _the_exit_is_measured_from(monkeypatch):
    """Stub the measurement of the exit and keep the STUN servers it is asked with (its second argument): the list the core measures with."""
    asked = []

    def fake_measure_exit(proxy=None, stun_servers=(), **_kw):
        asked.append(tuple(stun_servers))
        return an_exit("203.0.113.7", v6="3fff:0:1:2::abcd")

    monkeypatch.setattr(_geo, "measure_exit", fake_measure_exit)
    return asked


def _as_text(servers):
    from invisible_core._udp_exit import server_text
    return ",".join(server_text(s) for s in servers)


def _user_js_pref(profile_dir):
    text = (profile_dir / "user.js").read_text(encoding="utf-8")
    found = re.search(r'user_pref\("%s", (".*")\);' % re.escape(PREF), text)
    return json.loads(found.group(1)) if found else None


def test_the_default_list_of_the_measurement_is_written_with_the_ipv6_server(monkeypatch):
    asked = _the_exit_is_measured_from(monkeypatch)
    prefs = config.get_default_stealth_prefs(seed=42, timezone="America/New_York", locale="en-US")
    assert len(asked) == 1 and asked[0], asked
    assert prefs.get(PREF) == _as_text(asked[0])
    assert IPV6_DEFAULT in prefs.get(PREF, "").split(","), prefs.get(PREF)


def test_a_list_given_to_the_launch_is_the_one_measured_and_the_one_written(monkeypatch):
    asked = _the_exit_is_measured_from(monkeypatch)
    prefs = config.get_default_stealth_prefs(seed=42, timezone="America/New_York", locale="en-US", udp_stun_servers=CUSTOM)
    assert prefs.get(PREF) == ",".join(CUSTOM)
    assert prefs.get(PREF) == _as_text(asked[0]), "the engine is told the servers the core asked"


def test_the_direct_launch_writes_the_same_list_into_the_user_js(monkeypatch, tmp_path):
    asked = _the_exit_is_measured_from(monkeypatch)
    build_launch_plan(42, profile_dir=tmp_path, binary_path="firefox", timezone="America/New_York", locale="en-US",
                      udp_stun_servers=CUSTOM)
    assert _user_js_pref(tmp_path) == ",".join(CUSTOM) == _as_text(asked[0])


def test_the_direct_launch_without_a_list_writes_the_defaults(monkeypatch, tmp_path):
    asked = _the_exit_is_measured_from(monkeypatch)
    build_launch_plan(42, profile_dir=tmp_path, binary_path="firefox", timezone="America/New_York", locale="en-US")
    assert _user_js_pref(tmp_path) == _as_text(asked[0])
    assert IPV6_DEFAULT in (_user_js_pref(tmp_path) or "").split(",")


def test_the_composition_without_a_list_is_the_defaults_and_nothing_overrides_it():
    """What the wrapper calls: ``compose_session_prefs`` without the keyword keeps working and says the defaults; the list is a fact of the
    session, so an ``extra_prefs`` entry for the pref does not replace it."""
    from invisible_core._fpforge import generate_profile
    from invisible_core._udp_exit import DEFAULT_STUN_SERVERS, server_text, stun_servers
    from invisible_core.prefs import compose_session_prefs

    expected = ",".join(server_text(s) for s in stun_servers(None))
    assert expected == ",".join(DEFAULT_STUN_SERVERS)
    profile = generate_profile(seed=42)
    plain = compose_session_prefs(profile, timezone="America/New_York").prefs
    assert plain.get(PREF) == expected
    overridden = compose_session_prefs(profile, timezone="America/New_York", extra_prefs={PREF: "198.51.100.9:1"}).prefs
    assert overridden.get(PREF) == expected


def test_the_composition_takes_the_list_by_keyword_only():
    import inspect

    from invisible_core.prefs import compose_session_prefs

    parameter = inspect.signature(compose_session_prefs).parameters.get("udp_stun_servers")
    assert parameter is not None, "the composition does not take the list of the launch"
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY and parameter.default is None
