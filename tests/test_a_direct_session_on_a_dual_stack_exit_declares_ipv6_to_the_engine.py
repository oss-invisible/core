"""A direct session whose exit has IPv6 declares IPv6 to the engine, with the /64 of the exit; one whose exit has none declares none.

The boundary is the environment variable the launch composes for the engine, ``STEALTHFOX_WEBRTC_NETWORK``
(``v4=<private address>;v6=<0|1>;p6=<prefix>``), as ``build_launch_plan`` returns it, and the one place the network is faked is
``invisible_core._geo._http_get``, the request of every echo of the exit. Until the declaration followed the exit, ``v6`` was ``0``
for every session: the engine switched IPv6 off for the whole browser, on a network where a retail Firefox connects over IPv6 first,
and a site that reads the family of a request saw the one it did not expect.

SELF-CONTAINED ON PURPOSE. The job that proves a regression test red (``scripts/ci_regressions.py``, ``regressions-prove``) runs the
file on the parent of the fix, with the files the fix changed at their old version, so this file imports nothing the fix added
(``_exit_support``, the shared constants of the other tests): it needs only the public ``build_launch_plan`` and the request seam
``_geo._http_get``, which both versions have. The addresses are documentation ones (203.0.113.0/24 and 3fff::/20, RFC 9637, a global
unicast prefix the engine accepts as the network of a home).
"""
from __future__ import annotations

import socket

import pytest

from invisible_core import _geo, build_launch_plan

pytestmark = pytest.mark.unit

EXIT4 = "203.0.113.7"
EXIT6 = "3fff:0:1:2::abcd"
PREFIX6 = "3fff:0:1:2::/64"


class _Reply:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _the_exit_answers(monkeypatch, *, over_ipv6):
    """Every echo answers by the family its request is bound to: IPv6 with ``EXIT6`` (or cannot connect, when the exit has none),
    anything else with ``EXIT4``. The default of ``family`` is the one of the real ``_http_get``."""
    def fake_get(url, proxies=None, timeout=None, family=socket.AF_INET):
        if family == socket.AF_INET6:
            if not over_ipv6:
                raise ConnectionError("no route over IPv6")
            return _Reply(EXIT6)
        return _Reply(EXIT4)

    monkeypatch.setattr(_geo, "_http_get", fake_get)


def _declared_network(tmp_path) -> str:
    plan = build_launch_plan(42, profile_dir=tmp_path, binary_path="firefox", timezone="America/New_York", locale="en-US")
    return plan.env["STEALTHFOX_WEBRTC_NETWORK"]


def test_a_direct_session_on_a_dual_stack_exit_declares_ipv6_and_the_prefix_of_the_exit(monkeypatch, tmp_path):
    _the_exit_answers(monkeypatch, over_ipv6=True)
    declared = _declared_network(tmp_path)
    assert declared.endswith(";v6=1;p6=" + PREFIX6), "the exit has IPv6 (%s) and the session declared %r" % (EXIT6, declared)


def test_a_direct_session_on_an_exit_with_no_ipv6_declares_none(monkeypatch, tmp_path):
    """The positive beside the negative: the declaration follows the exit, it is not a constant."""
    _the_exit_answers(monkeypatch, over_ipv6=False)
    declared = _declared_network(tmp_path)
    assert declared.endswith(";v6=0;p6="), "the exit has no IPv6 and the session declared %r" % declared
