"""Behind a proxy that inspects TLS the certificates are signed by an authority the administrator of the PC put in the store of the system.
A retail Firefox trusts it and works; the core trusted only the ``certifi`` file, so the exit was not measured, the browser did not start and
nothing could be downloaded. Who the core trusts is said once (:mod:`invisible_core._trust`).

The double is an authority of its own, the certificate of the laboratory's echo, put where OpenSSL looks for the authorities of the system
(``SSL_CERT_FILE``, read by ``load_default_certs`` on Windows too, after the stores): the real stores of the machine are not touched, and
``certifi`` does not hold it.
"""
from __future__ import annotations

import os
import socket
import ssl
import sys

import pytest
import requests

from _tunnel_lab import EXIT4, laboratory
from invisible_core import _geo, _intermediates, download
from invisible_core._trust import Trust
from test_one_measure_of_the_exit_resolves_the_proxy_name_once import https_proxy_by_name  # noqa: F401 - the fixture of an HTTPS proxy of the laboratory

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]


@pytest.fixture
def lab(monkeypatch, tmp_path):
    monkeypatch.setattr(_geo, "_SharedTrust", Trust)   # this file is about the trust: the real one, whatever conftest.py gives
    yield from laboratory(monkeypatch, tmp_path)


def _only_the_system_trusts_the_laboratory(monkeypatch):
    """The bundle of the laboratory becomes the system's: no bundle of the user is left, and ``certifi`` does not hold these certificates."""
    bundle = os.environ["REQUESTS_CA_BUNDLE"]
    monkeypatch.delenv("REQUESTS_CA_BUNDLE")
    monkeypatch.delenv("CURL_CA_BUNDLE", raising=False)
    monkeypatch.setenv("SSL_CERT_FILE", bundle)


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_the_exit_is_measured_behind_a_proxy_whose_authority_only_the_system_trusts(lab, monkeypatch, kind):
    _only_the_system_trusts_the_laboratory(monkeypatch)
    proxy = lab.proxy(kind, addresses=True, names=True)
    exit = _geo.measure_exit(proxy.proxy, ())
    assert exit.seen_error is None and exit.seen == EXIT4, "%r\n%s" % (exit.seen_error, proxy.describe())


def test_the_exit_is_measured_behind_an_https_proxy_whose_authority_only_the_system_trusts(lab, monkeypatch, https_proxy_by_name):  # noqa: F811 - the fixture imported at the top
    """The TLS to the proxy itself, of the probes on 443 and of their twins on port 80 (``_trust.socket_context``)."""
    _only_the_system_trusts_the_laboratory(monkeypatch)
    double = https_proxy_by_name
    exit = _geo.measure_exit(double.proxy, ())
    assert exit.seen_error is None and exit.seen == EXIT4 and exit.forms.port_80 == "accepted", \
        "%r %r\n%s" % (exit.seen_error, exit.forms, double.server.describe())


def test_a_download_trusts_the_authorities_of_the_system(lab, monkeypatch, tmp_path):
    _only_the_system_trusts_the_laboratory(monkeypatch)
    url = "https://127.0.0.1:%d/trace" % lab.echo.port
    assert b"ip=" in _intermediates._get(url)
    into = tmp_path / "asset.bin"
    download._download_file(url, into)
    assert b"ip=" in into.read_bytes()


@pytest.mark.parametrize("variable", ["REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"])
def test_a_bundle_the_user_chose_is_the_whole_trust(lab, monkeypatch, variable):
    from invisible_core import _trust

    _only_the_system_trusts_the_laboratory(monkeypatch)
    monkeypatch.setenv(variable, requests.certs.where())   # a choice that does not hold the authority of the system's store
    with pytest.raises(requests.exceptions.SSLError):
        _trust.get("https://127.0.0.1:%d/trace" % lab.echo.port)
    with pytest.raises(ssl.SSLCertVerificationError):
        with socket.create_connection(("127.0.0.1", lab.echo.port)) as sock:
            _trust.socket_context().wrap_socket(sock, server_hostname="127.0.0.1")


def test_an_authority_without_the_extensions_python_now_asks_for_is_not_refused(lab, monkeypatch):
    """Python 3.13 refuses by default (``VERIFY_X509_STRICT``) an authority that lacks an extension of RFC 5280; Firefox does not."""
    from invisible_core import _trust

    _only_the_system_trusts_the_laboratory(monkeypatch)
    strict = getattr(ssl, "VERIFY_X509_STRICT", 0)
    trust = _trust.Trust.of_requests()
    assert trust is not None
    assert not trust.context.verify_flags & strict and not _trust.socket_context().verify_flags & strict


def test_an_intermediate_of_the_system_store_is_not_an_anchor(lab, monkeypatch):
    """``load_default_certs`` also loads the intermediates of Windows: with ``VERIFY_X509_PARTIAL_CHAIN`` (on by default from Python 3.13,
    and set by ``urllib3``) each of them would be an anchor of its own. Firefox uses them only to build a chain up to a root."""
    from invisible_core import _trust

    _only_the_system_trusts_the_laboratory(monkeypatch)
    partial = getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
    made = ssl.SSLContext.load_default_certs

    def loading_with_the_flag_set(context, *args, **kwargs):
        context.verify_flags |= partial
        made(context, *args, **kwargs)

    monkeypatch.setattr(ssl.SSLContext, "load_default_certs", loading_with_the_flag_set)
    trust = _trust.Trust.of_requests()
    assert trust is not None
    assert not trust.context.verify_flags & partial and not _trust.socket_context().verify_flags & partial


def test_the_trust_holds_the_certificates_of_the_real_store(monkeypatch):
    """No double: what the system of the machine that runs this gives ``load_default_certs`` is trusted. On Windows those are the certificates
    of its stores, and ``certifi`` does not hold all of them; elsewhere OpenSSL may list none before it uses them."""
    from invisible_core import _trust

    for variable in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.delenv(variable, raising=False)
    system = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    system.load_default_certs()
    of_the_system = set(system.get_ca_certs(binary_form=True))
    if sys.platform == "win32":
        certifi_only = ssl.create_default_context(cafile=requests.certs.where())
        assert of_the_system - set(certifi_only.get_ca_certs(binary_form=True)), "this Windows holds nothing that certifi lacks"
    trust = _trust.Trust.of_requests()
    assert trust is not None
    for context in (trust.context, _trust.socket_context()):
        assert not of_the_system - set(context.get_ca_certs(binary_form=True))
