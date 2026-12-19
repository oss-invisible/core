"""The check of a session behind a proxy asks the proxy only the probes of the form its road uses.

What a site cannot see is not the point here; the point is what the USER'S PROXY is asked. The exit of a session is measured once at its
birth, with every probe and every twin (20 connections with the real echoes), and the forms the proxy accepted are the record of the
road. The periodic check of a session passes that record (``known_forms``): it asks only the probes of the form the road uses (by address
when the proxy accepted an address, else by name), with no twin on port 80 and no probe of the other form, so it opens one connection per
probe of one form (5 with the real echoes) and not the whole measurement again. With no record (``known_forms=None``) it is the birth:
the whole measurement, as the contrast.

The fakes are those of ``tests/_tunnel_lab.py``: loopback, port 0, shut down at the end of the test. The port of the TLS echo stands for
443 there.
"""
from __future__ import annotations

import pytest

from _tunnel_lab import EXIT4, laboratory
from invisible_core import _exit, _geo

# The record of a road (``Forms`` and its two answers) is read by name, so the file is collected on the code before it too, where its
# tests fail.
ACCEPTED, REFUSED, Forms = (getattr(_exit, name, None) for name in ("ACCEPTED", "REFUSED", "Forms"))

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_road_that_accepts_addresses_is_checked_by_address_alone(lab, kind):
    proxy = lab.proxy(kind, addresses=True, names=True, port_80=True)
    known = Forms(ACCEPTED, ACCEPTED, ACCEPTED)
    exit = _geo.measure_exit(proxy.proxy, (), known_forms=known)
    requests = proxy.connects()
    assert requests, "the proxy was asked nothing\n" + proxy.describe()
    assert all(r.port == lab.echo.port for r in requests), "a request went to another port than the echo (443)\n" + proxy.describe()
    assert all(r.atyp in (1, 4) for r in requests), "a probe by name was made\n" + proxy.describe()
    assert not [r for r in requests if r.port == 80] and not lab.plain.requests, "a twin on port 80 was made\n" + proxy.describe()
    assert exit.v4 == EXIT4, "the exit is measured by the probes of the one form: %r" % (exit,)
    assert exit.forms == known, "the forms are the record of the birth, not what one round of one form says: %r" % (exit.forms,)


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_road_that_accepts_names_only_is_checked_by_name_alone(lab, kind):
    proxy = lab.proxy(kind, addresses=False, names=True, port_80=True)
    known = Forms(name=ACCEPTED, address=REFUSED, port_80=ACCEPTED)
    exit = _geo.measure_exit(proxy.proxy, (), known_forms=known)
    requests = proxy.connects()
    assert requests, "the proxy was asked nothing\n" + proxy.describe()
    assert all(r.port == lab.echo.port for r in requests), "a request went to another port than the echo (443)\n" + proxy.describe()
    assert all(r.atyp == 3 for r in requests), "a probe by address was made\n" + proxy.describe()
    assert not [r for r in requests if r.port == 80] and not lab.plain.requests, "a twin on port 80 was made\n" + proxy.describe()
    assert exit.v4 == EXIT4, "the exit is measured by the probes of the one form: %r" % (exit,)
    assert exit.forms == known, "the forms are the record of the birth: %r" % (exit.forms,)


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_road_with_no_record_is_measured_whole_as_at_its_birth(lab, kind):
    """The contrast: the same proxy as the first test, asked with no record of the road."""
    proxy = lab.proxy(kind, addresses=True, names=True, port_80=True)
    _geo.measure_exit(proxy.proxy, (), known_forms=None)
    requests = proxy.connects()
    assert [r for r in requests if r.port == 80], "the birth of a road makes the twins on port 80\n" + proxy.describe()
    assert [r for r in requests if r.atyp == 3] and [r for r in requests if r.atyp in (1, 4)], \
        "the birth of a road asks by name and by address\n" + proxy.describe()
