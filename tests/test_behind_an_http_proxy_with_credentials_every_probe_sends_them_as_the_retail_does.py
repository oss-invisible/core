"""Every probe behind an HTTP proxy with credentials sends ``Proxy-Authorization`` as Firefox retail sends it: the UTF-8 bytes.

THE FACT: Firefox retail builds the header as ``Basic`` and the base64 of the UTF-8 bytes of ``user:pass``
(``netwerk/protocol/http/nsHttpBasicAuth.cpp``, lines 79-86 of ``FIREFOX_159_0_RELEASE``), and the browser of the session does the same
(``juggler/SessionRoute.js``, ``TextEncoder``). A proxy whose password has a character outside ASCII therefore accepts the browser, and the
probes of the exit must send the same bytes or the proxy answers 407 to them and the road is left unmeasured. The probe
on 443 goes through ``requests``, which writes latin-1 (and raises above U+00FF); the probe on 80 writes its head by hand. Both must send the
bytes of the retail, on the same ``CONNECT`` as the browser would.

The fake HTTP proxy of ``tests/_tunnel_lab.py`` asks for credentials and works out the value of the retail inside the double (it never calls
the product), so a header that differs by one byte is answered 407. The browser sends the header when there is a username OR a password, and so do the probes.
"""
from __future__ import annotations

import pytest

from _tunnel_lab import EXIT4, laboratory
from invisible_core import _geo

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _assert_all_accepted(proxy, exit):
    refused = [r for r in proxy.connects() if r.answer == 407]
    assert not refused, "the proxy answered 407 to %d CONNECT:\n%s" % (len(refused), proxy.describe())
    seen = (exit.forms.address, exit.forms.name, exit.forms.port_80)
    assert seen == ("accepted", "accepted", "accepted"), "forms (address, name, port 80) read as %r\n%s" % (seen, proxy.describe())
    assert exit.v4 == EXIT4, "the exit is measured as ever, and it read %r" % (exit.v4,)


@pytest.mark.parametrize("password", ["pw-é42", "pw-€42"], ids=["latin1-range", "beyond-latin1"])
def test_a_password_that_is_not_ascii_reaches_the_proxy_as_the_retail_sends_it_and_every_form_is_accepted(lab, password):
    proxy = lab.proxy("http", addresses=True, names=True, port_80=True, credentials=("user", password))
    exit = _geo.measure_exit(proxy.proxy, ())
    _assert_all_accepted(proxy, exit)


def test_an_ascii_password_is_accepted_by_the_same_double(lab):
    """The positive control of the double: the bytes of an ASCII password are the same in latin-1 and in UTF-8."""
    proxy = lab.proxy("http", addresses=True, names=True, port_80=True, credentials=("user", "pw-ascii-42"))
    exit = _geo.measure_exit(proxy.proxy, ())
    _assert_all_accepted(proxy, exit)


def test_the_double_answers_407_to_credentials_that_are_not_the_bytes_of_the_retail(lab):
    """The negative beside the positive: other credentials than the ones the proxy asks for are answered 407 on every CONNECT."""
    proxy = lab.proxy("http", addresses=True, names=True, port_80=True, credentials=("user", "pw-é42"))
    exit = _geo.measure_exit({**proxy.proxy, "password": "another"}, ())
    connects = proxy.connects()
    assert connects, "no CONNECT reached the proxy"
    assert all(r.answer == 407 for r in connects), "every CONNECT is answered 407:\n%s" % proxy.describe()
    seen = (exit.forms.address, exit.forms.name, exit.forms.port_80)
    assert "accepted" not in seen, "no form is accepted and the forms read %r" % (seen,)


def test_a_password_without_a_username_reaches_the_proxy_as_the_browser_sends_it(lab):
    """The browser sends the header when there is a username or a password (``juggler/SessionRoute.js``, ``proxyAuthorizationHeaderFor``) and the
    core counts the credentials the same way (``ProxyEndpoint.has_credentials``): a probe that sends them only with the username gets 407 where
    the browser passes."""
    proxy = lab.proxy("http", addresses=True, names=True, port_80=True, credentials=("", "pw-é42"))
    exit = _geo.measure_exit(proxy.proxy, ())
    _assert_all_accepted(proxy, exit)
