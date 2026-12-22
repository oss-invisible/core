"""An exit that changes with every connection is measured, marked ``stable`` False, and never refused.

THE CLASS: four providers of five give no session unless the user asks for one, and each connection through them leaves from another
address. The measurement makes every probe once, on a connection of its own (``_geo._probe_the_road``), so it sees as many addresses as it
made probes; it must still find an exit, not refuse the launch, and say that the exit is not stable. With an exit that does not change
the same measurement says ``stable`` True. The fakes are those of ``tests/_tunnel_lab.py`` (loopback, port 0, shut down at the end of the test):
the echo answers a different address to every connection (a counter of the connections it received), the proxies tunnel addresses and names.
"""
from __future__ import annotations

import pytest

from _tunnel_lab import EXIT4, laboratory
from invisible_core import _geo

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]


@pytest.fixture
def rotating(monkeypatch, tmp_path):
    """A laboratory whose echo says ``203.0.113.<n>`` to the n-th connection it receives."""
    yield from laboratory(monkeypatch, tmp_path, address_of=lambda n: "203.0.113.%d" % (n + 10))


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _measure(proxy):
    return _geo.measure_exit(proxy.proxy, ())


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_an_exit_that_rotates_is_seen_marked_not_stable_and_not_refused(rotating, kind):
    proxy = rotating.proxy(kind, addresses=True, names=True)
    exit = _measure(proxy)
    assert exit.seen_error is None, "an exit that rotates was not seen: %s" % exit.seen_error
    assert exit.v4 is not None and exit.seen == exit.v4
    assert _geo.refusal_of(exit, True) is None, "an exit that rotates is not a refusal of the launch"
    assert exit.stable is False, "two answers of one family named two networks: stable must be False"


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_every_probe_that_reaches_the_echo_does_so_once_even_when_the_exit_rotates(rotating, kind):
    """One try, no retry and no other echo: the echo is reached once by the probe by address and once by the probe by name of IPv4 (the
    probes of IPv6 are refused by the proxies of the laboratory before they get there), whatever the addresses they got."""
    proxy = rotating.proxy(kind, addresses=True, names=True)
    _measure(proxy)
    assert rotating.echo.connections == 2, "the echo was reached %d times, one for each probe that gets there" % rotating.echo.connections


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_an_exit_that_does_not_change_is_marked_stable(lab, kind):
    proxy = lab.proxy(kind, addresses=True, names=True)
    exit = _measure(proxy)
    assert exit.seen_error is None and exit.v4 == EXIT4, "the exit was not seen: %s" % exit.seen_error
    assert exit.stable is True, "two answers of one family named one network: stable must be True"


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_one_answer_alone_says_nothing_of_the_stability(lab, kind):
    """A proxy that tunnels only to names answers once (the probe by name of IPv4): nothing was asked twice, so ``stable`` is None."""
    proxy = lab.proxy(kind, addresses=False, names=True)
    exit = _measure(proxy)
    assert exit.v4 == EXIT4 and exit.stable is None
