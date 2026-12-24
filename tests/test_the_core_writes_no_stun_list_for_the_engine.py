"""page-15, core-12: the engine asks no STUN server for the exit, so the core writes it no list.

The list of STUN servers of a session (``udp_stun_servers``) is where the Python process measures the UDP of a SOCKS5
proxy from. No pref carries it to the browser: the IPv6 host address of a PeerConnection is the address of the exit,
carried by the ``road``.
"""
from __future__ import annotations

import inspect

from invisible_core import _geo, config
from invisible_core._fpforge import generate_profile
from invisible_core.launch import build_launch_plan
from invisible_core.prefs import compose_session_prefs

from tests._exit_support import an_exit

#: Two servers of a test: an IPv4 one and an IPv6 one in 3fff::/20 (RFC 9637, documentation).
CUSTOM = ["198.51.100.1:3478", "[3fff:0:1::1]:3478"]


def test_a_launch_writes_no_stun_pref_into_the_user_js(monkeypatch, tmp_path):
    monkeypatch.setattr(_geo, "measure_exit", lambda proxy=None, stun_servers=(), **kw: an_exit("203.0.113.7", v6="3fff:0:1:2::abcd"))
    build_launch_plan(42, profile_dir=tmp_path, binary_path="firefox", timezone="America/New_York", locale="en-US",
                      udp_stun_servers=CUSTOM)
    user_js = (tmp_path / "user.js").read_text(encoding="utf-8")
    assert "stun_servers" not in user_js
    assert not [s for s in CUSTOM if s in user_js]
    prefs = config.get_default_stealth_prefs(seed=42, timezone="America/New_York", locale="en-US", udp_stun_servers=CUSTOM)
    assert not [k for k in prefs if "stun_servers" in k]
    composed = compose_session_prefs(generate_profile(seed=42), timezone="America/New_York").prefs
    assert not [k for k in composed if "stun_servers" in k]


def test_the_composition_takes_no_stun_list():
    assert "udp_stun_servers" not in inspect.signature(compose_session_prefs).parameters
