"""The probes of one measurement of the exit verify against ONE TLS context that reads the bundle of certificate authorities once.

THE SHAPE UNDER TEST: ``urllib3`` makes a TLS context and reads the whole bundle (the ``certifi`` file, about 140 authorities) into it for EVERY
TLS connection. A measurement makes about ten at once (the probes on 443), so the first measurement of a process, where nothing is warm, had
every probe wait for ten reads of the file taking turns under the GIL (10 contexts at once 0.53 s on a PC, each one held up to 0.53 s), and a
slow runner went past the 1.5 s that is half of the slice of a probe: every probe on 443 ``unmeasured`` and no exit seen, while the twins on
port 80 (no TLS) answered. The measurement now makes the context once, before the clock of any probe starts (``_geo._SharedTrust``).

WHAT THE CASES JUDGE, each one by an event and never by a clock:

  * the number of reads of a bundle (``ssl.SSLContext.load_verify_locations``) during ONE measurement behind a SOCKS5 proxy, an HTTP proxy
    and an HTTPS proxy of the laboratory, whose exit is seen: one. The probes on 443 are two or four connections to the echo (by address and by
    name), each of which read the bundle once before. The twin of a probe on port 80 behind an HTTPS proxy opens its own TLS to the proxy
    (``_geo._tunnel_to_port_80``, which keeps ``ssl.create_default_context``: another ClientHello), and is not counted here;
  * the shared context is the one ``urllib3`` makes for the same bundle: the same protocol, options, versions, flags, ciphers and certificate
    store as the context a pool of ``urllib3`` makes by itself for ``ca_certs=<bundle>`` (what the ClientHello that reaches the proxy and the echo is made of);
  * a trust that is not one readable file (a directory, a path that is not there) is not shared: the requests keep what they did.

THE FAKES are those of ``tests/_tunnel_lab.py``; the request is the real ``_geo._http_get`` through the real ``requests``.
"""
from __future__ import annotations

import ssl
import sys

import pytest
import urllib3

from _tunnel_lab import EXIT4, laboratory
from invisible_core import _geo
from invisible_core._trust import Trust
from test_one_measure_of_the_exit_resolves_the_proxy_name_once import https_proxy_by_name  # noqa: F401 - the fixture of an HTTPS proxy of the laboratory

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]


@pytest.fixture
def lab(monkeypatch, tmp_path):
    monkeypatch.setattr(_geo, "_SharedTrust", Trust)   # this file is about the trust: the real one, whatever conftest.py gives
    yield from laboratory(monkeypatch, tmp_path)


def _reads_of_a_bundle(monkeypatch, measure):
    """Every read of a bundle during ``measure()`` (still done), except the ones made for the twins on port 80: ``(reads, what measure returned)``."""
    original = ssl.SSLContext.load_verify_locations
    reads: list = []

    def counting(self, *args, **kwargs):
        frame = sys._getframe(1)
        while frame is not None:
            if frame.f_code.co_name == "_tunnel_to_port_80":
                return original(self, *args, **kwargs)
            frame = frame.f_back
        reads.append((args, kwargs))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", counting)
    return reads, measure()


def _saw(reads, exit, proxy) -> str:
    return "the bundle was read %d times (%r); the exit was (seen, error) = %r\n%s" % (len(reads), reads, (exit.seen, exit.seen_error), proxy.describe())


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_measure_behind_a_proxy_reads_the_bundle_of_authorities_once(lab, monkeypatch, kind):
    proxy = lab.proxy(kind, addresses=True, names=True)
    reads, exit = _reads_of_a_bundle(monkeypatch, lambda: _geo.measure_exit(proxy.proxy, ()))
    assert exit.seen_error is None and exit.seen == EXIT4, "the exit was not measured, the count is of another road: " + _saw(reads, exit, proxy)
    assert len(reads) == 1, "every probe on 443 read the bundle itself instead of the one context of the measurement: " + _saw(reads, exit, proxy)


def test_a_measure_behind_an_https_proxy_reads_the_bundle_of_authorities_once(lab, https_proxy_by_name, monkeypatch):  # noqa: F811 - the fixture imported at the top is the argument
    double = https_proxy_by_name
    reads, exit = _reads_of_a_bundle(monkeypatch, lambda: _geo.measure_exit(double.proxy, ()))
    assert exit.seen_error is None and exit.seen == EXIT4, "the exit was not measured, the count is of another road: " + _saw(reads, exit, double.server)
    assert len(reads) == 1, ("the TLS to the proxy and the TLS to the echo of every probe read the bundle themselves instead of the one context "
                             "of the measurement: " + _saw(reads, exit, double.server))


def test_the_shared_context_is_the_one_urllib3_makes_for_the_same_bundle(lab, monkeypatch):
    trust = _geo._SharedTrust.of_requests()
    assert trust is not None, "REQUESTS_CA_BUNDLE is one readable file here, and no context was made for it"
    made: list = []
    real_wrap = urllib3.connection.ssl_wrap_socket

    def recording(*args, **kwargs):
        made.append(kwargs["ssl_context"])
        return real_wrap(*args, **kwargs)

    monkeypatch.setattr(urllib3.connection, "ssl_wrap_socket", recording)
    pool = urllib3.HTTPSConnectionPool("127.0.0.1", lab.echo.port, cert_reqs="CERT_REQUIRED", ca_certs=trust.bundle, retries=False)
    try:
        assert pool.request("GET", "/trace").status == 200, "the pool of urllib3 did not reach the echo of the laboratory"
    finally:
        pool.close()
    assert len(made) == 1, "the pool made %d contexts for one connection" % len(made)
    own, shared = made[0], trust.context

    def read(context: ssl.SSLContext) -> dict:
        return {"protocol": context.protocol, "options": context.options, "verify_mode": context.verify_mode, "check_hostname": context.check_hostname,
                "verify_flags": context.verify_flags, "minimum_version": context.minimum_version, "maximum_version": context.maximum_version,
                "ciphers": [cipher["name"] for cipher in context.get_ciphers()], "post_handshake_auth": context.post_handshake_auth,
                "hostname_checks_common_name": context.hostname_checks_common_name, "store": context.cert_store_stats()}

    assert read(shared) == read(own), "the shared context differs from the one urllib3 makes: %r\nversus\n%r" % (read(shared), read(own))


def test_a_trust_that_is_not_one_readable_file_is_not_shared(lab, monkeypatch, tmp_path):
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(tmp_path))
    assert _geo._SharedTrust.of_requests() is None, "a directory of authorities is the business of the pool, not of a context made beforehand"
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(tmp_path / "there-is-no-such-bundle.pem"))
    assert _geo._SharedTrust.of_requests() is None, "a path that is not there is an error of the request, not a context"
