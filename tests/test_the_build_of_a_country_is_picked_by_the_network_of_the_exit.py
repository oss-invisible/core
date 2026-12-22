"""The Firefox build of a session in a country is picked by the identity of its exit NETWORK, not by the whole address.

An IPv6 exit changes its low 64 bits with every temporary address (RFC 4941) and with the rotation of a proxy inside its prefix, so
hashing the whole address would change the language of a session that comes back from the same network. The identity is the IPv4
address as it is, and for an IPv6 address its /64. IPv4 keeps the pick it always had.
"""
from __future__ import annotations

import hashlib
import ipaddress

import pytest

from invisible_core._locale import _COUNTRY_FIREFOX_BUILDS, _country_build

pytestmark = pytest.mark.unit

COUNTRY = "BE"          # several builds in measured proportions


def _old_pick(country, ip):
    """The pick of the whole address, as it was: the control that the two addresses below differ on it."""
    from invisible_core._locale import exact_sum

    shares = _COUNTRY_FIREFOX_BUILDS[country]
    text = ipaddress.ip_address(ip).compressed
    point = int.from_bytes(hashlib.sha256(text.encode("ascii")).digest()[:8], "big") / 2 ** 64 * exact_sum(w for _, w in shares)
    for build, weight in shares:
        point -= weight
        if point < 0:
            return build
    return shares[-1][0]


def _two_addresses_of_one_prefix_the_whole_address_splits():
    """Two addresses of one /64 in 3fff::/20 (RFC 9637) whose whole-address pick differs: found, not chosen by hand."""
    for i in range(1, 5000):
        a, b = "3fff:0:1:2::%x" % i, "3fff:0:1:2::%x" % (i + 7919)
        if _old_pick(COUNTRY, a) != _old_pick(COUNTRY, b):
            return a, b
    raise AssertionError("no two addresses found")


def test_two_addresses_of_one_prefix_give_the_same_build():
    a, b = _two_addresses_of_one_prefix_the_whole_address_splits()
    assert _old_pick(COUNTRY, a) != _old_pick(COUNTRY, b), "the control: the whole address would split them"
    assert _country_build(COUNTRY, a) == _country_build(COUNTRY, b)


def test_every_address_of_one_prefix_gives_one_build():
    builds = {_country_build(COUNTRY, "3fff:0:1:2:%x:%x:%x:%x" % (i, i * 3, i * 7, i * 11)) for i in range(1, 200)}
    assert len(builds) == 1


def test_different_prefixes_still_spread_over_the_builds():
    builds = {_country_build(COUNTRY, "3fff:0:%x:2::1" % i) for i in range(1, 400)}
    assert len(builds) > 1


def test_an_ipv4_address_gets_the_pick_it_always_had():
    for i in range(1, 300):
        ip = "203.0.113.%d" % (i % 255 + 1) if i < 255 else "198.51.100.%d" % (i % 255 + 1)
        assert _country_build(COUNTRY, ip) == _old_pick(COUNTRY, ip), ip


def test_the_identity_of_the_exit_and_the_pick_of_the_build_use_the_same_function():
    """One place for the rule: ``Exit.seen_identity`` is ``network_identity(seen)``, and the pick of the build hashes that same
    identity (so two exits in one /64 have one identity and one build)."""
    from invisible_core import _locale
    from invisible_core._exit import Exit, network_identity, Forms, UNMEASURED

    a, b = _two_addresses_of_one_prefix_the_whole_address_splits()
    first, second = Exit(a, None, a, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None), Exit(b, None, b, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None)
    assert first.seen_identity == second.seen_identity == "3fff:0:1:2::/64" == network_identity(a)
    assert Exit("203.0.113.7", "203.0.113.7", None, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None).seen_identity == "203.0.113.7"
    assert Exit(None, None, None, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None).seen_identity is None
    assert _locale.network_identity is network_identity, "the language keeps no copy of the rule"
    assert not hasattr(_locale, "_network_identity")
