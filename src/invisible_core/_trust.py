"""Who the core trusts over TLS, said once: for the measure of the exit and for every download (engine, GeoIP, intermediates).

A retail Firefox on Windows also trusts the authorities the system holds, so behind a proxy that inspects TLS (its authority is in the
store of Windows, put there by the administrator of the PC) it works. ``requests`` trusts only the ``certifi`` file: there the measure failed
and nothing was downloaded. The core trusts that file AND the authorities of the system (``SSLContext.load_default_certs``: the ``ROOT`` and
``CA`` stores of Windows, the store of OpenSSL elsewhere). A bundle the user chose (:func:`chosen_bundle`) is the whole trust: nothing is added."""

from __future__ import annotations

import os
import ssl
import types
from typing import Any, Optional

import requests
import urllib3.util.ssl_

from . import environment
from ._proxy import clean_cause, without_credentials
from ._waits import about_to_wait


def chosen_bundle() -> Optional[str]:
    """The bundle of authorities the user named, as ``requests`` reads it (``REQUESTS_CA_BUNDLE``, then ``CURL_CA_BUNDLE``), or ``None``."""
    return os.environ.get(environment.CA_BUNDLE) or os.environ.get(environment.CURL_CA_BUNDLE) or None


def _add_the_system_authorities(context: ssl.SSLContext) -> None:
    """``context`` also trusts the authorities of the system. Two flags that Python 3.13 (and ``urllib3``) turn on are taken off.
    ``VERIFY_X509_STRICT`` refuses authorities that lack an extension of RFC 5280, which Firefox accepts, and those of inspecting proxies
    are often such. ``VERIFY_X509_PARTIAL_CHAIN`` makes any certificate of the store a trust anchor, and on Windows
    ``load_default_certs`` also loads the ``CA`` store (the intermediates): an intermediate would be trusted whatever its root is, where
    Firefox uses intermediates only to build a chain."""
    context.load_default_certs()
    context.verify_flags &= ~(getattr(ssl, "VERIFY_X509_STRICT", 0) | getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0))


def socket_context() -> ssl.SSLContext:
    """The context of a TLS connection the core opens on its own socket (the ``CONNECT`` to port 80 through an HTTPS proxy)."""
    chosen = chosen_bundle()
    context = ssl.create_default_context(cafile=chosen or requests.certs.where())
    if chosen is None:
        _add_the_system_authorities(context)
    context.minimum_version = ssl.TLSVersion.TLSv1_2    # the default of Python and the floor of Firefox (`security.tls.version.min`)
    return context


# ⛔ THE FILE OF CERTIFICATE AUTHORITIES A MEASURE TRUSTS IS READ ONCE PER MEASURE, BEFORE THE CLOCK OF ANY PROBE STARTS, and every probe of the
# measure verifies against that one context (:class:`Trust`). ``urllib3`` makes a TLS context and reads the whole bundle into it (the
# ``certifi`` file, about 140 authorities) for EVERY connection: a measure makes about ten TLS connections to the echoes at once, so the
# first measure of a process (the first use of TLS in it: nothing is warm) had every probe wait for ten reads of the file taking turns under
# the GIL (measured: 10 contexts at once 0.53 s, each one held up to 0.53 s, on a PC; a runner with two processors goes past the 1.5 s that
# is half of the slice of a probe, and a probe that waited that long is ``unmeasured``). The context is the one ``urllib3`` makes for
# ``verify=<bundle>``, with the arguments it gives (``create_urllib3_context`` of the default protocol and a required certificate) and the
# bundle ``requests`` itself picks for the pool (``cert_verify``): the same options, ciphers, versions and protocols, so the ClientHello that
# reaches the proxy and the echo is the one it was (a retail Firefox does not read a file for each connection either).
class Trust:
    """One TLS context that trusts the bundle ``requests`` hands every pool (``REQUESTS_CA_BUNDLE``, ``CURL_CA_BUNDLE`` or its own file, then
    with the authorities of the system), made once by :meth:`of_requests`. :meth:`apply` hands it to the pool of a request (the TLS to the
    destination) and :attr:`context` to the proxy manager of an HTTPS proxy (the TLS to the proxy): the pool then reads no file."""

    def __init__(self, bundle: str, context: "ssl.SSLContext") -> None:
        self.bundle = bundle
        self.context = context

    @classmethod
    def of_requests(cls) -> "Optional[Trust]":
        """The context of the bundle ``requests`` is about to use for a ``verify=True`` request, or ``None`` when that trust is not one
        readable file (a directory, a path that is not there): the requests then keep what they do on their own."""
        try:
            with requests.Session() as session:
                verify = session.merge_environment_settings("https://echo.invalid/", {}, None, None, None)["verify"]
            pool = types.SimpleNamespace()   # what ``cert_verify`` writes the trust of a pool on
            requests.adapters.HTTPAdapter().cert_verify(pool, "https://echo.invalid/", verify, None)
            bundle = getattr(pool, "ca_certs", None)   # a directory of authorities is set as ``ca_cert_dir``, not here
            if not isinstance(bundle, str) or not os.path.isfile(bundle):
                return None
            # The arguments with which ``urllib3.connection._ssl_wrap_socket_and_match_hostname`` makes the context of a connection that was
            # given none, then what ``ssl_wrap_socket`` does with ``ca_certs``.
            context = urllib3.util.ssl_.create_urllib3_context(
                ssl_version=urllib3.util.ssl_.resolve_ssl_version(None), ssl_minimum_version=None, ssl_maximum_version=None,
                cert_reqs=urllib3.util.ssl_.resolve_cert_reqs("CERT_REQUIRED"))
            context.load_verify_locations(cafile=bundle)
            if chosen_bundle() is None:
                _add_the_system_authorities(context)
        except (OSError, ssl.SSLError, ValueError, TypeError):
            return None
        return cls(bundle, context)

    def apply(self, pool: Any) -> None:
        """Make ``pool`` (an ``HTTPSConnectionPool`` whose trust ``cert_verify`` just wrote) verify with the shared context: only when its
        trust is the bundle of this one; any other pool is left as it is."""
        conn_kw = getattr(pool, "conn_kw", None)
        if conn_kw is None or getattr(pool, "ca_certs", None) != self.bundle or getattr(pool, "ca_cert_dir", None):
            return
        pool.ca_certs = None   # ``ssl_wrap_socket`` reads the file again for a context that is given a ``ca_certs``
        conn_kw["ssl_context"] = self.context


class Adapter(requests.adapters.HTTPAdapter):
    """An adapter whose pools, and whose TLS to an HTTPS proxy, verify with ``trust`` (``None``: as ``requests`` does on its own)."""

    def __init__(self, trust: Optional[Trust] = None, **kwargs: Any) -> None:
        self._trust = trust
        super().__init__(**kwargs)

    def cert_verify(self, conn, url, verify, cert):
        super().cert_verify(conn, url, verify, cert)
        if self._trust is not None:
            self._trust.apply(conn)

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        if self._trust is not None and not proxy.lower().startswith("socks"):   # a SOCKS manager of urllib3 takes no context for the proxy
            # urllib3 reads ``proxy_ssl_context`` only to open TLS to the proxy itself (urllib3/connection.py:834-836, 875-876 and 943-955, 2.8.0): for an
            # HTTP proxy the context is kept and never used, so the proxy is not told apart by its scheme here, and the TLS to an HTTPS proxy reads no file either
            proxy_kwargs.setdefault("proxy_ssl_context", self._trust.context)
        return super().proxy_manager_for(proxy, **proxy_kwargs)


def _request(method: str, url: str, trust: Optional[Trust], kwargs: "dict[str, Any]") -> "requests.Response":
    """``requests.request`` with the trust of this module."""
    about_to_wait()
    with requests.Session() as session:
        adapter = Adapter(trust or Trust.of_requests())
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        try:
            return session.request(method, url, **kwargs)
        except (requests.RequestException, ValueError) as exc:
            # requests quotes a proxy of the environment it cannot parse, password and all: said again without it, as
            # an error of the same kind, so whoever catches it still does.
            if clean_cause(exc) is not None:
                raise
            kind = type(exc) if isinstance(exc, requests.RequestException) else ValueError
            raise kind(without_credentials(str(exc))) from None


def get(url: str, *, trust: Optional[Trust] = None, **kwargs: Any) -> "requests.Response":
    return _request("GET", url, trust, kwargs)


def post(url: str, **kwargs: Any) -> "requests.Response":
    return _request("POST", url, None, kwargs)


def head(url: str, **kwargs: Any) -> "requests.Response":
    kwargs.setdefault("allow_redirects", False)   # as ``requests.head``
    return _request("HEAD", url, None, kwargs)
