"""Resolve the session timezone from the exit it leaves from (``timezone="auto"``), and measure that exit.

Approach B: measure the exit ONCE (:func:`measure_exit`, one :class:`invisible_core._exit.Exit`) - by requests routed
*through the proxy* when one is set, otherwise direct requests that see the host's own public address - then map the
address a site sees (``Exit.seen``) to an IANA timezone with an offline mmdb
(``daijro/geoip-all-in-one``, downloaded + cached by ``_geoip_db.py``). The same measurement says whether the exit has IPv4
and IPv6 (``Exit.v4``, ``Exit.v6``, which the declared network follows) and what the proxy's UDP relay carries
(``Exit.udp_verdict``).

Precedence (see ``prepare_session_geo``):

    explicit IANA   → unchanged   explicit always wins
    "" / "auto"     → egress      ALWAYS resolve. With a proxy, from the proxy
                                  egress IP; without a proxy, from the host's
                                  own public address. This is the default.

On failure: raise, with a proxy or without one. "auto" promises the zone of
the egress, and the success path resolves it from the exit address even without a
proxy BECAUSE the host's zone can be wrong: a server kept in UTC whose public
address is in another country. Until 47.41.0 a failure without a proxy fell
back to the host's zone in silence - offline, or a GeoIP database that could
not be written (invisible_dots, a read-only cache) - which handed exactly that
server a zone contradicting its address, with no warning. The error names the
cause and the remedy: an explicit IANA zone, or a writable cache.
"""
from __future__ import annotations

import base64
import copy
import functools
import ipaddress
import os
import queue
import re
import socket
import ssl
import sys
import threading
import time
import types
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple
from urllib.parse import quote, urlsplit
# At import, as in prefs.py: zoneinfo resolves its search path from the real
# platform the first time it is imported.
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
import socks
import urllib3.connection
import urllib3.connectionpool
import urllib3.contrib.socks
import urllib3.exceptions
import urllib3.util.connection
import urllib3.util.ssl_

from . import _udp_exit, environment
from .constants import USER_AGENT
from ._exit import ACCEPTED, REFUSED, UNMEASURED, Exit, Forms, network_identity, prefix6_of
from ._geoip_db import ensure_geoip_mmdb
from ._geoposition import DeclaredPosition, position_to_declare
from ._locale import SessionLocale, _decide
from ._proxy import ProxyEndpoint, Road, parse_proxy, road_of


class GeoTimezoneError(RuntimeError):
    """Raised when ``timezone="auto"`` cannot resolve a valid IANA zone.

    Carries ``kind`` - one of the keys of :data:`_REMEDY` - and, for a discovery
    failure, one :class:`_Attempt` per endpoint. Read those instead of matching
    on the prose: the message is written for a person, the attributes are the
    part a caller may branch on.
    """

    def __init__(self, message: str, *, kind: str = "unknown",
                 attempts: "tuple[_Attempt, ...]" = ()) -> None:
        super().__init__(message)
        self.kind = kind
        self.attempts = attempts


class _Attempt(NamedTuple):
    """One endpoint tried, and what came back from it."""

    url: str
    seconds: float
    kind: str
    detail: str

    def line(self) -> str:
        return f"  {self.url:<32} {self.seconds:5.2f}s  {self.kind}: {self.detail}"


# What each failure MEANS, and what to do about it. TWO strings per class: the
# advice when a proxy is in the request path, and the advice for a direct
# request. They are not interchangeable, and one string per class was a defect
# of exactly the kind this whole change exists to remove: on the direct path the
# message read "could not discover the egress IP directly (no proxy set): the
# proxy HOSTNAME does not resolve - check it for a typo", which denies a proxy
# and blames one in the same sentence, and sends the reader to a config line
# that is empty.
#
# The CLASS names the MECHANISM and never the path, which is what lets
# `_classify` stay a pure function of the exception. Only the advice knows
# whether a proxy exists, and the caller is the one that already knows it, so
# nothing computes that fact twice.
#
# Three families, and telling them apart is the first thing to know when a
# launch dies, because they are fixed in three different places:
#   the transport   the proxy, the credentials, the local network
#   endpoint_*      a third-party echo service   (theirs, usually transient)
#   the rest        the geoip database           (a download, a disk, the data)
_REMEDY = {
    # class:                   (a proxy is in the path,  the request went direct)
    "proxy_auth": (
        "the proxy refused the credentials - check username/password",
        "something on this network demanded proxy credentials, so a transparent "
        "proxy is intercepting the request"),
    "proxy_rejected": (
        "the proxy answered but did not open the tunnel - check the plan, the "
        "target, or an allowlist on the provider side",
        "something on this network did not open the tunnel, so a transparent "
        "proxy is intercepting the request"),
    # `{install}` is the one command in this table, and it is not written here:
    # `_remedy` fills it in for the tool that installed the core, because the
    # environment the README makes has no pip (`installer.py`).
    "socks_missing": (
        "a socks:// proxy needs PySocks - {install}",
        "a socks:// proxy needs PySocks - {install}"),
    "dns_failure": (
        "the proxy HOSTNAME does not resolve - check it for a typo",
        "the echo endpoint hostname does not resolve, so this host has no working "
        "DNS - not a proxy problem, there is no proxy here"),
    "connect_failed": (
        "nothing accepted a connection at the proxy host:port",
        "no route to the echo endpoint from this host - the network is down or "
        "something is refusing the connection"),
    "read_timeout": (
        "the proxy accepted the connection and then never answered",
        "the endpoint accepted the connection and then never answered"),
    # A SOCKS proxy whose TCP connection opened and whose negotiation got no answer before the deadline, on the connection and on its backup.
    "socks_unanswered": (
        "the proxy accepted the connection and never answered the SOCKS negotiation - it is up but opens no tunnel in time, so check "
        "the proxy and what it is asked to reach",
        "something on this network accepted the connection and never answered the SOCKS negotiation, so a transparent proxy is "
        "intercepting the request"),
    "tls_failed": (
        "TLS to the endpoint failed THROUGH the proxy, which is what an "
        "intercepting proxy looks like - check the certificate chain",
        "TLS to the endpoint failed, which is what a captive portal or a "
        "TLS-inspecting middlebox looks like - check the certificate chain"),
    "endpoint_http_error": (
        "the echo endpoint itself answered with an error, which is a third-party "
        "outage rather than a fault on this side",
        "the echo endpoint itself answered with an error, which is a third-party "
        "outage rather than a fault on this side"),
    "endpoint_not_an_ip": (
        "the reply was not an IP address - something is intercepting the request "
        "(a captive portal, or a proxy error page)",
        "the reply was not an IP address - something on this network is "
        "intercepting the request, most likely a captive portal"),
    "not_routing": (
        "the reply was a PRIVATE address, so the request never left the local "
        "network - the proxy is not routing to the internet",
        "the reply was a PRIVATE address, so the request never left the local "
        "network - something here answered on the endpoint's behalf"),
    # Raised for a direct session only. The machine a session declares always has an IPv4 adapter (decision page-15), so a
    # direct session on an exit that has no IPv4 is not supported; with a proxy it is.
    "ipv6_only_no_proxy": (
        "an exit that has IPv6 and no IPv4 is supported behind a proxy: this class "
        "is raised for a direct session only, and never for this one",
        "an IPv6-only host without a proxy is not supported: the machine a session "
        "declares always has an IPv4 adapter, so a direct session needs an exit "
        "that has IPv4. Use a proxy, or run on a network that has IPv4"),
    "no_endpoint_tried": (
        "the budget expired before a single endpoint could be contacted, so "
        "nothing below was measured - raise `budget`, or find what delayed the "
        "caller before this step",
        "the budget expired before a single endpoint could be contacted, so "
        "nothing below was measured - raise `budget`, or find what delayed the "
        "caller before this step"),
    # Phrased to follow "the egress IP is <ip>, ... but", which is how the raise
    # in `_geoip_database` reads it. Repeating "the egress IP was found" here
    # would say it twice in one sentence.
    "geoip_unavailable": (
        "the geoip database could not be obtained, so nothing can be mapped - a "
        "download or a disk problem, NOT a proxy problem",
        "the geoip database could not be obtained, so nothing can be mapped - a "
        "download or a disk problem"),
    "geoip_unreadable": (
        "the geoip database is on disk but could not be opened or read - a "
        "damaged file or a path the reader cannot open, NOT a proxy problem",
        "the geoip database is on disk but could not be opened or read - a "
        "damaged file or a path the reader cannot open"),
    "ip_not_in_db": (
        "the egress IP is absent from the geoip database, which usually means the "
        "database is stale rather than that the IP is wrong",
        "the egress IP is absent from the geoip database, which usually means the "
        "database is stale rather than that the IP is wrong"),
    "no_timezone_for_ip": (
        "the geoip database knows the IP but carries no timezone for it",
        "the geoip database knows the IP but carries no timezone for it"),
    "no_coordinates_for_ip": (
        "the geoip database knows the IP but carries no coordinates",
        "the geoip database knows the IP but carries no coordinates"),
    "invalid_timezone": (
        "the geoip database returned a zone this system's tz database does not "
        "know - check tzdata",
        "the geoip database returned a zone this system's tz database does not "
        "know - check tzdata"),
    "unknown": (
        "unrecognised failure - the repr on the line above is all there is",
        "unrecognised failure - the repr on the line above is all there is"),
    "mixed": (
        "the endpoints failed for DIFFERENT reasons, listed below",
        "the endpoints failed for DIFFERENT reasons, listed below"),
}


def _remedy(kind: str, proxied: bool) -> str:
    """The advice for one class, for the path the request actually took.

    Falls back to the class name rather than inventing text: a class with no
    entry is a bug in the table, and saying its name is more honest than
    guessing what it means.
    """
    pair = _REMEDY.get(kind)
    if not pair:
        return kind
    text = pair[0] if proxied else pair[1]
    if "{install}" in text:
        from .installer import install
        from .pin import CORE_NAME, format_command
        text = text.replace(
            "{install}", format_command(install(CORE_NAME, "requests[socks]")))
    return text


# `Tunnel connection failed: 407 Proxy Authentication Required` and friends. A
# proxy's status code reaches us only as text inside a chained cause, so this is
# one of the three places a message is read rather than a type inspected; the
# other two are the DNS tokens and the SOCKS marker in `_classify`.
_TUNNEL_STATUS = re.compile(r"Tunnel connection failed:\s*(\d{3})")

# What PySocks makes of the reply of a SOCKS5 proxy that did not open the tunnel (`socks.py`, `SOCKS5_ERRORS`): the reply code and its
# text, which reach `str(exc)` through the chained cause (`0x02: Connection not allowed by ruleset`). Matched on the pair, so that the
# text of a refused connection to the PROXY itself (`Error connecting to SOCKS5 proxy ...: [Errno 111] Connection refused`) is not one.
_SOCKS5_REPLIES = {
    1: "General SOCKS server failure",
    2: "Connection not allowed by ruleset",
    3: "Network unreachable",
    4: "Host unreachable",
    5: "Connection refused",
    6: "TTL expired",
    7: "Command not supported, or protocol error",
    8: "Address type not supported",
}
_SOCKS5_REPLY = re.compile(r"0x0([1-8]): (%s)" % "|".join(re.escape(text) for text in _SOCKS5_REPLIES.values()))

# The tokens that mean "a name did not resolve". THREE spellings, because the
# HTTP and the SOCKS paths through urllib3 do not agree, measured 2026-09-02:
# an HTTP proxy with a bad hostname produces `NameResolutionError` in the text,
# while socks5h:// produces a `NewConnectionError` whose text says only
# `[Errno 11001] getaddrinfo failed`. Matching the first alone sent every SOCKS
# hostname typo to `connect_failed`, whose advice is to check the PORT.
# `gaierror` is the type name, which appears only when a bare `socket.gaierror`
# is classified directly rather than through requests.
_DNS_TOKENS = ("NameResolutionError", "getaddrinfo failed", "gaierror")

# The networks that mean "this request never left the local network".
#
# NOT `ipaddress.is_private`, and this is the trap to know about: Python counts
# the RFC 5737 DOCUMENTATION ranges (192.0.2/24, 198.51.100/24, 203.0.113/24) as
# private, so `is_private` would reject the very addresses this package's own
# tests use as stand-ins for a real egress - passing every test about private
# replies while refusing every legitimate one.
_NOT_ROUTABLE = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",   # RFC1918
    "127.0.0.0/8", "169.254.0.0/16", "0.0.0.0/8",      # loopback, link-local, this-host
    # RFC 6598 shared address space, handed out by a carrier-grade NAT. Never
    # globally routed and never present in a geoip database, and `is_private` is
    # False for it (measured), so the rejected shortcut would not have caught it
    # and neither did the first version of this list.
    "100.64.0.0/10",
    # The IPv6 counterpart of each row above that has one: loopback,
    # unique-local, link-local, the unspecified address, and the deprecated
    # site-local block, whose `is_private` is also False.
    "::1/128", "fc00::/7", "fe80::/10", "::/128", "fec0::/10",
))


# ⛔ THE ECHOES ARE MODULE CONSTANTS, and they are the injectable point of the measurement: a hermetic test, or a laboratory, sets
# them to a fake echo (a server on loopback, a documentation address) and the measurement asks that.
#
# BY NAME (``_NAME_ECHOES``): for a direct session the system resolves the name and the echoes are asked one after the other; behind a
# proxy each is a probe whose destination is a NAME (``socks5h``, ``CONNECT name:443``), so the proxy resolves it and nothing on this
# host does. The answer is the whole text, one address. No dual-stack echo is asked, on any road: `seen`, the address a site sees, is
# derived from the two families (`_seen_of`). `v4` is asked of echoes that have an A record and no AAAA, `v6` of echoes that have an AAAA
# record and no A, so the family of the answer is the question (verified 2026-12-10: api.ipify.org, ipv4.icanhazip.com and
# checkip.amazonaws.com have an A only; api6.ipify.org and ipv6.icanhazip.com an AAAA only).
_NAME_ECHOES: "Dict[str, Tuple[str, ...]]" = {
    "v4": ("https://api.ipify.org", "https://ipv4.icanhazip.com", "https://checkip.amazonaws.com"),
    "v6": ("https://api6.ipify.org", "https://ipv6.icanhazip.com"),
}
# BY ADDRESS (``_LITERAL_ECHOES``), behind a proxy only (an address in the URL, so no name is resolved by anything on the way, and the
# proxy is sent an address: ``CONNECT 1.1.1.1:443`` and ``CONNECT [2606:4700:4700::1111]:443`` for an HTTP or HTTPS proxy, a destination
# of type 1 or 4 for SOCKS): the answer is lines of ``key=value`` and the address is the ``ip=`` line, from an endpoint whose
# certificate is valid for the address. Three addresses of IPv4 and two of IPv6 (the third IPv4 one, 162.159.36.1, answers
# ``/cdn-cgi/trace`` with a certificate that covers the address: verified 2026-12-18).
_LITERAL_ECHOES: "Dict[str, Tuple[str, ...]]" = {
    "v4": ("https://1.1.1.1/cdn-cgi/trace", "https://1.0.0.1/cdn-cgi/trace", "https://162.159.36.1/cdn-cgi/trace"),
    "v6": ("https://[2606:4700:4700::1111]/cdn-cgi/trace", "https://[2606:4700:4700::1001]/cdn-cgi/trace"),
}

#: How long a question may take, whatever the budget of the step: the IPv6 echo is the one that can hang (a path that drops IPv6
#: instead of refusing it), and nothing else waits for it but the launch. The budget of the IPv6 probe of the code before this one.
_IPV6_PROBE_BUDGET = 6.0
_QUESTION_BUDGET = {"v6": _IPV6_PROBE_BUDGET}

#: The question each address family is asked as, and the family each question's answer must be of.
_FAMILY_QUESTION = {4: "v4", 6: "v6"}
_QUESTION_VERSION = {"v4": 4, "v6": 6}
#: The family of the socket a DIRECT request is made on: each question is bound to its own family. Behind a proxy the family is the
#: proxy's business and this is not read.
_SOCKET_FAMILY = {"v4": socket.AF_INET, "v6": socket.AF_INET6}


def _classify(exc: BaseException) -> "tuple[str, str]":
    """Name the failure class behind one failed attempt.

    A PURE function - no network, no clock, no state, and no notion of whether a
    proxy is in the path - which is what lets the whole classification be checked
    against known-bad inputs without a proxy. The class names the MECHANISM; the
    caller pairs it with the path to produce advice, because the caller is the
    only place that already knows the path.

    Classified on MEASURED evidence rather than on the exception type, because
    the type does not separate the cases. Measured 2026-09-02: a closed proxy
    port, a proxy hostname that does not resolve, a blackholed proxy address AND
    a 407 all arrive as `requests.exceptions.ProxyError`, while the same closed
    port behind socks5:// arrives as `ConnectTimeout` instead. What distinguishes
    them lives in the chained cause, which reaches `str(exc)`.

    ORDER IS LOAD-BEARING in five places, and each is marked below. The general
    rule: any branch testing a SUBCLASS must precede the branch testing its base,
    and `requests.exceptions` has two inheritance edges that are easy to miss -
    `SSLError` and `ProxyError` both subclass `ConnectionError`, and
    `InvalidSchema` subclasses both `RequestException` and `ValueError`.
    """
    text = f"{type(exc).__name__}: {exc}"

    status = _TUNNEL_STATUS.search(text)
    if status:
        code = status.group(1)
        if code == "407":
            return "proxy_auth", f"proxy answered {code} to CONNECT"
        return "proxy_rejected", f"proxy answered {code} to CONNECT"

    # ORDER 0: before the arm of the dead port (the `ConnectionError` arm below). The reply of a SOCKS5 proxy that refuses the tunnel
    # arrives as a `ConnectionError` like a closed port does, and only the text of its cause tells them apart: read as a dead port it
    # sent the reader to check the proxy host:port, which was answering.
    reply = _SOCKS5_REPLY.search(text)
    if reply and _SOCKS5_REPLIES[int(reply.group(1))] == reply.group(2):
        return "proxy_rejected", f"proxy answered reply {reply.group(1)} to CONNECT"

    # ORDER 1: before the bare-ValueError branch. `InvalidSchema` inherits from
    # BOTH RequestException and ValueError, so without this a missing PySocks
    # would be reported as a malformed reply. The `not isinstance(...)` guard on
    # that branch is a second, independent defence; both are tested.
    if isinstance(exc, requests.exceptions.InvalidSchema) and "SOCKS" in text:
        return "socks_missing", "PySocks is not installed"

    if isinstance(exc, requests.exceptions.HTTPError):
        code = getattr(getattr(exc, "response", None), "status_code", None)
        return "endpoint_http_error", f"endpoint answered HTTP {code}"

    if isinstance(exc, ValueError) and not isinstance(exc, requests.RequestException):
        # `ipaddress.ip_address` on a body that is not an address.
        return "endpoint_not_an_ip", f"reply was not an IP ({exc})"

    if any(token in text for token in _DNS_TOKENS):
        return "dns_failure", "a hostname did not resolve"

    # ORDER 2: before the ConnectionError arm, which SSLError subclasses. Without
    # this a certificate failure - the signature of the TLS-intercepting captive
    # portal this classification exists to separate - was reported as a dead TCP
    # port, sending the reader to check a host:port that was answering fine.
    if isinstance(exc, requests.exceptions.SSLError):
        return "tls_failed", f"TLS failed ({exc})"

    # ORDER 3: before the ConnectionError arm, which ProxyError also subclasses.
    # ReadTimeout is not a ConnectionError, but it is kept adjacent so the three
    # ordered branches read as one group.
    if isinstance(exc, requests.exceptions.ReadTimeout):
        return "read_timeout", "connected, then no reply before the deadline"

    # ORDER 4: before the arm of the connection that failed, which a ``ConnectTimeout`` falls in. A SOCKS proxy whose TCP connection OPENED and
    # whose negotiation was not answered before the deadline reaches here as a ``ConnectTimeout`` too (``urllib3`` makes it from the timeout of
    # the negotiation, ``_as_connection_error``), and "nothing accepted a connection" is false of it: the proxy accepted it. What tells them
    # apart is the ``socks.ProxyError`` of the chain: the one of the TCP connection is a ``ProxyConnectionError``, the one of the negotiation a
    # ``GeneralProxyError`` whose ``socket_err`` is the timeout.
    unanswered = _socks_error_of(exc)
    if isinstance(unanswered, socks.GeneralProxyError) and isinstance(unanswered.socket_err, socket.timeout):
        return "socks_unanswered", "connected, then no answer to the SOCKS negotiation before the deadline"

    if isinstance(exc, (requests.exceptions.ProxyError,
                        requests.exceptions.ConnectTimeout,
                        requests.exceptions.ConnectionError)):
        return "connect_failed", "could not open a connection"

    # ⛔ THE CAUSE WHOLE, in this branch and the two above: until 41.36.0 they
    # stopped at 70 and 110 characters, and a diagnosis exists to be read for
    # its cause, which an exception chain names at its end. No constraint asked
    # for the cut (D87: a cap only where one does). The proxy's credentials,
    # which a longer text could carry, are taken out by `_without_credentials`
    # where the attempt is recorded - a cut was never what kept them out.
    return "unknown", repr(exc)


def _without_credentials(text: str, proxy: Optional[Dict[str, str]]) -> str:
    """`text` with the proxy's password, and its `user:password@`, as `***`.

    The proxy URL handed to requests carries the credentials
    (`_proxies_for`), and an exception may quote that URL back. Both
    spellings are taken out, as typed and as the URL quotes them."""
    if not proxy:
        return text
    user = proxy.get("username") or ""
    pwd = proxy.get("password") or ""
    for u, w in ((user, pwd), (quote(user, safe=""), quote(pwd, safe=""))):
        if u or w:
            text = text.replace(f"{u}:{w}@", "***@")
        if w:
            text = text.replace(w, "***")
    return text


def _proxy_is_set(proxy: Optional[Dict[str, str]]) -> bool:
    if not proxy:
        return False
    server = (proxy.get("server") or "").strip()
    return bool(server) and server.lower() != "direct://"


#: The names the retail does not ask ``AI_ADDRCONFIG`` for (``nsprpub/pr/src/misc/prnetdb.c``, ``PR_GetAddrInfoByName``, compared exactly as ``strcmp`` does,
#: so ``LOCALHOST`` is not one of them): glibc and Windows apply
#: the flag to the loopback addresses too, so a host with no outgoing IPv6 interface would not be given ``::1`` for ``localhost``.
_NO_ADDRCONFIG_FOR = ("localhost", "localhost.localdomain", "localhost6", "localhost6.localdomain6")


def _lookup_as_the_retail_does(host: str, port: int) -> "List[Any]":
    """``getaddrinfo`` for the name of a proxy as the retail asks the system for a name: ``PR_GetAddrInfoByName(host, PR_AF_UNSPEC,
    PR_AI_ADDRCONFIG | PR_AI_NOCANONNAME)`` (``netwerk/dns/GetAddrInfo.cpp``, ``_GetAddrInfo_Portable``, on Linux and on Windows) is
    ``getaddrinfo`` with ``AI_ADDRCONFIG`` (none of the four names of :data:`_NO_ADDRCONFIG_FOR`), no canonical name, ``AF_UNSPEC`` and
    ``SOCK_STREAM``, and a system that answers ``EAI_BADFLAGS`` is asked again without the flag (``nsprpub/pr/src/misc/prnetdb.c``,
    ``PR_GetAddrInfoByName``)."""
    flags = getattr(socket, "AI_ADDRCONFIG", 0) if host not in _NO_ADDRCONFIG_FOR else 0
    try:
        return socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM, flags=flags)
    except socket.gaierror as exc:
        if not flags or exc.errno != getattr(socket, "EAI_BADFLAGS", None):
            raise
    return socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM, flags=0)


def _proxy_addresses(endpoint: ProxyEndpoint) -> "Sequence[str]":
    """The addresses of the host name of the proxy, looked up ONCE (the caller is :func:`_measure_exit`, once per measurement, for a proxy of
    every road, and nothing is kept): ``getaddrinfo`` for the port of the proxy, each address once, in the order the system gives, asked
    as the retail asks (:func:`_lookup_as_the_retail_does`). An IP literal is its own only address, with no lookup. A lookup that fails gives :class:`invisible_core._udp_exit.LookupFailed`, which keeps
    the error of the resolver: every connection of the measure that would have asked for the name raises that error instead
    (:func:`invisible_core._udp_exit.connect_in_turn`), so the resolver is not asked again and the libraries are told what they were told
    before."""
    try:
        ipaddress.ip_address(endpoint.host)
    except ValueError:
        pass
    else:
        return (endpoint.host,)
    try:
        found = _lookup_as_the_retail_does(endpoint.host, int(endpoint.port))
    except (OSError, UnicodeError) as exc:    # a ``gaierror`` is an ``OSError``; a name no resolver accepts raises the other
        return _udp_exit.LookupFailed(endpoint.host, exc.with_traceback(None))
    return tuple(dict.fromkeys(str(entry[4][0]) for entry in found)) or _udp_exit.LookupFailed(
        endpoint.host, OSError("getaddrinfo returns an empty list"))


def _socks_error_of(exc: BaseException) -> "Optional[socks.ProxyError]":
    """The ``socks.ProxyError`` in the chain of ``exc`` (``__cause__``, ``__context__``, the ``reason`` of a ``MaxRetryError`` and the
    exceptions in ``args``), or ``None``: the exception PySocks raised, whose class and whose ``socket_err`` ``requests`` and ``urllib3`` hide.
    The chain holds at most one that matters (the first found): see :func:`_tcp_to_proxy_failed`."""
    pending, seen = [exc], set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, socks.ProxyError):
            return current
        pending.extend(link for link in (current.__cause__, current.__context__, getattr(current, "reason", None),
                                         *current.args) if isinstance(link, BaseException))
    return None


def _tcp_to_proxy_failed(exc: BaseException) -> bool:
    """Whether ``exc``, raised by one request through a SOCKS proxy, says that the TCP connection to the proxy itself did not open: the one
    failure after which the next address of the proxy is tried (:func:`_try_each_address`). Read from the exception chain, because
    ``requests`` and ``urllib3`` hide the class PySocks raised. Where each is born (installed versions: PySocks 1.7.1, urllib3 2.8.0,
    requests 2.34.2):

    * ``socks.py:787-800``: ``super().connect(proxy_addr)`` raises ``socket.error`` (a refusal, an unreachable network, and a connect
      TIMEOUT too, ``socket.timeout`` being an ``OSError``) and becomes ``ProxyConnectionError(msg, error)``. This is the only place
      that class is raised, and :func:`_open_through_socks` raises it in the same place: the TCP connection to the proxy, and nothing else.
    * ``socks.py:806-820``: once connected, an ``OSError`` of the negotiation (a read timeout among them, and a ``ProxyError`` of the
      negotiation, which is one) becomes ``GeneralProxyError("Socket error", error)`` (:808-814); :func:`_open_through_socks` raises it in the
      same way. None of them is a ``ProxyConnectionError``.
    * ``urllib3/contrib/socks.py:128-147`` (``_new_conn``) turns every ``socks.ProxyError`` into a urllib3 error and drops its class: a
      ``socket_err`` that is a timeout gives ``ConnectTimeoutError ... from e`` (:134-137), another ``socket_err`` gives
      ``NewConnectionError`` (:141-143), none gives ``NewConnectionError ... from e`` (:145-147); :func:`_as_connection_error` makes the same
      three errors, from the same cases, for the connection of the core (:class:`_SocksBackup`), always ``from`` the ``ProxyError``.
      ``urllib3/util/retry.py:555`` raises ``MaxRetryError(...) from reason`` and ``requests/adapters.py:713-729`` raises its own error inside
      that handler (``__context__`` again).

    So the chain holds exactly one ``socks.ProxyError``, and its class is the answer. A failure with none in its chain (a failure after the
    tunnel is open: TLS to the echo, the read of the answer) is not a failed connection to the proxy."""
    return isinstance(_socks_error_of(exc), socks.ProxyConnectionError)


def _try_each_address(call: Any, ways: Any) -> Any:
    """``call(way)`` for one request through a SOCKS proxy, where ``ways`` is the list of the ``requests`` proxies mappings of the proxy, one
    per address of its name (:func:`_proxy_addresses`; the mapping of :func:`_proxies_for` with that address as its host). A mapping that
    is not a list (a direct session, a proxy spoken to by name) is called once.

    THE RULE, ours (the one ``urllib3/util/connection.py:60-85`` and ``socket.create_connection`` already apply to
    an HTTP or an HTTPS proxy and to a connection of the UDP exchange): the next address is tried ONLY when the TCP connection to the
    previous one failed (:func:`_tcp_to_proxy_failed`). Once the connection to an address is open the negotiation runs on it, whatever
    comes after: a timeout or an error there ends the request, and the last address ends it with its own error. The negotiation is made
    on that connection and, when it is slow, on the backup connection to the SAME address that Firefox opens (:class:`_SocksBackup`); it is
    never made on another address. PySocks (``socks.py:180-209``, ``create_connection``) repeats the whole negotiation on every address of a
    NAME, each with the whole timeout, which is why the proxy is handed to it as one literal at a time (the connection of the core opens the
    addresses of the name it is given by the TCP connection alone, :func:`_open_through_socks`). No wait is added: each address has the
    connect timeout of the request."""
    if not isinstance(ways, list):
        return call(ways)
    for way in ways[:-1]:
        try:
            return call(way)
        except Exception as exc:  # noqa: BLE001 - one failed request: the next address, or the error of this one
            if not _tcp_to_proxy_failed(exc):
                raise
    return call(ways[-1])


def _proxies_for(endpoint: ProxyEndpoint, road: Road, by_name: bool = False, address: Optional[str] = None) -> Dict[str, str]:
    """The ``requests`` proxies mapping for ``endpoint``, with the scheme its road names (:data:`invisible_core._proxy.ROADS`):
    ``Road.scheme`` for a probe whose destination is an address, ``Road.name_scheme`` for one whose destination is a name (``by_name``).
    ``address`` is the host of the URL in place of ``endpoint.host`` (an IPv6 one between brackets); ``None``: the name.

    The scheme is the one that sends the proxy what the BROWSER sends for that destination: the plain SOCKS spellings hand it the
    address of the destination, the spelling that resolves at the proxy hands it the name, and an HTTP or HTTPS proxy is
    given a URL whose host is an address or a name, so ``requests`` writes ``CONNECT <host>:443``. The endpoint is what
    :func:`invisible_core._proxy.parse_proxy` read, the one reader of what the caller wrote, so the measurement and the browser cannot
    disagree on the host, the port or the credentials. Credentials are URL-encoded. The userinfo is there whenever the endpoint has credentials
    (``ProxyEndpoint.has_credentials``: a username or a password). On a SOCKS road the greeting is Firefox's (:class:`_FirefoxSocks`):
    a username asks for authentication, a password with no username does not."""
    scheme = road.name_scheme if by_name else road.scheme
    assert scheme is not None, "this road has no probe of that form"
    named = endpoint.host if address is None else address
    host = f"[{named}]" if ":" in named else named
    auth = f"{quote(endpoint.username, safe='')}:{quote(endpoint.password, safe='')}@" if endpoint.has_credentials else ""
    url = f"{scheme}://{auth}{host}:{endpoint.port}"
    return {"http": url, "https": url}


# ⛔ ``Proxy-Authorization`` IS BUILT IN ONE PLACE, :func:`_proxy_authorization`, for EVERY probe behind an HTTP or HTTPS proxy (the tunnel to
# port 443, through :meth:`_BoundAdapter.proxy_headers`, and the one to port 80, :func:`_connect_to_port_80`). The bytes are those of Firefox
# retail: ``Basic`` and the base64 of the UTF-8 bytes of ``user:pass`` (``netwerk/protocol/http/nsHttpBasicAuth.cpp``, lines 79-86 of
# ``FIREFOX_159_0_RELEASE``), the same as the browser of the session sends (``juggler/SessionRoute.js``, ``TextEncoder``). ``requests`` would
# write latin-1 (``requests.auth._basic_auth_str``) and raise above U+00FF: a proxy with a password outside ASCII answers 407 to such a probe
# and not to the browser. The credentials are present when there is a username OR a password, as the browser counts them (``juggler/SessionRoute.js``,
# ``proxyAuthorizationHeaderFor``) and as :attr:`invisible_core._proxy.ProxyEndpoint.has_credentials` does: a password alone is sent too.
def _proxy_authorization(username: str, password: str) -> Dict[str, str]:
    """The headers of ``Proxy-Authorization`` for the credentials of a proxy: none when there are no credentials (neither a username nor a
    password: the rule of the browser, ``juggler/SessionRoute.js`` ``proxyAuthorizationHeaderFor``, and of ``ProxyEndpoint.has_credentials``),
    otherwise ``Basic`` and the base64 of the UTF-8 bytes of ``username:password``."""
    if not username and not password:
        return {}
    return {"Proxy-Authorization": "Basic " + base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")}


# ⛔ THE ``CONNECT`` OF A PROBE IS BUILT IN ONE PLACE, for the tunnel to port 443 (:class:`_TimedTunnel`) and to port 80
# (:func:`_connect_to_port_80`), and it is the one the browser of the session sends: ``nsHttpConnection::MakeConnectString``
# (``netwerk/protocol/http/nsHttpConnection.cpp``), HTTP/1.1 with these headers in this order. ``http.client`` writes another one (no
# ``User-Agent``, no ``Proxy-Connection``, and before Python 3.12 ``HTTP/1.0`` with no ``Host``), which a proxy may refuse to the probe
# and not to the browser.
def _connect_head(host: str, port: int, authorization: Optional[str]) -> bytes:
    """The bytes of the ``CONNECT`` to ``host`` (an IPv6 literal without its brackets) and ``port``; ``authorization`` is the value of
    ``Proxy-Authorization`` (:func:`_proxy_authorization`), ``None`` when the proxy has no credentials."""
    authority = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    lines = [f"CONNECT {authority} HTTP/1.1",
             f"User-Agent: {USER_AGENT}",
             "Proxy-Connection: keep-alive",
             "Connection: keep-alive",
             f"Host: {authority}"]
    if authorization is not None:
        lines.append(f"Proxy-Authorization: {authorization}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")


# ⛔ THE ADDRESS FAMILY OF AN ECHO IS FORCED ON THE REQUEST'S OWN SOCKET, never on
# the process. Until this change a direct echo swapped urllib3's GLOBAL
# `allowed_gai_family` for its whole duration under one process-wide lock, so N
# launches in one process made N TLS requests in series (measured on GitHub
# runners, four browsers launched together: 0.24 / 0.48 / 0.83 / 1.1 s). Now the
# session that makes the request binds its sockets to a wildcard address of one
# family: an IPv4 socket (bound to ``0.0.0.0``) can only reach IPv4 addresses, an
# IPv6 one (``::``) only IPv6 ones, and every other connection of the process,
# and every other thread, is untouched.
_V4_SOURCE = ("0.0.0.0", 0)
_V6_SOURCE = ("::", 0)


# ⛔ THE FILE OF CERTIFICATE AUTHORITIES A MEASURE TRUSTS IS READ ONCE PER MEASURE, BEFORE THE CLOCK OF ANY PROBE STARTS, and every probe of the
# measure verifies against that one context (:class:`_SharedTrust`). ``urllib3`` makes a TLS context and reads the whole bundle into it (the
# ``certifi`` file, about 140 authorities) for EVERY connection: a measure makes about ten TLS connections to the echoes at once, so the
# first measure of a process (the first use of TLS in it: nothing is warm) had every probe wait for ten reads of the file taking turns under
# the GIL (measured: 10 contexts at once 0.53 s, each one held up to 0.53 s, on a PC; a runner with two processors goes past the 1.5 s that
# is half of the slice of a probe, and a probe that waited that long is ``unmeasured``). The context is the one ``urllib3`` makes for
# ``verify=<bundle>``, with the arguments it gives (``create_urllib3_context`` of the default protocol and a required certificate) and the
# bundle ``requests`` itself picks for the pool (``cert_verify``): the same options, ciphers, versions and protocols, so the ClientHello that
# reaches the proxy and the echo is the one it was (a retail Firefox does not read a file for each connection either).
class _SharedTrust:
    """One TLS context that trusts the bundle ``requests`` hands every pool of a measure (``REQUESTS_CA_BUNDLE``, ``CURL_CA_BUNDLE`` or its own
    file), made once by :meth:`of_requests`. :meth:`apply` hands it to the pool of a request (the TLS to the destination) and
    :attr:`context` to the proxy manager of an HTTPS proxy (the TLS to the proxy): the pool then reads no file."""

    def __init__(self, bundle: str, context: "ssl.SSLContext") -> None:
        self.bundle = bundle
        self.context = context

    @classmethod
    def of_requests(cls) -> "Optional[_SharedTrust]":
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


class _BoundAdapter(requests.adapters.HTTPAdapter):
    """An adapter whose pool opens every socket bound to ``source_address`` (when given), and whose tunnels through an HTTP or HTTPS proxy
    wait for the reply to the ``CONNECT`` under the time left of the question (``until``, see :class:`_Bounds`).

    ``source_address`` reaches ``create_connection`` for plain and for TLS
    connections alike: urllib3 hands the pool's connection keywords to both. The ``Proxy-Authorization`` of its tunnels is the one of
    :func:`_proxy_authorization` (:meth:`proxy_headers`), never the latin-1 one of ``requests``. The TCP connection to the proxy is opened at
    ``addresses``, those of its name that the measure looked up once (:class:`_OpensAtTheAddresses`); ``None``: at the name."""

    def __init__(self, source_address: "Optional[tuple[str, int]]" = None, until: Optional[float] = None,
                 addresses: "Optional[Sequence[str]]" = None, trust: "Optional[_SharedTrust]" = None, **kwargs: Any) -> None:
        # Before the base class: its __init__ builds the pool manager, which
        # asks for this.
        self._source_address = source_address
        self._until = until
        self._addresses = addresses
        self._trust = trust
        super().__init__(**kwargs)

    def cert_verify(self, conn, url, verify, cert):
        super().cert_verify(conn, url, verify, cert)
        if self._trust is not None:
            self._trust.apply(conn)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        if self._source_address is not None:
            pool_kwargs["source_address"] = self._source_address
        super().init_poolmanager(connections, maxsize, block, **pool_kwargs)

    def proxy_headers(self, proxy):
        """The headers sent to the proxy with every ``CONNECT`` (the documented point of extension of ``requests``). ``proxy`` is the URL
        of :func:`_proxies_for`, whose userinfo is percent-encoded in UTF-8 (``quote``), which ``get_auth_from_url`` decodes exactly."""
        return _proxy_authorization(*requests.utils.get_auth_from_url(proxy))

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        if self._trust is not None:
            # urllib3 reads ``proxy_ssl_context`` only to open TLS to the proxy itself (urllib3/connection.py:834-836, 875-876 and 943-955, 2.8.0): for an
            # HTTP proxy the context is kept and never used, so the proxy is not told apart by its scheme here, and the TLS to an HTTPS proxy reads no file either
            proxy_kwargs.setdefault("proxy_ssl_context", self._trust.context)
        manager = super().proxy_manager_for(proxy, **proxy_kwargs)
        if self._until is not None:   # the adapter is made only for a road spoken to by HTTP CONNECT (``Road.http_connect``), whose proxy this is
            manager.pool_classes_by_scheme = {"http": functools.partial(_TimedHTTPPool, until=self._until, addresses=self._addresses),
                                              "https": functools.partial(_TimedHTTPSPool, until=self._until, addresses=self._addresses)}
        return manager


# ⛔ THE WAIT FOR THE REPLY TO A ``CONNECT`` IS BOUND BY THE TIME LEFT OF THE QUESTION, in ONE place (:func:`_wait_for_the_connect_reply`), read
# by the requests that send a ``CONNECT`` to an HTTP or HTTPS proxy (the tunnel to port 443, :class:`_TimedTunnel`, through
# :class:`_BoundAdapter`, and the tunnel to port 80, :func:`_connect_to_port_80`) and by the ones that negotiate with a SOCKS proxy (the probes
# on 443 and the twin on port 80, :func:`_open_through_socks`, through :class:`_SocksAdapter`). The TCP connect to the proxy keeps the connect
# half of the slice, which is what tells a proxy that is not there; but a proxy that is there may take longer than that half to open the
# tunnel (a real one answered after about 5.25 s, with half of 10 s at 5), and the retail Firefox waits for it. Nothing here adds a
# deadline: the budget of the question is still the only one. What a SOCKS connection adds is the backup connection of Firefox
# (:data:`_SOCKS_BACKUP_AFTER`), made inside that same budget.
class _Bounds(tuple):
    """The ``(connect, read)`` pair of the ``timeout`` of ``requests``, and with it ``until``: the instant (``time.monotonic``) at which the
    budget of the question ends, and ``connect_by_http``: whether the road of the request is spoken to by HTTP ``CONNECT``, the column
    ``http_connect`` of its row of :data:`invisible_core._proxy.ROADS`, given by whoever builds the probe and knows the road; and
    ``addresses``, those of the name of the proxy that the measure looked up once (:func:`_proxy_addresses`; ``None``: the name is the
    connection's to look up), and ``trust``, the context that the measure made once for the bundle it trusts (:class:`_SharedTrust`; ``None``:
    every connection reads the bundle itself). A pair like any other for ``requests``; the code that waits for the reply to a ``CONNECT`` reads
    ``until``, the code that opens the TCP connection to the proxy reads ``addresses``, the adapters read ``trust``."""

    until: float
    connect_by_http: bool
    addresses: "Optional[Sequence[str]]"
    trust: "Optional[_SharedTrust]"

    def __new__(cls, connect: float, read: float, until: float, connect_by_http: bool = False,
                addresses: "Optional[Sequence[str]]" = None, trust: "Optional[_SharedTrust]" = None) -> "_Bounds":
        pair = super().__new__(cls, (connect, read))
        pair.until = until
        pair.connect_by_http = connect_by_http
        pair.addresses = addresses
        pair.trust = trust
        return pair


def _wait_for_the_connect_reply(until: Optional[float]) -> Optional[float]:
    """THE RULE: the time the socket of a proxy waits for the reply to a ``CONNECT`` is what is left of the budget of the question, which is
    ``until - now`` (``None``: no budget is known, and the socket keeps the bound it has). Raises ``socket.timeout`` when nothing is left,
    as the socket would after waiting."""
    if until is None:
        return None
    left = until - time.monotonic()
    if left <= 0:
        raise socket.timeout("the budget of the question ran out before the proxy answered the CONNECT")
    return left


# ⛔ AND ITS ANSWER IS READ IN ONE PLACE, for both ports, by the rule of the browser: the tunnel is open on status 200 and on no other,
# whatever the HTTP version of the status line (``nsHttpConnection.cpp``, ``responseHead.Status() == 200``); an interim ``1xx`` answer other
# than 101 is skipped (``nsHttpTransaction.cpp``, ``ParseHead``'s caller). ``http.client`` refuses ``HTTP/2.0 200``, which the browser takes.
def _open_tunnel(sock: Any, head: bytes) -> None:
    """Send the ``CONNECT`` ``head`` on ``sock`` and read the answer; ``OSError`` naming the status when it opens no tunnel."""
    sock.sendall(head)
    data = b""
    try:
        while True:
            while b"\r\n\r\n" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                if len(data) > 65536:
                    raise ValueError("the head of the answer is too long")
            status = _status_of(data)
            if status // 100 != 1 or status == 101 or b"\r\n\r\n" not in data:
                break
            data = data.split(b"\r\n\r\n", 1)[1]
    except ValueError as exc:
        raise OSError(f"Tunnel connection failed: {exc}") from exc
    if status != 200:
        reason = data.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)[2:]
        raise OSError(" ".join([f"Tunnel connection failed: {status}", *reason]))


class _TimedTunnel:
    """The mixin of a connection of urllib3: its ``_tunnel`` (which urllib3 calls once the TCP connection to the proxy, and the TLS one of
    an HTTPS proxy, are open) writes the ``CONNECT`` of the browser (:func:`_connect_head`) and waits for the reply for the time left of
    the question; the socket has the bound it had before once the tunnel is open. ``_tunnel`` is an internal method of ``http.client`` and
    urllib3, accepted because no public point sits between the open TCP connection and the ``CONNECT``; the tests of the late CONNECT and
    of the bytes of the CONNECT are the guard (a version of the library that no longer calls ``_tunnel`` turns them red)."""

    until: Optional[float] = None

    def _tunnel(self) -> None:
        left = _wait_for_the_connect_reply(self.until)
        bound = self.sock.gettimeout()  # type: ignore[attr-defined]
        if left is not None:
            self.sock.settimeout(left)  # type: ignore[attr-defined]
        headers = self._tunnel_headers  # type: ignore[attr-defined]
        try:
            _open_tunnel(self.sock, _connect_head(self._tunnel_host.strip("[]"), self._tunnel_port,  # type: ignore[attr-defined]
                                                  headers.get("Proxy-Authorization")))
        except OSError:
            self.close()  # type: ignore[attr-defined]
            raise
        self.sock.settimeout(bound)  # type: ignore[attr-defined]


# ⛔ THE TCP CONNECTION TO AN HTTP OR HTTPS PROXY IS OPENED AT THE ADDRESSES THE MEASURE LOOKED UP, never at the name: the name is asked of the
# resolver once per measure (:func:`_proxy_addresses`), as the retail's DNS cache serves the connections that follow one lookup. ``urllib3``
# asks for it at every connection (``util/connection.py``, ``getaddrinfo`` on ``_dns_host``), so this connection takes the addresses and opens
# the first that opens, in the order of the system, the next one only when the TCP connection to the previous one failed (the rule of
# ``urllib3`` itself). WHAT STAYS THE NAME: ``self.host`` and ``_dns_host`` are not touched, so the URL of the proxy that ``requests`` writes
# the ``CONNECT`` and the ``Proxy-Authorization`` for, the SNI and the certificate check of an HTTPS proxy (``self.host``) and the texts of the
# errors are the ones they were; only the address of the TCP connection changes. ``_new_conn`` is the one place ``urllib3`` opens the socket
# (1.26 and 2.x alike); the errors are made as ``urllib3`` makes them there: a failed lookup (the ``gaierror`` the measure kept) is a
# ``NameResolutionError`` (2.x; 1.26 has no such class and makes a ``NewConnectionError``), a timeout a ``ConnectTimeoutError``, any other
# ``OSError`` a ``NewConnectionError``.
_NAME_RESOLUTION_ERROR = getattr(urllib3.exceptions, "NameResolutionError", None)


class _OpensAtTheAddresses:
    """The mixin of a connection of urllib3 to an HTTP or HTTPS proxy: its TCP connection is opened at ``addresses`` (set by the pool,
    :class:`_TimedPool`), and at the name when there are none."""

    addresses: "Optional[Sequence[str]]" = None

    def _new_conn(self) -> Any:
        if self.addresses is None or (isinstance(self.addresses, _udp_exit.LookupFailed) and not isinstance(self.addresses.error, OSError)):
            # No addresses, or a name that the encoding refused before the resolver was asked (a ``UnicodeError``: a label of more than 63
            # characters): ``urllib3`` raises what it always raised for it (``util/connection.py``, ``host.encode("idna")`` before ``getaddrinfo``).
            return super()._new_conn()  # type: ignore[misc]
        try:
            sock = _udp_exit.connect_in_turn(
                self.addresses,
                lambda address: urllib3.util.connection.create_connection(
                    (address, self.port), self.timeout, source_address=self.source_address,  # type: ignore[attr-defined]
                    socket_options=self.socket_options),  # type: ignore[attr-defined]
                urllib3.util.connection.allowed_gai_family())
        except socket.gaierror as exc:
            if _NAME_RESOLUTION_ERROR is not None:
                raise _NAME_RESOLUTION_ERROR(self.host, self, exc) from exc  # type: ignore[attr-defined]
            raise urllib3.exceptions.NewConnectionError(self, f"Failed to establish a new connection: {exc}") from exc  # type: ignore[arg-type]
        except socket.timeout as exc:
            raise urllib3.exceptions.ConnectTimeoutError(
                self, f"Connection to {self.host} timed out. (connect timeout={self.timeout})") from exc  # type: ignore[attr-defined]
        except OSError as exc:
            raise urllib3.exceptions.NewConnectionError(self, f"Failed to establish a new connection: {exc}") from exc  # type: ignore[arg-type]
        if _NAME_RESOLUTION_ERROR is not None:    # 2.x makes this audit event where it opens the socket; 1.26 does not
            sys.audit("http.client.connect", self, self.host, self.port)  # type: ignore[attr-defined]
        return sock


class _TimedHTTPConnection(_OpensAtTheAddresses, _TimedTunnel, urllib3.connection.HTTPConnection):
    pass


class _TimedHTTPSConnection(_OpensAtTheAddresses, _TimedTunnel, urllib3.connection.HTTPSConnection):
    pass


class _TimedPool:
    """The mixin of a pool of urllib3: every connection it makes knows the ``until`` of the request and the ``addresses`` of the proxy."""

    def __init__(self, *args: Any, until: Optional[float] = None, addresses: "Optional[Sequence[str]]" = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[call-arg]
        self._until = until
        self._addresses = addresses

    def _new_conn(self) -> Any:
        conn = super()._new_conn()  # type: ignore[misc]
        conn.until = self._until
        conn.addresses = self._addresses
        return conn


class _TimedHTTPPool(_TimedPool, urllib3.connectionpool.HTTPConnectionPool):
    ConnectionCls = _TimedHTTPConnection


class _TimedHTTPSPool(_TimedPool, urllib3.connectionpool.HTTPSConnectionPool):
    ConnectionCls = _TimedHTTPSConnection


# ⛔ A CONNECTION TO A SOCKS PROXY IS MADE AS FIREFOX MAKES IT. The socket of a SOCKS proxy is "connected" only when the negotiation is
# over (``netwerk/socket/nsSOCKSIOLayer.cpp:1288-1307``, of Firefox 159 as the engine carries it), so what the browser starts with a timer is
# the whole of it: a transport that has not connected after ``network.http.connection-retry-timeout`` (250 ms,
# ``modules/libpref/init/all.js:1197``, read into ``mIdleSynTimeout`` at ``netwerk/protocol/http/nsHttpHandler.cpp:1490-1492``) gets a
# backup transport beside it (``SetupBackupTimer``, ``netwerk/protocol/http/DnsAndConnectSocket.cpp:313-327``), and the rules of the two are
# those of ``DnsAndConnectSocket.cpp:272-291``: the first connection to SUCCEED is the one used; when one of them fails the other is
# waited for; a connection that fails before the timer fires opens no backup; and no third is ever made.
#: The time after which a SOCKS connection (the TCP connection and the negotiation) that has not finished gets a second one to the same
#: address of the proxy, in seconds. The preference ``network.http.connection-retry-timeout``, 250 ms in Firefox.
_SOCKS_BACKUP_AFTER = 0.250


def _drop(sock: Any) -> None:
    """Close a socket nobody will use. ``shutdown`` first: on Linux ``close`` alone leaves a thread that is blocked reading the socket blocked."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()


def _set_timeout(sock: Any, value: Optional[float]) -> None:
    """The timeout of ``sock``, a ``socks.socksocket``, on the REAL socket and on the one PySocks keeps for itself. ``socksocket.settimeout``
    (``socks.py:281-288``) only keeps the value for ``connect`` (``socks.py:774``), which applies it; the TCP connection of
    :func:`_open_through_socks` does not call ``connect``, so the value is put on the socket here."""
    sock.settimeout(value)
    super(socks.socksocket, sock).settimeout(value)


class _FirefoxSocks(socks.socksocket):
    """A ``socks.socksocket`` whose SOCKS5 greeting is the one of Firefox (``netwerk/socket/nsSOCKSIOLayer.cpp``,
    ``WriteV5AuthRequest`` and ``ReadV5AuthResponse``): ONE method, ``0x02`` with a username (an empty password included) and ``0x00``
    without one, and the proxy must choose that one. PySocks offers ``00 02`` when it has a username and a password, and only ``00`` for a
    username with an empty password, which a proxy that asks for credentials refuses to the probe and not to the browser. The rest of the
    request, and the errors, are the ones of PySocks (``socksocket._SOCKS5_request``)."""

    def _SOCKS5_request(self, conn: Any, cmd: bytes, dst: Any) -> Any:
        _type, _addr, _port, _rdns, username, password = self.proxy
        username, password = username or b"", password or b""
        method = b"\x02" if username else b"\x00"
        writer = conn.makefile("wb")
        reader = conn.makefile("rb", 0)
        try:
            writer.write(b"\x05\x01" + method)
            writer.flush()
            chosen = self._readall(reader, 2)
            if chosen[0:1] != b"\x05":
                raise socks.GeneralProxyError("SOCKS5 proxy server sent invalid data")
            if chosen[1:2] != method:
                raise socks.SOCKS5AuthError("All offered SOCKS5 authentication methods were rejected")
            if username:
                if len(username) > 255 or len(password) > 255:
                    raise socks.SOCKS5AuthError("SOCKS5 authentication failed")
                writer.write(b"\x01" + bytes([len(username)]) + username + bytes([len(password)]) + password)
                writer.flush()
                status = self._readall(reader, 2)
                if status[0:1] != b"\x01":
                    raise socks.GeneralProxyError("SOCKS5 proxy server sent invalid data")
                if status[1:2] != b"\x00":
                    raise socks.SOCKS5AuthError("SOCKS5 authentication failed")
            writer.write(b"\x05" + cmd + b"\x00")
            resolved = self._write_SOCKS5_address(dst, writer)
            writer.flush()
            reply = self._readall(reader, 3)
            if reply[0:1] != b"\x05":
                raise socks.GeneralProxyError("SOCKS5 proxy server sent invalid data")
            if reply[1] != 0x00:
                raise socks.SOCKS5Error("{:#04x}: {}".format(reply[1], socks.SOCKS5_ERRORS.get(reply[1], "Unknown error")))
            bound = self._read_SOCKS5_address(reader)
            super(socks.socksocket, self).settimeout(self._timeout)
            return resolved, bound
        finally:
            reader.close()
            writer.close()


def _open_through_socks(options: "Dict[str, Any]", destination: "Tuple[str, int]", connect_timeout: Optional[float], until: Optional[float],
                        source_address: "Optional[Tuple[str, int]]", socket_options: Any, register: Any) -> Any:
    """ONE connection through a SOCKS proxy: the TCP connection to the proxy (under ``connect_timeout``, and one address of the name of
    the proxy after the other, when it has several, only after a TCP connection that failed), then the negotiation of ``destination`` on it,
    which waits for the time left of the question (:func:`_wait_for_the_connect_reply`) and is never repeated on another address. The
    socket is a ``socks.socksocket`` and the negotiation is its own (``_proxy_negotiators``, ``socks.py:723-728``; what ``connect`` does at
    ``socks.py:787`` and ``:808-809``, with the two timeouts told apart, which ``connect`` cannot do under the one timeout of its socket).
    ``register(sock)`` hands every socket to whoever may have to close it. Raises what PySocks raises: ``ProxyConnectionError`` for the
    TCP connection, ``GeneralProxyError("Socket error", error)`` for the negotiation."""
    proxy_host, proxy_port, proxy_type = options["proxy_host"], options["proxy_port"], options["socks_version"]
    if proxy_host.startswith("["):    # an IPv6 literal between brackets, as PySocks takes it (``socks.py:170-175``)
        proxy_host = proxy_host.strip("[]")
    failure: "Optional[BaseException]" = None
    for family, kind, proto, _canonical, address in socket.getaddrinfo(proxy_host, proxy_port, 0, socket.SOCK_STREAM):
        sock = _FirefoxSocks(family, kind, proto)
        try:
            register(sock)
            for option in socket_options or ():
                sock.setsockopt(*option)
            if connect_timeout is not None:
                _set_timeout(sock, connect_timeout)
            sock.set_proxy(proxy_type, proxy_host, proxy_port, options["rdns"], options["username"], options["password"])
            if source_address:
                sock.bind(source_address)
            try:
                super(socks.socksocket, sock).connect(address)
            except OSError as error:
                sock.close()
                failure = socks.ProxyConnectionError(
                    f"Error connecting to {socks.PRINTABLE_PROXY_TYPES[proxy_type]} proxy {proxy_host}:{proxy_port}", error)
                continue
            try:
                left = _wait_for_the_connect_reply(until)
                if left is not None:
                    _set_timeout(sock, left)
                sock._proxy_negotiators[proxy_type](sock, *destination)
            except OSError as error:    # a ``socks.ProxyError`` is one: PySocks wraps it the same way (``socks.py:808-814``)
                raise socks.GeneralProxyError("Socket error", error)
            _set_timeout(sock, connect_timeout)
            return sock
        except BaseException:
            sock.close()
            raise
    if failure is not None:
        raise failure
    raise OSError("the lookup of the proxy gave no address")


def _connect_with_backup(open_one: Any, until: Optional[float], after: Optional[float] = None) -> Any:
    """The first connection to succeed of at most two made by ``open_one(register)`` (one of :func:`_open_through_socks`): the primary at once, and
    a backup, beside it, when the primary has not finished ``after`` seconds later (``None``: :data:`_SOCKS_BACKUP_AFTER`, read at the call) and there is more time than that left before ``until``
    (the instant, ``time.monotonic``, at which the budget of the question ends; ``None``: unknown). The rules are those of
    ``DnsAndConnectSocket.cpp:272-291``: the first success wins and the other is closed; when one fails the other is waited for; both
    failed, the error is the primary's; a primary that fails before ``after`` opens no backup, and nothing is opened after a refusal; never
    a third. Every socket that is not the winner is closed (``shutdown``, so that a negotiation that is blocked on it ends)."""
    if after is None:
        after = _SOCKS_BACKUP_AFTER
    answers: "queue.Queue" = queue.Queue()
    lock = threading.Lock()
    made: "List[Any]" = []
    decided = threading.Event()

    def register(sock: Any) -> None:
        with lock:
            if decided.is_set():
                raise OSError("this connection was no longer needed")
            made.append(sock)

    def leg(number: int) -> None:
        try:
            answers.put((number, open_one(register), None))
        except BaseException as exc:  # noqa: BLE001 - the error is handed to the caller, which decides
            answers.put((number, None, exc))

    threads: "Dict[int, threading.Thread]" = {}

    def start(number: int) -> None:
        threads[number] = threading.Thread(target=leg, args=(number,), name=f"invisible-exit-socks-{number}", daemon=True)
        threads[number].start()

    start(0)
    legs = 1
    room = None if until is None else until - time.monotonic()
    try:
        item: "Optional[Tuple[int, Any, Optional[BaseException]]]" = answers.get(timeout=after if room is None or room > after else None)
    except queue.Empty:
        item = None
        start(1)
        legs = 2
    winner, errors = None, {}
    while winner is None and legs:
        number, sock, exc = item if item is not None else answers.get()
        item = None
        legs -= 1
        if exc is None:
            winner = sock
            threads[number].join()      # it has handed its answer over and ends: nothing of the winner outlives the connection
        else:
            errors[number] = exc
    with lock:
        decided.set()
        losers = [sock for sock in made if sock is not winner]
    for sock in losers:
        _drop(sock)
    if winner is None:
        raise errors[0] if 0 in errors else errors[1]
    return winner


def _as_connection_error(conn: Any, exc: OSError) -> BaseException:
    """What ``urllib3/contrib/socks.py:128-147`` (``_new_conn``) makes of the error of a connection through a SOCKS proxy, so that the
    classes of the failure (:func:`_classify`) and the rule of the next address (:func:`_tcp_to_proxy_failed`) read what they always read:
    a timeout is a ``ConnectTimeoutError``, a ``ProxyError`` with a ``socket_err`` that is a timeout too, another ``socket_err`` or none is a
    ``NewConnectionError`` that says it."""
    timed_out = f"Connection to {conn.host} timed out. (connect timeout={conn.timeout})"
    if isinstance(exc, socket.timeout):
        return urllib3.exceptions.ConnectTimeoutError(conn, timed_out)
    if isinstance(exc, socks.ProxyError):
        if isinstance(exc.socket_err, socket.timeout):
            return urllib3.exceptions.ConnectTimeoutError(conn, timed_out)
        return urllib3.exceptions.NewConnectionError(conn, f"Failed to establish a new connection: {exc.socket_err or exc}")
    return urllib3.exceptions.NewConnectionError(conn, f"Failed to establish a new connection: {exc}")


class _SocksBackup:
    """The mixin of a SOCKS connection of urllib3 (``urllib3.contrib.socks``): the socket is opened by :func:`_connect_with_backup`, so that a
    connection that does not finish in :data:`_SOCKS_BACKUP_AFTER` has a backup beside it, as Firefox's, and the negotiation waits for the
    time left of the question (``until``, set by the pool, :class:`_TimedPool`). The errors are those ``urllib3`` makes. The name of the proxy is
    looked up once by the measure, which hands each connection one literal address at a time (:func:`_try_each_address`); when that lookup
    FAILED (``addresses`` is a :class:`invisible_core._udp_exit.LookupFailed`, set by the pool) the connection raises its error, as the
    lookup of the name inside :func:`_open_through_socks` raised it, and the resolver is not asked again."""

    until: Optional[float] = None
    addresses: "Optional[Sequence[str]]" = None

    def _new_conn(self) -> Any:
        host = self.host[1:-1] if self.host.startswith("[") else self.host  # type: ignore[attr-defined]
        connect = self.timeout if isinstance(self.timeout, (int, float)) else None  # type: ignore[attr-defined]
        options, port = self._socks_options, self.port  # type: ignore[attr-defined]
        source, socket_options = self.source_address, self.socket_options  # type: ignore[attr-defined]
        try:
            if isinstance(self.addresses, _udp_exit.LookupFailed):
                raise copy.copy(self.addresses.error)
            return _connect_with_backup(
                lambda register: _open_through_socks(options, (host, port), connect, self.until, source, socket_options, register),
                self.until)
        except OSError as exc:
            raise _as_connection_error(self, exc) from exc


class _SocksHTTPConnection(_SocksBackup, urllib3.contrib.socks.SOCKSConnection):
    pass


class _SocksHTTPSConnection(_SocksBackup, urllib3.contrib.socks.SOCKSHTTPSConnection):
    pass


class _SocksHTTPPool(_TimedPool, urllib3.contrib.socks.SOCKSHTTPConnectionPool):
    ConnectionCls = _SocksHTTPConnection


class _SocksHTTPSPool(_TimedPool, urllib3.contrib.socks.SOCKSHTTPSConnectionPool):
    ConnectionCls = _SocksHTTPSConnection


class _SocksAdapter(requests.adapters.HTTPAdapter):
    """An adapter whose requests through a SOCKS proxy are connected as Firefox connects (:class:`_SocksBackup`) under the time left of the
    question (``until``, see :class:`_Bounds`). Made only for a road that is not spoken to by HTTP ``CONNECT``."""

    def __init__(self, until: float, addresses: "Optional[Sequence[str]]" = None, trust: "Optional[_SharedTrust]" = None,
                 **kwargs: Any) -> None:
        self._until = until
        self._addresses = addresses
        self._trust = trust
        super().__init__(**kwargs)

    def cert_verify(self, conn, url, verify, cert):
        super().cert_verify(conn, url, verify, cert)
        if self._trust is not None:
            self._trust.apply(conn)

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        manager = super().proxy_manager_for(proxy, **proxy_kwargs)
        manager.pool_classes_by_scheme = {"http": functools.partial(_SocksHTTPPool, until=self._until, addresses=self._addresses),
                                          "https": functools.partial(_SocksHTTPSPool, until=self._until, addresses=self._addresses)}
        return manager


def _get_through_socks(url: str, proxies: "Dict[str, str]", timeout: Any, **kwargs: Any) -> Any:
    """``requests.get`` for a road that is not spoken to by HTTP ``CONNECT``, whose ``timeout`` is the :class:`_Bounds` of the question: the same
    request, over the SOCKS connection of :class:`_SocksAdapter`."""
    with requests.Session() as session:
        adapter = _SocksAdapter(timeout.until, getattr(timeout, "addresses", None), getattr(timeout, "trust", None))
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session.get(url, proxies=proxies, timeout=timeout, **kwargs)


def _http_get(url: str, proxies: Optional[Dict[str, str]] = None,
              timeout: Any = None, family: int = socket.AF_INET,
              port_80: "Optional[tuple[Road, ProxyEndpoint]]" = None):
    """One GET of an echo endpoint. THE seam to the network of this module.

    Through a proxy the address family is the proxy's business and the request is
    a plain ``requests.get``; so it is direct with no family asked (``AF_UNSPEC``:
    the system chooses, as it does for a browser). Direct and bound to a family, it
    is made by a private session bound to ``family``, which keeps the choice off
    every global.

    ``port_80`` is ``(road, endpoint)`` of the proxy when the request is the probe of the TUNNEL TO PORT 80 (``url`` is an ``http://``
    URL, :func:`_port_80_url`; the endpoint is what :func:`invisible_core._proxy.parse_proxy` read): it
    answers with the status of the request whatever it is, and follows no redirect (:func:`_tunnel_to_port_80`)."""
    if port_80 is not None:
        assert proxies, "a tunnel to port 80 is asked of a proxy"
        return _tunnel_to_port_80(url, proxies, timeout, *port_80)
    if proxies and getattr(timeout, "connect_by_http", False):
        # A road spoken to by HTTP CONNECT (said by the bounds, from its row of the table of roads): the reply to its CONNECT is waited for
        # under the time left of the question (`_wait_for_the_connect_reply`).
        with requests.Session() as session:
            adapter = _BoundAdapter(until=timeout.until, addresses=getattr(timeout, "addresses", None), trust=getattr(timeout, "trust", None))
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            return session.get(url, proxies=proxies, timeout=timeout)
    if proxies and getattr(timeout, "until", None) is not None:
        # The other road behind a proxy, a SOCKS one (the bounds of a probe carry the time left of the question, and the branch above took the
        # roads spoken to by HTTP CONNECT): connected as Firefox connects (:class:`_SocksBackup`).
        return _get_through_socks(url, proxies, timeout)
    if proxies or family == socket.AF_UNSPEC:
        return requests.get(url, proxies=proxies, timeout=timeout)
    source = _V6_SOURCE if family == socket.AF_INET6 else _V4_SOURCE
    with requests.Session() as session:
        adapter = _BoundAdapter(source, trust=getattr(timeout, "trust", None))
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        try:
            return session.get(url, timeout=timeout)
        except requests.exceptions.ConnectionError as exc:
            if _bind_refused_the_family(exc, url, family):
                # Not a DNS failure: every address of the OTHER family refused the
                # bound socket, and urllib3 reports the last error it met.
                raise requests.exceptions.ConnectionError(
                    f"no route over {'IPv6' if family == socket.AF_INET6 else 'IPv4'} "
                    f"to {urlsplit(url).hostname}") from exc
            raise


def _port_80_url(url: str) -> str:
    """The URL of the same host, in plain text on port 80 (``https://1.1.1.1/cdn-cgi/trace`` -> ``http://1.1.1.1/cdn-cgi/trace``): the
    destination of the twin of a probe, the same address or name through the same proxy."""
    host, path = _host_and_path(url)
    return f"http://{f'[{host}]' if ':' in host else host}{path}"


def _host_and_path(url: str) -> tuple[str, str]:
    """The host (an IPv6 literal without its brackets) and the path (``/`` when empty) of the URL of an echo.

    Built with ``partition`` and not with ``urlsplit``: ``urlsplit`` keeps an ``lru_cache`` of what it parsed, and a launch leaves
    no state behind in the core. An echo URL has the form ``scheme://authority[/path]``, with an authority ``name``, ``name:port``,
    ``IPv4``, ``IPv4:port``, ``[IPv6]`` or ``[IPv6]:port``, and never userinfo, query or fragment: the echoes are the module
    constants ``_LITERAL_ECHOES`` and ``_NAME_ECHOES``, and the doubles the tests put in their place
    (``https://127.0.0.1:<port>/trace``)."""
    authority, slash, rest = url.partition("://")[2].partition("/")
    if authority.startswith("["):
        host = authority[1:].partition("]")[0]
    else:
        host = authority.rpartition(":")[0] if ":" in authority else authority
    return host, slash + rest if slash else "/"


class _TunnelStatus:
    """What a request to port 80 got back: the status line of the origin, and nothing else (the body is not read)."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        self.text = ""

    def raise_for_status(self) -> None:
        pass


def _tunnel_to_port_80(url: str, proxies: Dict[str, str], timeout: Any, road: Road, endpoint: ProxyEndpoint) -> _TunnelStatus:
    """Open a tunnel to port 80 of the host of ``url`` through the proxy and read the status line of ``GET <path>``, whatever status
    it is (a ``301`` is an answer: the tunnel opened and the origin spoke). NO REDIRECT IS EVER FOLLOWED: the question is whether the
    proxy tunnels to port 80, and a redirect leads to another host.

    A road that is spoken to by HTTP ``CONNECT`` (``Road.http_connect``) is spoken to by hand, because ``requests`` sends a plain
    ``GET <absolute-URL>`` for an ``http://`` URL and never a ``CONNECT``: this one writes ``CONNECT host:80``, and only a ``200`` answer
    to it opens the tunnel (:func:`_open_tunnel`). Any other road goes through ``requests`` with the redirect off. ``timeout`` is the pair of ``requests``:
    connecting, then each read. The proxy of the ``CONNECT`` is the ``endpoint`` that ``parse_proxy`` read, never the URL that
    :func:`_proxies_for` built from it. Any other road is a SOCKS one, and ``requests`` opens its tunnel through the connection of
    :class:`_SocksBackup` (``allow_redirects`` is off whatever the connection)."""
    if road.http_connect:
        host, path = _host_and_path(url)
        return _TunnelStatus(_connect_to_port_80(endpoint, host, path, timeout, road.tls_to_proxy))
    if getattr(timeout, "until", None) is not None:
        resp = _get_through_socks(url, proxies, timeout, allow_redirects=False)     # a SOCKS road: connected as Firefox connects
    else:
        resp = requests.get(url, proxies=proxies, timeout=timeout, allow_redirects=False)
    return _TunnelStatus(resp.status_code)


def _connect_to_port_80(endpoint: ProxyEndpoint, host: str, path: str, timeout: Any, tls_to_proxy: bool) -> int:
    """The status of ``GET <path>`` on port 80 of ``host`` through the HTTP or HTTPS proxy ``endpoint`` (see
    :func:`_tunnel_to_port_80`). Raises ``OSError`` or ``ValueError`` when no tunnel opens or no status line comes back."""
    connect_timeout, read_timeout = timeout if isinstance(timeout, tuple) else (timeout, timeout)
    head = _connect_head(host, 80, _proxy_authorization(endpoint.username, endpoint.password).get("Proxy-Authorization"))
    addresses = getattr(timeout, "addresses", None)    # those of the name of the proxy, looked up once by the measure (`_proxy_addresses`)
    if addresses is None:
        sock = socket.create_connection((endpoint.host, endpoint.port), timeout=connect_timeout)
    else:
        sock = _udp_exit.connect_in_turn(addresses, lambda address: socket.create_connection((address, endpoint.port), timeout=connect_timeout))
    try:
        if tls_to_proxy:
            bundle = os.environ.get(environment.CA_BUNDLE) or requests.certs.where()
            sock = ssl.create_default_context(cafile=bundle).wrap_socket(sock, server_hostname=endpoint.host)
        # The reply to the CONNECT is waited for under the time left of the question (`_wait_for_the_connect_reply`); the status line of the
        # origin, after it, under the read half.
        left = _wait_for_the_connect_reply(getattr(timeout, "until", None))
        sock.settimeout(read_timeout if left is None else left)
        _open_tunnel(sock, head)
        sock.settimeout(read_timeout)
        origin = f"[{host}]" if ":" in host else host     # an IPv6 literal is a Host between brackets (RFC 9110 §7.2)
        sock.sendall(f"GET {path} HTTP/1.1\r\nHost: {origin}\r\nConnection: close\r\n\r\n".encode("ascii"))
        return _status_of(_read_head(sock, until=b"\r\n"))
    finally:
        sock.close()


def _read_head(sock: Any, until: bytes = b"\r\n\r\n") -> bytes:
    """The bytes read from ``sock`` up to the end of the head (or of the status line): what a peer sends before it waits."""
    data = b""
    while until not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
        if len(data) > 65536:
            raise ValueError("the head of the answer is too long")
    return data


def _status_of(head: bytes) -> int:
    """The status code of the status line at the start of ``head``; ``ValueError`` when there is none."""
    match = re.match(rb"HTTP/\d(?:\.\d)? (\d{3})", head)
    if match is None:
        raise ValueError("no status line came back")
    return int(match.group(1))


def _bind_refused_the_family(exc: BaseException, url: str, family: int) -> bool:
    """True when ``exc`` is the ``gaierror`` of binding a socket to a wildcard of the
    wrong family, which urllib3 reports exactly like a failed lookup
    (``NameResolutionError``) and which would send the reader to a DNS problem that
    does not exist (and hide the IPv4-only or IPv6-only shape of a host from the exit measurement).
    Told apart by asking the resolver for the same name in the same family: when it
    answers, the lookup was not what failed."""
    chain, cur = [], exc
    while cur is not None and cur not in chain:
        chain.append(cur)
        cur = cur.__cause__ or cur.__context__
    if not any(isinstance(e, socket.gaierror) or type(e).__name__ == "NameResolutionError"
               for e in chain):
        return False
    host = urlsplit(url).hostname
    if not host:
        return False
    try:
        return bool(socket.getaddrinfo(host, None, family, socket.SOCK_STREAM))
    except OSError:
        return False


class _Flight:
    """One direct measurement in progress, and what the callers waiting on it get."""

    def __init__(self) -> None:
        self.done = threading.Event()
        self.exit: Optional[Exit] = None
        self.error: Optional[BaseException] = None


_egress_lock = threading.Lock()
_egress_flight: Optional[_Flight] = None


def measure_exit(
    proxy: Optional[Dict[str, str]],
    stun_servers: Sequence[Any],
    *,
    timeout: float = 10.0,
    budget: float = 15.0,
    known_forms: Optional[Forms] = None,
) -> Exit:
    """The exit of a session as ONE fact (:class:`invisible_core._exit.Exit`), measured once, on the road the session uses.

    One round, nothing kept. WITHOUT A PROXY the echoes for ``v4`` and ``v6`` are asked BY NAME, from the host, side by side (the
    system resolves the name; one echo after the other inside a question), and every form of destination is ``accepted`` (a home line
    has no proxy that refuses one). BEHIND A PROXY every PROBE the road allows is made once, all side by side, each on its own
    connection (:func:`_probe_the_road`): by ADDRESS (``CONNECT 1.1.1.1:443``, a SOCKS5 destination of type 1 or 4), by NAME (``CONNECT
    name:443``, a destination of type 3, which the proxy resolves and nothing here does), and the twin of each on port 80. What answered
    is the record of the road (:func:`judge_probes`): the forms the proxy accepts (``Exit.forms``), the families the exit has, the value
    of each (``v4``, ``v6``), and whether the exit is the same network from one connection to the next (``Exit.stable``). The UDP
    exchange through the relay of a SOCKS5 proxy runs beside them (:mod:`invisible_core._udp_exit`; ``stun_servers`` are the servers it
    asks, as :func:`invisible_core._udp_exit.stun_servers` returns them, and a road with no relay ignores them). NO SERVER, NO
    EXCHANGE: ``stun_servers=()`` opens no UDP exchange at all (no UDP ASSOCIATE reaches the proxy) and ``Exit.udp`` is ``None``;
    the addresses are measured as always. It is what a caller that only compares addresses asks for (the periodic check of a
    session, which has no use for the verdict of the relay). Which probes a road allows is the table of roads
    (:data:`invisible_core._proxy.ROADS`), read by the same code for every session:

    * A SOCKS4 proxy is asked by IPv4 address only (the retail sends it the address). The other proxies, by address and by name, for
      IPv4 and IPv6. ``seen`` is asked of no echo: it is derived (:func:`_seen_of`).
    * A family is absent (``v4`` or ``v6`` is ``None``) only when every probe of it failed. A proxy that tunnels to names only (a SOCKS5
      reply 2 to an address, an HTTP 403 to a ``CONNECT`` to one), or to the addresses of one family of the exit only, has its exit
      measured by name.
    * A road on which no probe got through and every one was answered by the proxy without opening the tunnel (a SOCKS5 reply, an HTTP
      status) is not a refusal of the launch: the measurement keeps it as ``Exit.seen_error`` of kind ``proxy_rejected`` and the exit
      stays unmeasured (``seen``, ``v4``, ``v6`` ``None``, every form ``unmeasured``), because the proxy opens no tunnel to the echoes
      and may open one to the sites of its user. :func:`session_geo_of` goes on with a zone written and refuses a zone ``auto``.
      An exit that rotates (another address for each connection) is not a refusal: ``Exit.stable`` is ``False``.

    So the questions of a session are: direct, ``v4`` and ``v6`` by name; behind a proxy, the probes of its road. ``seen`` is derived
    on every road.

    ``known_forms`` is the record of a road already measured at its birth (the ``forms`` of the :class:`Exit` of the launch). ``None``
    is the birth: every probe and every twin. Given, and behind a proxy, only the probes of ONE form are made and no twin: by address
    when the proxy accepted an address, else by name when it accepted a name; when it accepted neither, the whole measurement. The
    periodic check of a session passes the forms of the Exit of its launch, so it opens one connection per probe of one form (5 with
    the real echoes), never the 20 of a birth. ``Exit.forms`` is then ``known_forms`` itself, because a round of one form with no twin
    says nothing about the others. A direct session ignores it: it is always asked by name and its forms are all accepted.

    ``timeout`` bounds ONE request; ``budget`` bounds the whole step, for each question: the remaining budget is handed to
    each request in turn, so a slow first endpoint shortens the second and the step ends within ``budget`` however many
    endpoints the lists grow to. The IPv6 question has less: its deadline is ``min(budget, _IPV6_PROBE_BUDGET)`` (6 s), the other
    questions keep the whole ``budget``. THE WORST CASE, by construction: the questions run in parallel, so with IPv6 broken the way
    that hangs (a black hole: the path drops the packets and nothing answers) the launch is made longer by at most
    ``_IPV6_PROBE_BUDGET``, and by nothing else; with no IPv6 (the connect fails at once) or with IPv6 that works it costs
    nothing. The UDP exchange has its own end and is waited for after. BEHIND A PROXY a probe is ONE request with that guard (the pair
    of ``timeout`` halves, and the budget of its family): there is no second request and no other echo, and when the guard ends the probe
    has failed. Through a SOCKS proxy the request is made on a connection that is opened as Firefox opens it: when the TCP connection and the
    SOCKS negotiation have not finished after :data:`_SOCKS_BACKUP_AFTER` a second connection to the same address of the proxy is opened
    beside the first, the first to succeed is used, and a refusal of the proxy opens nothing more (:func:`_connect_with_backup`).

    NOTHING IS KEPT: every launch asks again, so what the exit costs is seen on each one. WITHOUT A PROXY, launches that ask at
    the SAME MOMENT wait for the one measurement in flight instead of making their own; the flight ends with the measurement
    and holds no answer after it. WITH A PROXY nothing is shared: a rotating proxy answers with a different exit for every
    connection, so each call is its own measurement, and they run side by side.

    It does not raise for a failed measurement: ``Exit.seen`` is ``None`` and ``Exit.seen_error`` is the
    :class:`GeoTimezoneError` that names the cause, one attempt per endpoint, for the caller that needs an address."""
    if _proxy_is_set(proxy):
        return _measure_exit(proxy, stun_servers, timeout, budget, known_forms=known_forms)

    global _egress_flight
    with _egress_lock:
        flight = _egress_flight
        leader = flight is None
        if leader:
            flight = _egress_flight = _Flight()
    if not leader:
        flight.done.wait()
        if flight.error is not None:
            raise flight.error
        assert flight.exit is not None
        return flight.exit

    try:
        flight.exit = _measure_exit(None, stun_servers, timeout, budget, known_forms=known_forms)
    except BaseException as exc:
        flight.error = exc
        raise
    finally:
        with _egress_lock:
            _egress_flight = None
        flight.done.set()
    return flight.exit


def _seen_of(v4: Optional[str], v6: Optional[str]) -> Optional[str]:
    """The address a dual-stack site sees, on every road (a direct session and every road behind a proxy; no dual-stack echo is asked):
    the IPv6 address when there is one, else the IPv4 one. BEHIND A PROXY, where the road accepts addresses, the browser names the
    FIRST address of the DoH answer to the proxy that is of a family the exit has, and the answer has the AAAA addresses first. The
    lines are those of the series of the version 77 (``e8ee1cf3``) for the files of the series, and of the tree it exports (Firefox 159
    with the series applied) for Mozilla's files, under ``netwerk/``:

    * The browser resolves the name itself (DoH through the proxy) and the answers are merged with the AAAA addresses FIRST:
      ``dns/TRRQuery.cpp:19-38`` (``merge_rrset``) and ``:260-269`` (the A and the AAAA are merged for ``AF_UNSPEC``).
    * Nothing reorders them by default. ``network.dns.preferIPv6`` is false
      (``modules/libpref/init/StaticPrefList.yaml:17149-17152``) and ``dns/nsHostResolver.cpp:384`` and ``:1632`` sort only when it
      is true (and then put IPv6 first, which is the same order). The one reorder of the session is for an exit that lacks a family:
      the addresses of the families it has go first (``dns/StealthSessionResolver.cpp:325-349``, ``base/StealthExitFamily.cpp:146-169``,
      called from ``dns/nsHostResolver.cpp:1521``).
    * The proxy is sent that first address and no other. For HTTP and HTTPS the lookup is the engine's
      (``protocol/http/StealthConnectTarget.cpp:200-286`` and ``:315-383``): ``ChooseConnectAddress`` (``:293-313``) takes the first
      address of the record that is of a family the exit has and the CONNECT of the two tunnels names it (``nsHttpConnection.cpp:2071``,
      ``Http2StreamTunnel.cpp:312``; the HTTP/3 tunnel is not hooked, only a ``masque`` proxy opens one); a refused tunnel does not try
      the next address. Where the road accepts addresses the socket transport of a SOCKS proxy takes the first address of the record,
      ``base/nsSocketTransport2.cpp:2166`` (``GetNextAddr``).
    * Happy Eyeballs is off behind an HTTP, an HTTPS or a SOCKS4 proxy, as Mozilla has it (``protocol/http/nsHttpChannel.cpp:8356-8367``:
      the condition ``mProxyInfo`` of ``canUseHappyEyeballs``, now read through ``StealthProxyTurnsHappyEyeballsOff``,
      ``StealthConnectTarget.cpp:432-434``). Behind the SOCKS5 proxy of a session whose proxy info does not leave the name to the proxy it
      is on where ``network.http.happy_eyeballs_enabled`` is on (``StealthConnectTarget.cpp:414-418``) and it prefers IPv4 where the exit
      has no IPv6 (``protocol/http/HappyEyeballsConnectionAttempt.cpp:181-192``, ``StealthConnectTarget.cpp:436-442``). Where it is off,
      the connection that races two families is ``protocol/http/DnsAndConnectSocket.cpp:162-189`` and ``:225-229``: the backup transport
      starts after ``network.http.connection-retry-timeout`` = 250 ms (``modules/libpref/init/all.js:1197``,
      ``DnsAndConnectSocket.cpp:310-331``) and asks IPv4 only because ``network.http.fast-fallback-to-IPv4`` is true (``all.js:1229``,
      ``DnsAndConnectSocket.cpp:182-189``); for an HTTP or HTTPS proxy that connection is the one to the proxy, whose address is not
      the exit's.

    FOR AN EXIT WITH NO IPv6 the lookup still asks A and AAAA, as the retail does on a host with no IPv6: the declared network says whether
    the context's exit has IPv6 (``netwerk/base/StealthExitFamily.cpp:103-107``, ``StealthContextHasIPv6``) and the hook of every lookup
    changes only its request mode, never its family (``netwerk/dns/StealthSessionResolver.cpp:237-246``, ``StealthApplySessionFlags``,
    called from ``netwerk/dns/nsHostResolver.cpp:454`` and ``:895``). The answer is ordered by the exit, the connection takes the first
    address of a family the exit has, a record with none is a refused connection (``StealthExitFamily.cpp:171-185``) and a socket connect to
    an IPv6 address fails locally as on a host with no IPv6 route (``netwerk/base/StealthIPv6Literal.cpp:54-73``): the exit whose ``v6``
    is ``None`` here. There is no pref for it: ``network.dns.disableIPv6`` is not written.

    A DIRECT SESSION connects in the same order, by another path. The system resolver answers (DoH is off without a proxy, decision
    core-19) and Happy Eyeballs v3 starts from ``DualStackPreferV6``: it moves to IPv4 only when ``NetworkConnectivityService`` has
    seen IPv6 ``NOT_AVAILABLE`` and IPv4 ``OK`` (``protocol/http/HappyEyeballsConnectionAttempt.cpp:167-192``). Without Happy Eyeballs
    the connection is ``protocol/http/DnsAndConnectSocket.cpp:162-189``: the primary transport takes the FIRST address of the
    system resolver, in the order of RFC 6724 (IPv6 first on a host that has a global IPv6 address), and the backup transport
    asks IPv4 only after 250 ms (``all.js:1197`` and ``:1229``, ``DnsAndConnectSocket.cpp:225-229`` and ``:310-331``,
    ``base/nsSocketTransport2.cpp:2166``). An IPv6-only echo that answers therefore says "the IPv6 connectivity works", which is what
    makes the browser connect over IPv6.

    THE LIMIT, which this rule does not hide, is the one of the roads where two families race and of a direct session: the transport of a
    SOCKS proxy that takes more than 250 ms to connect over IPv6 (or a direct IPv6 slower than that) can let the IPv4 backup win, and
    the site then sees the IPv4 address while ``seen`` says the IPv6 one; behind SOCKS5 with Happy Eyeballs the two families are raced
    by that engine. A cell of the laboratory compares what the proxy receives (the ATYP of the destination) with ``seen``. An HTTP or
    HTTPS proxy has no such limit: its CONNECT is made once, to the first address."""
    return v6 or v4


def _question_urls(road: Road) -> "Dict[str, Tuple[Tuple[str, ...], bool]]":
    """The echoes a DIRECT session asks, one after the other: ``{question: (urls, by_literal)}``, always by name (the system resolves
    it). A road behind a proxy asks no question: it makes probes (:func:`_probes_of`). ``seen`` is not a question: every road derives
    it (:func:`_seen_of`)."""
    if road.address_families or road.name_families:
        return {}
    return {key: (urls, False) for key, urls in _NAME_ECHOES.items()}


def _echo_address(text: str, by_literal: bool) -> str:
    """The address an echo reply says: the whole text of a by-name echo, the ``ip=`` line of a by-literal one (``key=value``
    lines)."""
    if not by_literal:
        return text.strip()
    for line in text.splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "ip":
            return value.strip()
    raise ValueError("the reply has no ip= line")


def _ask_one(question: str, url: str, by_literal: bool, proxies: "Optional[Dict[str, str]]", proxy: Optional[Dict[str, str]],
             timeout: float, remaining: float, connect_by_http: bool = False,
             addresses: "Optional[Sequence[str]]" = None,
             trust: "Optional[_SharedTrust]" = None) -> "Tuple[Optional[str], Optional[_Attempt]]":
    """ONE request to ONE echo, made once: ``(the address it reports, None)``, or ``(None, the attempt that failed)``. The address is of the
    family ``question`` is about, is routable, and for ``v6`` is one the core accepts as the network of a home; anything else is a
    failed attempt. ``remaining`` is what is left of the deadline of the question: a request through a SOCKS proxy takes the connect half
    of that slice for each address whose TCP connect times out. ``proxies`` is one
    mapping, or the LIST of the mappings of a SOCKS proxy, one per address of its name (:func:`_try_each_address`). ``connect_by_http`` is the
    column ``http_connect`` of the road of the request (the caller knows the road): whether the reply to its ``CONNECT`` is waited for under the
    time left of the question (:func:`_wait_for_the_connect_reply`). ``addresses`` are those of the name of the proxy that the measure looked
    up once (:func:`_proxy_addresses`): the request carries them in its bounds to the code that opens the TCP connection to the proxy. ``trust``
    is the context the measure made once for the bundle (:class:`_SharedTrust`): the request carries it in its bounds to the adapter."""
    started = time.monotonic()
    try:
        # A PAIR, not a scalar. `requests` applies a scalar timeout to the CONNECT phase and then again to the READ
        # phase, so `timeout=10` can spend twenty seconds in a single call and blow a budget of fifteen on its own
        # (measured 2026-08-10 with a proxy that had stopped routing: `20.1s` against `budget=15` and "1 of 3
        # endpoints"). Half per phase guarantees that ONE call cannot exceed what is left, so the loop really does
        # reach the second and third endpoint when the first goes quiet.
        slice_ = min(timeout, remaining)
        # The family of the socket is told only to a request the host makes itself and bound to one family.
        bound = {} if proxies else {"family": _SOCKET_FAMILY[question]}
        resp = _try_each_address(lambda way: _http_get(url, proxies=way, timeout=_Bounds(slice_ / 2, slice_ / 2, started + remaining, connect_by_http, addresses, trust), **bound),
                                 proxies)
        resp.raise_for_status()
        parsed = ipaddress.ip_address(_echo_address(resp.text, by_literal))   # raises ValueError if not an IP
        wanted = _QUESTION_VERSION[question]
        if parsed.version != wanted:
            raise ValueError(f"the reply is an IPv{parsed.version} address, and this echo is asked for IPv{wanted}")
    except Exception as exc:  # noqa: BLE001 - one failed attempt
        kind, detail = _classify(exc)
        return None, _Attempt(url, time.monotonic() - started, kind, _without_credentials(detail, proxy))

    if any(parsed in net for net in _NOT_ROUTABLE):
        # A well-formed answer that cannot be an egress IP. Recorded as a failed attempt rather than returned, because
        # until 2026-09-02 it WAS returned: a proxy that had stopped routing answered `10.x.x.x` here, sailed through,
        # and failed two steps later as "not present in the geoip database" - which blames the database for a proxy
        # that was not proxying.
        return None, _Attempt(url, time.monotonic() - started, "not_routing", f"{parsed} is not a routable public address")
    if question == "v6":
        try:
            prefix6_of(str(parsed))
        except ValueError:
            # An IPv6 address the engine would refuse as the network of a home (Teredo, 6to4, documentation): not an
            # IPv6 exit, for the declaration it would have to feed.
            return None, _Attempt(url, time.monotonic() - started, "not_routing",
                                  f"{parsed} is not a global unicast address a home could have")
    return str(parsed), None


def _ask(question: str, urls: "Tuple[str, ...]", by_literal: bool, proxies: "Optional[Dict[str, str]]",
         proxy: Optional[Dict[str, str]], timeout: float, budget: float,
         trust: "Optional[_SharedTrust]" = None) -> "Tuple[Optional[str], List[_Attempt]]":
    """One question of the exit of a DIRECT session (``v4`` or ``v6``): the echoes in turn until one answers with an address of the
    family the question is about. ``(address or None, the attempts that failed)``."""
    attempts: "List[_Attempt]" = []
    deadline = time.monotonic() + budget
    for url in urls:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        address, attempt = _ask_one(question, url, by_literal, proxies, proxy, timeout, remaining, trust=trust)
        if address is not None:
            return address, attempts
        assert attempt is not None
        attempts.append(attempt)
    return None, attempts


# ---------------------------------------------------------------------------------------------------------------------------
# THE PROBES: what the exit of a session behind a proxy is asked, and what the answers say about the road.
#
# ⛔ THIS MEASURES THE ROAD; IT DOES NOT BY ITSELF START THE BROWSER ON A PROXY THAT TUNNELS ONLY TO NAMES. What it gives the launch is
# the exit of such a proxy (the families, the address a site sees, the zone and the language) and the record of the forms the proxy
# accepts (``Exit.forms``). What the PROXY IS SENT by the engine (the name or the address in the CONNECT) is decided by the engine, with
# the record that reaches it on the wire in a later change; until then the engine sends what it sent.

#: The two forms of destination a probe is made with.
ADDRESS = "address"
NAME = "name"


class _Probe(NamedTuple):
    """One question to one echo, through the proxy: the form of its destination, the question (``v4`` or ``v6``), the URL, and its
    position among the echoes of that form and question (the order in which the answers are preferred)."""

    form: str
    question: str
    url: str
    order: int


class _Answer(NamedTuple):
    """What one probe got, as :func:`judge_probes` reads it: ``address`` is what the echo reported (``None``: the probe failed), ``twin``
    whether the twin of the probe, the same destination on port 80, was tunnelled, and ``refused`` whether the PROXY answered the request
    without opening the tunnel (a status of HTTP other than a 2xx and a 407, a reply of SOCKS other than 0: the attempt of kind
    ``proxy_rejected``). A time that ran out is not a refusal, and neither is a 407 (the credentials)."""

    form: str
    question: str
    order: int
    address: Optional[str]
    twin: bool
    refused: bool = False


class Judgement(NamedTuple):
    """What the answers of the probes say: the forms the proxy accepts, the address of each family, whether the exit is stable, and, when the
    proxy refused the addresses of a family of the exit, why (``reason``; ``None`` otherwise)."""

    forms: Forms
    v4: Optional[str]
    v6: Optional[str]
    stable: Optional[bool]
    reason: Optional[str] = None


def _probes_of(road: Road, form: Optional[str] = None) -> "List[_Probe]":
    """Every probe the road allows, in the order the answers are preferred: by ADDRESS (IPv4 then IPv6), then by NAME. A direct session
    has none. With ``form`` (``address`` or ``name``) only the probes of that form."""
    probes: "List[_Probe]" = []
    for this, families, echoes in ((ADDRESS, road.address_families, _LITERAL_ECHOES), (NAME, road.name_families, _NAME_ECHOES)):
        if form is not None and form != this:
            continue
        for family in families:
            question = _FAMILY_QUESTION[family]
            probes.extend(_Probe(this, question, url, order) for order, url in enumerate(echoes[question]))
    return probes


def judge_probes(answers: "Sequence[_Answer]") -> Judgement:
    """The rule: from what the probes answered to the forms, the families and the value of the exit. A PURE function (no network, no
    clock): the same answers give the same record whatever the order they came in. A probe that is not in ``answers`` was not made.

    * A family is there when ANY probe of it answered, of either form: it is absent only when all of them failed.
    * ``address`` is ``accepted`` when, for EVERY family the exit has, a probe by address of that family answered AND no probe by address of
      a family the exit has was refused by the proxy; ``refused`` when some probe by address of a family the exit has was refused (the
      ``reason`` says how many of how many), and else when, for some family the exit has, probes by address were made and none answered,
      and at least two by name did (one answer can be luck, two are the proxy); else ``unmeasured``. A family the exit has not does not
      count: the engine sends no literal of it. A refusal counts only on a road that has a form by name, that is, when probes by name were
      made: on one that has none (SOCKS4, which the retail sends the address, ``_proxy.py:59`` and ``:92``) the road of the addresses is the
      only one, as the retail's, and the verdict stays the one the answers by address give. WHY EVERY FAMILY AND EVERY REFUSAL: the engine sends the proxy the FIRST address of the
      record, with the AAAA first, and does not try the next (the comment of :func:`_seen_of` cites the lines). A proxy that tunnels to the
      IPv4 addresses but refuses the IPv6 ones (a ``CONNECT`` to an IPv6 literal answered 454 with an empty reply) of an exit that has IPv6
      would make the page fail while the declared road said "addresses accepted"; and so would a proxy that tunnels to some IPv4
      literals and answers 525 to the others (the address the engine sends is the first of the record, whichever literal it is). The
      declared road must be the one the engine can really use, and when an address fails in a family of the exit the road is the names, as
      the stock browser sends.
    * ``name`` is ``accepted`` when a probe by name answered; ``refused`` when none did and at least two by address did; else
      ``unmeasured``, and ``unmeasured`` when no probe by name was made (SOCKS4 sends no name).
    * ``port_80`` is ``accepted`` when a twin on port 80 was tunnelled; ``refused`` when none was and at least two probes on 443
      answered; else ``unmeasured``.
    * The value of a family comes from the probes by address when ``address`` is ``accepted``, else from those by name; when that form
      has no answer for the family it comes from the other form (a family a probe saw is never reported absent); among those that
      answered, the FIRST in the order of the lists, never the first to arrive: the outcome does not depend on the timing.
    * ``stable`` is read from the answers already there: ``False`` when two answers of one family name different networks
      (:func:`invisible_core._exit.network_identity`), ``True`` when a family answered at least twice and no family differs, ``None``
      when no family answered twice.
    * The code of a reply (a SOCKS5 reply, an HTTP status) decides nothing by its value: only whether the proxy ANSWERED without opening the
      tunnel (``refused``, read from the class of the attempt by whoever builds the answers) counts, for ``address``; a time that ran out
      and a 407 are not a refusal."""
    made = {form: [a for a in answers if a.form == form] for form in (ADDRESS, NAME)}
    answered = {form: [a for a in made[form] if a.address is not None] for form in (ADDRESS, NAME)}

    exit_families = {a.question for a in answered[ADDRESS] + answered[NAME]}
    by_address = {a.question for a in answered[ADDRESS]}
    asked_by_address = {a.question for a in made[ADDRESS]}

    reasons = []
    for question in sorted(exit_families if made[NAME] else ()):
        asked = [a for a in made[ADDRESS] if a.question == question]
        refused = sum(1 for a in asked if a.refused)
        if refused:
            reasons.append(f"the proxy refused {refused} of {len(asked)} CONNECTs to an address of the family {question} of the exit")

    if reasons:
        address = REFUSED
    elif exit_families and exit_families <= by_address:
        address = ACCEPTED
    elif len(answered[NAME]) >= 2 and (exit_families - by_address) & asked_by_address:
        address = REFUSED
    else:
        address = UNMEASURED
    if answered[NAME]:
        name = ACCEPTED
    else:
        name = REFUSED if made[NAME] and len(answered[ADDRESS]) >= 2 else UNMEASURED

    total = len(answered[ADDRESS]) + len(answered[NAME])
    if any(a.twin for a in answers):
        port_80 = ACCEPTED
    else:
        port_80 = REFUSED if total >= 2 else UNMEASURED
    forms = Forms(name=name, address=address, port_80=port_80)

    def value(question: str) -> Optional[str]:
        for form in ((ADDRESS, NAME) if address == ACCEPTED else (NAME, ADDRESS)):
            found = sorted((a for a in answered[form] if a.question == question), key=lambda a: a.order)
            if found:
                return found[0].address
        return None

    identities = {question: {network_identity(a.address) for a in answered[ADDRESS] + answered[NAME] if a.question == question}
                  for question in ("v4", "v6")}
    counts = {question: sum(1 for a in answered[ADDRESS] + answered[NAME] if a.question == question) for question in ("v4", "v6")}
    stable: Optional[bool] = None
    if any(len(found) > 1 for found in identities.values()):
        stable = False
    elif any(count >= 2 for count in counts.values()):
        stable = True
    return Judgement(forms, value("v4"), value("v6"), stable, "; ".join(reasons) or None)


def _probe_through_proxy(probe: _Probe, proxies: "Dict[str, str]", proxy: Optional[Dict[str, str]], timeout: float,
                         budget: float, connect_by_http: bool = False,
                         addresses: "Optional[Sequence[str]]" = None,
                         trust: "Optional[_SharedTrust]" = None) -> "Tuple[Optional[str], Optional[_Attempt]]":
    """One probe: one request to one echo, with no second request and no other echo (through a SOCKS proxy the request is made on the
    connection of :class:`_SocksBackup`, which has a backup beside it when it is slow, as Firefox's has). Its limit is the guard of a
    question (the ``timeout`` of each request and the budget of its family, :data:`_QUESTION_BUDGET`); when it runs out the probe has
    failed."""
    return _ask_one(probe.question, probe.url, probe.form == ADDRESS, proxies, proxy, timeout,
                    min(budget, _QUESTION_BUDGET.get(probe.question, budget)), connect_by_http, addresses, trust)


def _twin_through_proxy(probe: _Probe, proxies: "Dict[str, str]", road: Road, endpoint: ProxyEndpoint, timeout: float,
                        budget: float, addresses: "Optional[Sequence[str]]" = None) -> bool:
    """Whether the twin of ``probe`` (the same host on port 80, through the same proxy and with the same form of destination) was
    tunnelled: the request got a status line, whichever it is. One request, with the guard of the probe it follows."""
    question = min(budget, _QUESTION_BUDGET.get(probe.question, budget))
    slice_ = min(timeout, question)
    until = time.monotonic() + question
    try:
        _try_each_address(lambda way: _http_get(_port_80_url(probe.url), proxies=way, timeout=_Bounds(slice_ / 2, slice_ / 2, until, addresses=addresses),
                                                port_80=(road, endpoint)), proxies)
    except Exception:  # noqa: BLE001 - a twin that fails is a tunnel to port 80 that did not open
        return False
    return True


def _form_to_ask(known_forms: Optional[Forms]) -> Optional[str]:
    """The ONE form a road already measured is asked by: ``address`` when the proxy accepted the addresses of every family of the exit,
    else ``name`` when it accepted a name, else ``None`` (nothing accepted is known, or nothing is known: the whole measurement)."""
    if known_forms is None:
        return None
    if known_forms.address == ACCEPTED:
        return ADDRESS
    return NAME if known_forms.name == ACCEPTED else None


def _probe_the_road(endpoint: ProxyEndpoint, proxy: Optional[Dict[str, str]], road: Road, timeout: float,
                    budget: float, known_forms: Optional[Forms] = None,
                    addresses: "Optional[Sequence[str]]" = None,
                    trust: "Optional[_SharedTrust]" = None) -> "Tuple[Judgement, List[_Attempt], int]":
    """Every probe of the road, ONCE, side by side (a thread for each probe and one for each twin, each on its own connection, and through
    a SOCKS proxy on a backup connection too when it is slow, :class:`_SocksBackup`), and what they say (:func:`judge_probes`).
    ``(judgement, the attempts that failed in the order of the probes, the number of probes)``. A probe whose attempt is of kind
    ``proxy_rejected`` (the proxy answered without opening the tunnel) is a ``refused`` answer.

    ``addresses`` are those of the name of the proxy (:func:`_proxy_addresses`, looked up once by :func:`_measure_exit`). A road spoken to
    by SOCKS (not ``http_connect``) is asked at them in turn, the next one only when the TCP connection to the previous one failed
    (:func:`_try_each_address`). An HTTP or HTTPS proxy keeps its name in the URL it is given (the ``CONNECT``, the ``Proxy-Authorization``, the
    SNI and the certificate check are those of the name), and its TCP connection is opened at the same addresses, in the same order and by the
    same rule (:class:`_OpensAtTheAddresses`, :func:`_connect_to_port_80`). ``None``: every connection looks the name up itself.

    With ``known_forms`` that accept a form (:func:`_form_to_ask`) only the probes of that form are made, with no twin and no probe of
    the other form, and the judgement keeps ``known_forms`` as its forms: the record of the road at its birth, which a round of one form
    says nothing about."""
    form = _form_to_ask(known_forms)
    probes = _probes_of(road, form)
    if not probes:
        form = None
        probes = _probes_of(road)
    ways: "List[Optional[str]]" = [endpoint.host] if road.http_connect or not addresses else list(addresses)
    proxies = {ADDRESS: [_proxies_for(endpoint, road, address=way) for way in ways],
               NAME: [_proxies_for(endpoint, road, by_name=True, address=way) for way in ways] if road.name_scheme else [{}]}
    got: "List[Tuple[Optional[str], Optional[_Attempt]]]" = [(None, None)] * len(probes)
    twins = [False] * len(probes)

    # Given only when there are some: a measure that was not given any (a test of the probes that stands in for ``_probe_through_proxy``) calls them as before.
    looked_up = {} if addresses is None else {"addresses": addresses}
    trusted = {} if trust is None else {"trust": trust}

    def ask(index: int) -> None:
        got[index] = _probe_through_proxy(probes[index], proxies[probes[index].form], proxy, timeout, budget, road.http_connect, **looked_up, **trusted)

    def twin(index: int) -> None:
        twins[index] = _twin_through_proxy(probes[index], proxies[probes[index].form], road, endpoint, timeout, budget, **looked_up)

    targets = ((ask, "443"),) if form is not None else ((ask, "443"), (twin, "80"))
    threads = [threading.Thread(target=target, args=(index,), name=f"invisible-exit-{probe.form}-{probe.question}-{probe.order}-{label}",
                                daemon=True)
               for index, probe in enumerate(probes) for target, label in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    answers = [_Answer(p.form, p.question, p.order, got[i][0], twins[i], got[i][1] is not None and got[i][1].kind == "proxy_rejected")
               for i, p in enumerate(probes)]
    attempts = [attempt for _, attempt in got if attempt is not None]
    judgement = judge_probes(answers)
    if form is not None:
        judgement = judgement._replace(forms=known_forms)
    return judgement, attempts, len(probes)


def _measure_exit(proxy: Optional[Dict[str, str]], stun_servers: Sequence[Any], timeout: float, budget: float, *,
                  known_forms: Optional[Forms] = None) -> Exit:
    """One round of :func:`measure_exit`; see there."""
    started = time.monotonic()
    try:
        endpoint = parse_proxy(proxy) if _proxy_is_set(proxy) else None
    except ValueError as exc:
        # The one reader of a proxy refuses it: nothing can be asked through it.
        return Exit(None, None, None, None, exc, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None)
    road = road_of(endpoint)
    # ⛔ THE NAME OF THE PROXY IS ASKED OF THE RESOLVER ONCE PER MEASURE, HERE, for every road (SOCKS, HTTP and HTTPS), whether it answers or
    # not (the failure is kept as it came, `_udp_exit.LookupFailed`), as the retail's DNS cache serves the connections that follow one lookup:
    # the measure makes about twenty connections to the proxy (the probes by address and by name, their twins on port 80, the UDP exchange) and
    # none of them looks the name up again. Every connection opens its TCP connection at these addresses, in the order of the system, the next
    # one only when the TCP connection to the previous one failed (`_try_each_address` for SOCKS, `_OpensAtTheAddresses` for the probes
    # through an HTTP or HTTPS proxy, `_connect_to_port_80` for their twins, `_udp_exit.probe_udp_exit` for the control connection of the
    # UDP exchange). What the browser and the proxy are given keeps the NAME (`proxy`, `endpoint`, the URL of the proxy of each request, the
    # `CONNECT`, the SNI and the certificate check of an HTTPS proxy): only the address of the TCP connection changes.
    addresses = _proxy_addresses(endpoint) if endpoint is not None else None
    # ⛔ THE BUNDLE OF CERTIFICATE AUTHORITIES IS READ ONCE PER MEASURE, HERE, before the clock of any probe starts (:class:`_SharedTrust`): the probes on
    # 443 verify against one context, and none of them reads the file while the others wait for the GIL.
    trust = _SharedTrust.of_requests()
    # The UDP exchange runs beside the echoes, through the same proxy: the two are independent until they are compared, so
    # a launch pays the longer of the two and not their sum. A road with no relay starts none.
    pending = _udp_exit.start_measurement(proxy, stun_servers, addresses) if road.udp_relay and len(stun_servers) else None

    if endpoint is None:
        # A direct session: the system resolves the name, one echo after the other, and there is no proxy that refuses a form.
        questions = _question_urls(road)
        answers: "Dict[str, Tuple[Optional[str], List[_Attempt]]]" = {}

        def run(question: str) -> None:
            urls, by_literal = questions[question]
            answers[question] = _ask(question, urls, by_literal, None, proxy, timeout,
                                     min(budget, _QUESTION_BUDGET.get(question, budget)), trust)

        threads = [threading.Thread(target=run, args=(question,), name=f"invisible-exit-{question}", daemon=True)
                   for question in questions]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        v4 = answers.get("v4", (None, []))[0]
        v6 = answers.get("v6", (None, []))[0]
        # The attempts of the two families, which are what `seen` is derived from.
        attempts = [attempt for question in questions for attempt in answers[question][1]]
        total = sum(len(urls) for urls, _ in questions.values())
        v4_failed = tuple(answers.get("v4", (None, []))[1])
        forms, stable = Forms(ACCEPTED, ACCEPTED, ACCEPTED), None
    else:
        judgement, attempts, total = _probe_the_road(endpoint, proxy, road, timeout, budget, known_forms, addresses, trust)
        v4, v6, forms, stable = judgement.v4, judgement.v6, judgement.forms, judgement.stable
        v4_failed = tuple(a for a in attempts if a.url in set(_LITERAL_ECHOES["v4"]) | set(_NAME_ECHOES["v4"]))

    seen = _seen_of(v4, v6)
    udp = None   # a road with no relay, or no server asked: no exchange was made
    if pending is not None:
        pending.exit_is(v4, v6)
        udp = pending.probe()
    error = None
    if seen is None:
        if endpoint is not None and attempts and all(a.kind == "proxy_rejected" for a in attempts):
            # Every probe made was answered by the proxy without opening the tunnel: it opened no tunnel to any destination asked.
            error = _proxy_rejected(endpoint, proxy, attempts)
        else:
            error = _unseen(attempts, total, proxy, endpoint is not None, budget, time.monotonic() - started)
    return Exit(seen, v4, v6, udp, error, v4_failed, forms=forms, stable=stable)


_REPLY_SEEN = re.compile(r"answered (reply \d|\d{3}) to CONNECT")


def _proxy_rejected(endpoint: ProxyEndpoint, proxy: Optional[Dict[str, str]], attempts: "List[_Attempt]") -> GeoTimezoneError:
    """The error of a proxy that answered without opening the tunnel to any destination asked, names and addresses (``kind="proxy_rejected"``):
    the proxy (as ``type://host:port``, never its credentials), the codes it answered, what to do, and one line per probe."""
    host = f"[{endpoint.host}]" if ":" in endpoint.host else endpoint.host
    codes: "List[str]" = []
    for attempt in attempts:
        found = _REPLY_SEEN.search(attempt.detail)
        if found and found.group(1) not in codes:
            codes.append(found.group(1))
    lines = [
        f"the proxy {endpoint.type}://{host}:{endpoint.port} opened no tunnel to any destination asked, names and addresses "
        f"(answers seen: {', '.join(codes)})",
        f"what to do: {_remedy('proxy_rejected', True)}",
        "to go on with this proxy anyway, give an explicit IANA zone (timezone=\"Europe/Rome\"): the exit is then not measured and "
        "the launch goes on",
    ]
    lines.extend(a.line() for a in attempts)
    return GeoTimezoneError(_without_credentials("\n".join(lines), proxy), kind="proxy_rejected", attempts=tuple(attempts))


def _unseen(attempts: "List[_Attempt]", total: int, proxy: Optional[Dict[str, str]], proxied: bool, budget: float,
            spent: float) -> GeoTimezoneError:
    """The error that says why no address was seen: the class of the failures (one, or ``mixed``), the advice for the path the
    requests took, and one line per attempt."""
    tried = len(attempts)
    kinds = {a.kind for a in attempts}
    if not attempts:
        # NOT "mixed". Nothing failed for differing reasons, because nothing ran at all - the budget was already spent when
        # this step started.
        kind = "no_endpoint_tried"
    elif len(kinds) == 1:
        kind = kinds.pop()
    else:
        kind = "mixed"
    through = "through the proxy" if proxied else "directly (no proxy set)"

    lines = [
        f"could not discover the egress IP {through}: {_remedy(kind, proxied)}",
        f"tried {tried} of {total} endpoint(s) in {spent:.1f}s of a {budget:g}s budget",
    ]
    lines.extend(a.line() for a in attempts)
    if tried < total:
        # The signature of the pathology fixed on 2026-08-10, kept visible so a regression is legible in the message instead
        # of needing a bisection: one endpoint eating the whole budget means the other two never ran, so the redundancy that
        # is supposed to cover a single outage never applies.
        lines.append(
            f"  NOTE: the budget ran out with {total - tried} endpoint(s) never "
            f"tried, so the redundancy never came into play")
    return GeoTimezoneError("\n".join(lines), kind=kind, attempts=tuple(attempts))


def refusal_of(exit: Exit, proxied: bool) -> Optional[GeoTimezoneError]:
    """The refusal a launch makes of this exit, or ``None``. One shape, which a launch and a context with a proxy of its own both
    raise, whatever zone was asked for (an explicit zone does not save a browser that cannot connect): a direct session whose exit
    has ``v6`` and no ``v4`` (``kind="ipv6_only_no_proxy"``).

    A session behind a proxy has NO refusal here. A proxy on which no probe got through and every one was answered without opening
    the tunnel (``kind="proxy_rejected"``, kept by the measurement as ``exit.seen_error``) says only that it opens no tunnel to the
    echoes of the measurement: a proxy that lets through an allowlist of sites answers every echo that way and carries the sites of its
    user, where a retail Firefox starts. So the exit stays unmeasured (``seen``, ``v4`` and ``v6`` are ``None``, every form
    ``unmeasured``), a zone written goes on with it, and a zone ``auto``, which needs the address of the exit, is refused by
    :func:`session_geo_of` with that same ``seen_error``.

    The message names the IPv4 echoes of THIS measurement that failed (``exit.v4_failed``: URL, class and reason of each, as
    :meth:`_Attempt.line` writes them); nothing is asked again."""
    if proxied:
        return None
    if exit.v4 is not None or exit.v6 is None:
        return None
    lines = [_remedy("ipv6_only_no_proxy", False)]
    if exit.v4_failed:
        lines.append("the IPv4 echoes asked of this exit failed (%d):" % len(exit.v4_failed))
        lines.extend(attempt.line() for attempt in exit.v4_failed)
    else:
        lines.append("no IPv4 echo was asked: the budget was spent before the first one")
    return GeoTimezoneError("\n".join(lines), kind="ipv6_only_no_proxy", attempts=exit.v4_failed)


def _geo_record(ip: str, mmdb_path: Any) -> "Optional[Dict[str, Any]]":
    """The ONE place that opens the database and reads a record.

    The three functions below - timezone, locale and coordinates - read the SAME
    record of the SAME IP, and before this function two of them repeated the same
    three lines. Adding the third would have made three copies of how the
    database is read, which is rule 16 broken while applying it.

    Returns ``None`` when the IP is not there: the caller decides whether that is
    fatal (the timezone, which behind a proxy must fail loudly) or not (the
    locale, which has a declared fallback).

    ⛔ THE MODE IS EXPLICIT, AND ``MODE_MMAP`` ON PURPOSE ([B227], 2026-09-25).
    The default picks the C extension, which on Windows opens the file with a
    path in BYTES and cannot find a name that is not ASCII. The cache lives
    under the user's profile, so every Windows user called José, Müller or with
    a CJK account name got ``FileNotFoundError`` on a database that exists, and
    behind a proxy that refused the launch outright. Measured on the same file:
    ``MODE_AUTO`` and ``MODE_MMAP_EXT`` fail, ``MODE_MMAP``, ``MODE_FILE`` and
    ``MODE_MEMORY`` answer. ``MODE_MMAP`` opens the file from Python and maps it
    like the extension does; the handful of lookups a launch makes do not
    notice the pure-Python reader.

    A database that is there but cannot be read is said as such
    (``geoip_unreadable``), not as the bare ``OSError``, which named a missing
    file and sent the reader looking for a download problem.
    """
    import maxminddb

    try:
        with maxminddb.open_database(str(mmdb_path), mode=maxminddb.MODE_MMAP) as reader:
            record = reader.get(ip)
    # `InvalidDatabaseError` is a RuntimeError in maxminddb, so it is named
    # rather than caught through a base class that would also swallow ours.
    except (OSError, ValueError,
            getattr(maxminddb, "InvalidDatabaseError", ValueError)) as exc:
        raise GeoTimezoneError(
            f"the geoip database at {mmdb_path} could not be read - "
            f"{_remedy('geoip_unreadable', False)}: {exc}",
            kind="geoip_unreadable") from exc
    return record if isinstance(record, dict) else None


def ip_to_coordinates(ip: str, mmdb_path: Any) -> "tuple[float, float]":
    """Map ``ip`` -> (latitude, longitude) from the same record as the timezone.

    ⛔ It is the ONE source of the declared position: the engine no longer asks
    the hardware anything (no WiFi, no GPS, no cell) and asks Google nothing. The
    position comes out of the proxy's exit IP, exactly as the timezone and the
    language do, so the three cannot contradict one another.

    ⛔ THE ACCURACY DOES NOT COME FROM HERE, and that is not an oversight:
    measured 2026-08-20 on a real record, ``location`` carries ``latitude``,
    ``longitude`` and ``time_zone`` and **not** ``accuracy_radius``. Declaring it
    is a separate decision and lives in the Profile: a position derived from an
    IP with GPS-grade accuracy would be incoherent by construction.

    Raises :class:`GeoTimezoneError` - the same class as the timezone, because it
    is the same failure - when the IP is missing or the record carries no
    coordinates. **No fallback is invented**: without a declaration the engine
    refuses, which is rule 7.
    """
    record = _geo_record(ip, mmdb_path)
    if not record:
        raise GeoTimezoneError(
            f"egress IP {ip} not present in the geoip database",
            kind="ip_not_in_db")
    loc = record.get("location") or {}
    lat, lon = loc.get("latitude"), loc.get("longitude")
    if lat is None or lon is None:
        raise GeoTimezoneError(
            f"no coordinates for egress IP {ip} in the geoip database",
            kind="no_coordinates_for_ip")
    return float(lat), float(lon)


def ip_to_timezone(ip: str, mmdb_path: Any) -> str:
    """Map ``ip`` to its IANA timezone using the offline mmdb.

    Reads the standard MaxMind ``location.time_zone`` field and validates it
    against the system tz database. Raises :class:`GeoTimezoneError` if the IP
    is absent from the DB or the zone is missing / not a valid IANA name.
    """
    record = _geo_record(ip, mmdb_path)
    if not record:
        raise GeoTimezoneError(
            f"egress IP {ip} not present in the geoip database",
            kind="ip_not_in_db")
    tz = (record.get("location") or {}).get("time_zone")
    if not tz:
        raise GeoTimezoneError(
            f"no timezone for egress IP {ip} in the geoip database",
            kind="no_timezone_for_ip")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise GeoTimezoneError(
            f"geoip returned an invalid IANA zone {tz!r} for {ip}: {exc}",
            kind="invalid_timezone") from exc
    return tz


def ip_to_country(ip: str, mmdb_path: Any) -> Optional[str]:
    """The ISO 3166 country of ``ip`` (MaxMind ``country.iso_code``), upper case,
    or None when the DB does not know the IP or the record has no code.

    Only the COUNTRY: which language a browser there reports is not a geo
    question but a Firefox one (which build people there install), and it is
    answered in one place, `_locale._COUNTRY_FIREFOX_BUILDS`.
    """
    record = _geo_record(ip, mmdb_path)
    cc = ((record.get("country") or {}).get("iso_code") or "") if record else ""
    return cc.upper() or None


class _Egress(NamedTuple):
    """Where a session comes from: the address and its country, together,
    because the language decision needs both (the country picks the builds,
    the address picks one of them)."""

    ip: str
    country: str


def _egress_country(egress_ip: Optional[str], proxy: Optional[Dict[str, str]],
                    *, may_discover: bool = True,
                    discovery_failure: Optional[BaseException] = None) -> Optional[_Egress]:
    """The egress address and country, for ``locale="auto"``; None when the
    egress address or its country cannot be known.

    PRIVATE, and only :func:`invisible_core._locale.decide_session_locale`
    calls it: the country is an INPUT to the decision, not a value any consumer
    may read. Until 36.x a tag took its place (the public
    `resolve_session_locale`), and every consumer that read the raw tag derived
    values the table then contradicted.

    Behind a proxy it reuses the already-discovered ``egress_ip`` (no extra
    round-trip); without a proxy it discovers the host's public IP when it was
    not handed one and ``may_discover`` allows it.

    Two things are NOT the same failure. No address (discovery failed, or there
    is nothing to discover from) and an address the database has no country for
    return None and say so on stderr; the decision then takes en-US, as a
    session with no country has no other language to declare. A geoip database
    that cannot be obtained or read RAISES :class:`GeoTimezoneError`
    (``geoip_unavailable``, ``geoip_unreadable``) with the remedy the timezone
    gives: the exit is known, so a language declared without the database would
    be a made-up one, next to a timezone that the same database decides.
    """
    try:
        # ⛔ WHAT THE CALLER ALREADY HAS IS REUSED: `prepare_session_geo` has
        # already paid this round trip and now carries the result even without a
        # proxy. Discovery happens only when there is nothing to reuse - the
        # language decided on its own (`decide_session_locale`), where nobody
        # has asked the network anything yet - and never a second time after
        # `prepare_session_geo` already failed to discover
        # (``may_discover=False``). Until 49.46.0 an explicit timezone was a
        # second such case: `prepare_session_geo` did not ask without a proxy.
        #
        # And discovery stays FORBIDDEN behind a proxy: if `egress_ip` is missing
        # there, discovery has failed, and falling back to the direct address
        # would derive the language from the HOME country while the timezone says
        # the proxy's. `en-US` is better than a contradiction between two fields.
        ip = egress_ip
        if ip is None and may_discover and not _proxy_is_set(proxy):
            found = measure_exit(None, ())
            if found.seen is None:
                raise found.seen_error
            ip = found.seen
    except Exception as exc:  # noqa: BLE001
        _warn_locale_fallback(proxy, f"{type(exc).__name__}: {exc}")
        return None
    if ip is None:
        why = (f"{type(discovery_failure).__name__}: {discovery_failure}"
               if discovery_failure is not None
               else "no egress IP was resolved")
        _warn_locale_fallback(proxy, why)
        return None
    # The address is known: from here on a failure is the DATABASE's, and it
    # refuses like the timezone (`_geoip_database`, `_geo_record`), never en-US.
    country = ip_to_country(ip, _geoip_database(ip, _proxy_is_set(proxy)))
    if country is None:
        _warn_locale_fallback(proxy, f"the geo DB has no country for {ip}")
        return None
    return _Egress(ip, country)


def _warn_locale_fallback(proxy: Optional[Dict[str, str]], why: str) -> None:
    """Say that the locale was NOT resolved, on stderr, every time.

    Only for a session with no country to declare a language from: no egress
    address, or an address the geoip database has no country for. A database
    that cannot be obtained or read is not this case: it refuses the launch
    (:func:`_egress_country`).

    The OUTCOME is en-US, and the timezone is resolved from the SAME egress IP,
    so with an explicit timezone this can pair a non-US timezone with a US
    language - recoverable by passing `locale=` explicitly. That is why the
    signal is loud and never silent.
    """
    import sys

    where = "behind a proxy" if _proxy_is_set(proxy) else "with no proxy"
    # The cause goes AFTER the sentence, indented, rather than inside a
    # parenthesis in the middle of it. `why` became multi-line on 2026-09-02 when
    # the egress failure started listing one line per endpoint, and spliced into
    # the middle it left the warning's own advice glued to the last endpoint line,
    # where neither a reader nor a log grep expects to find it.
    detail = "\n".join("    " + line for line in why.split("\n"))
    print(
        f"invisible-core: could not resolve the session locale {where}; "
        f"falling back to en-US. The timezone is still resolved from the egress "
        f"IP, so this session may pair a non-US timezone with a US language - "
        f"pass locale=\"xx-XX\" to set it explicitly.\n"
        f"{detail}",
        file=sys.stderr,
    )


class SessionGeo(NamedTuple):
    """Geo facts resolved once per session from a single measurement of its exit.

    ``timezone`` follows the precedence in the module docstring.

    ``exit`` is where this session really leaves from, measured once, with or without a proxy, on the road the session uses
    (:func:`measure_exit`, :class:`invisible_core._exit.Exit`): the timezone, the language and the position come from
    ``exit.seen``, the declared network from ``exit.v6`` and ``exit.prefix6``, the proxy's UDP declaration from
    ``exit.udp_verdict``. It has no default: a ``SessionGeo`` is a decision made on a measured exit.
    """

    timezone: str
    exit: Exit
    #: The DECLARED position of the session, the one the engine is told
    #: (``Browser.setGeolocationOverride {latitude, longitude, accuracy}``): the
    #: exit IP's point from the SAME geoip record the timezone and the language
    #: come from, moved by the session seed and given the accuracy of an
    #: IP-based fix (:mod:`invisible_core._geoposition`). ``None`` when there is
    #: nothing to declare it from (no seed, the exit could not be seen - it runs
    #: with or without a proxy - or the record has no point): in that case NO
    #: override is sent and nothing is invented.
    #:
    #: They have defaults because ``SessionGeo`` is built positionally with its
    #: first two arguments in several places across code and tests: adding them
    #: without defaults would have been a breaking change to an exported type.
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    #: The session language, decided from the SAME exit as the timezone, by
    #: the one decision (`invisible_core._locale.decide_session_locale`).
    #: :func:`prepare_session_geo` always fills it; a consumer reads it and
    #: passes it on (to the prefs, to the cookie builder) and never derives a
    #: language of its own. ``None`` only on a SessionGeo built by hand, which
    #: is why it has a default at all: the type is built positionally in
    #: tests, and a field without one would have broken every such call.
    locale: Optional["SessionLocale"] = None
    #: The accuracy of the declared position, in metres (see ``latitude``);
    #: ``None`` exactly when the position is.
    accuracy: Optional[float] = None

    def geolocation_override(self) -> "Optional[Dict[str, float]]":
        """The ``geolocation`` object of ``Browser.setGeolocationOverride``:
        exactly ``latitude``, ``longitude`` and ``accuracy`` (the command has no
        field for altitude, heading or speed), or ``None`` when nothing is
        declared."""
        if self.latitude is None or self.longitude is None or self.accuracy is None:
            return None
        return {"latitude": self.latitude, "longitude": self.longitude,
                "accuracy": self.accuracy}


def _geoip_database(ip: str, proxied: bool) -> Any:
    """The mmdb, or an error saying the DATABASE failed and not the network.

    The distinction this exists to make: acquiring the database and looking an
    address up in it are separate failures with separate remedies, and until
    2026-09-02 the acquisition sat inside the same expression as the lookup,
    under one blanket `except`. A failed download therefore reached the caller
    wearing the face of a proxy that would not answer, and the reflex it invited
    was to go and check the proxy, which was working.

    Both TIMEZONE resolvers and the language of ``locale="auto"``
    (:func:`_egress_country`) go through here rather than keeping a copy each.
    `_coordinate` in `prepare_session_geo` still acquires the database on its own
    line, and that is deliberate: coordinates are best-effort and swallow their
    own failure, so routing them through a helper that RAISES would turn a
    tolerated gap into a refused launch.

    `proxied` selects the advice, and is passed rather than recomputed: the
    caller has already decided it with `_proxy_is_set`, and deciding it twice is
    the duplication that rule 16 names.
    """
    try:
        return ensure_geoip_mmdb()
    except Exception as exc:  # noqa: BLE001
        found = (f"the egress IP is {ip}, so the network path is fine, but "
                 if proxied else f"the egress IP is {ip}, but ")
        raise GeoTimezoneError(
            f"{found}{_remedy('geoip_unavailable', proxied)}: {exc}",
            kind="geoip_unavailable") from exc


def prepare_session_geo(
    timezone: str, proxy: Optional[Dict[str, str]], locale: Optional[str] = "auto",
    *, seed: Optional[int] = None, udp_stun_servers: Optional[Sequence[str]] = None,
) -> SessionGeo:
    """Resolve the session timezone, the exit AND the language in ONE round-trip.

    The exit is measured once (:func:`measure_exit`) and ``exit.seen`` is reused for the timezone mapping (when
    ``timezone`` is ``""``/``"auto"``) and the
    language. Timezone precedence is the table in the module docstring; the address is best-effort
    (a failure to see it that the timezone path doesn't need won't
    break the launch - but if the timezone path *does* need it behind a proxy,
    that path still fails loudly: behind a proxy that opens no tunnel to the echoes, ``auto`` is refused with ``kind="proxy_rejected"``
    and a zone written goes on with the exit unmeasured). A direct session on a host with IPv6 and no IPv4
    is refused (:func:`refusal_of`), with or without an explicit zone.

    ``locale`` is what the caller asked for, a tag or "auto", and the returned
    ``SessionGeo.locale`` is the decision (`decide_session_locale`); "auto" needs
    the geoip database, with an explicit timezone too, and refuses without it
    (``geoip_unavailable``, ``geoip_unreadable``). It is
    decided HERE so that a consumer makes one call and gets the three facts
    that must agree with one another, instead of repeating an
    ``if locale == "auto"`` branch of its own: until 36.x every consumer did,
    five copies across four packages.

    ``seed`` is the session seed. The position is declared FROM it
    (:func:`invisible_core._geoposition.declared_position`): the exit city's
    point moved per seed, with the accuracy of an IP-based fix. Without a seed
    there is no machine to place, so NOTHING is declared (``latitude``,
    ``longitude`` and ``accuracy`` stay ``None``); the same when the exit has
    no point.

    ``udp_stun_servers`` is where a SOCKS5 proxy's UDP exit is measured from: a list of ``"ip:port"`` IPv4
    literals and ``"[ipv6]:port"`` IPv6 literals, ``None`` for the public defaults
    (:data:`invisible_core._udp_exit.DEFAULT_STUN_SERVERS`). A name or
    a bad port raises ``ValueError`` naming the parameter, with or without a proxy. The Python process measures with it, and the
    launch writes the same list to the pref the engine reads its servers from, ``stealthfox.network.exit_stun_servers``
    (``prefs.py``); the browser's environment, argv and pipe never carry it.

    ``SessionGeo.exit.udp_verdict`` is always FINAL: this call waits for the UDP exchange, which has no deadline of its own (it ends
    by an answer, a refusal, the control connection closing or the end of nICEr's schedule, 11.1 s:
    :mod:`invisible_core._udp_exit`), so what a page sees of the proxy never depends on the host's speed.
    """
    stun_servers = _udp_exit.stun_servers(udp_stun_servers)
    proxy_set = _proxy_is_set(proxy)

    # ⛔ ONE MEASUREMENT OF THE EXIT, WITH A PROXY OR WITHOUT ONE, reused by the zone, the language, the position, the declared
    # network and the proxy's UDP declaration. The session's geography is the EXIT's, and without a proxy the exit is the
    # host's public address, never its operating system (the owner's decision of 2026-10-17, 28-valori-dell-host.md A16).
    # What follows the measurement is :func:`session_geo_of`, the same function a context with a proxy of its own uses.
    exit = measure_exit(proxy if proxy_set else None, stun_servers)
    return session_geo_of(exit, timezone, proxy, locale, seed=seed)


def session_geo_of(
    exit: Exit, timezone: str, proxy: Optional[Dict[str, str]], locale: Optional[str] = "auto",
    *, seed: Optional[int] = None,
) -> SessionGeo:
    """Everything :func:`prepare_session_geo` decides AFTER it has measured the exit: the refusal of a host that cannot work
    (:func:`refusal_of`), the timezone, the position and the language, all from the ONE ``exit`` it is given. It asks the
    network nothing (the geoip database is the one file it may fetch): the launch measures the exit of the session, and a
    context with a proxy of its own measures the exit of THAT proxy, and both read it with this function, so a page sees
    the zone, the language and the position of the road it is behind, never those of another.

    ``timezone``, ``proxy``, ``locale`` and ``seed`` are what :func:`prepare_session_geo` documents. ``proxy`` is the proxy
    ``exit`` was measured through (``None``: the host's own road): it tells a failure which advice to give, and the language
    where it may not look. An explicit zone does not need the address, so a failure to see one is kept and the zone wins, a proxy
    that answered every echo without opening the tunnel (``kind="proxy_rejected"``) included; the ``"auto"`` branch raises with it
    (:class:`GeoTimezoneError`)."""
    tz = (timezone or "").strip()
    proxy_set = _proxy_is_set(proxy)
    refusal = refusal_of(exit, proxy_set)
    if refusal is not None:
        raise refusal  # a direct session with no IPv4: no route for the browser, not a geo gap an explicit zone covers
    egress_ip, egress_err = exit.seen, exit.seen_error

    # Timezone resolution - the precedence of the module docstring.
    def _coordinate(ip: "Optional[str]") -> "Optional[DeclaredPosition]":
        """Coordinates are BEST-EFFORT, the zone is not, and the gap is meant.

        A wrong timezone behind a proxy is the `tz_mismatch` trap and has to fail
        the launch. A MISSING position, on the other hand, is not a
        contradiction: it is a browser nobody has asked where it is yet, and the
        engine refuses it cleanly. Failing a launch over that would be more
        brittle without being more faithful.
        """
        if not ip or seed is None:
            return None
        try:
            base_lat, base_lon = ip_to_coordinates(ip, ensure_geoip_mmdb())
        except Exception:  # noqa: BLE001
            return None
        return position_to_declare(seed, base_lat, base_lon)

    if tz and tz.lower() != "auto":
        where = _coordinate(egress_ip)
        # The address was asked once above; the language reuses it and never
        # asks again. A missing address there is the en-US fallback it announces;
        # a geoip database that cannot be obtained or read refuses, as for "auto".
        return SessionGeo(tz, exit,  # explicit IANA wins
                          where.latitude if where else None,
                          where.longitude if where else None,
                          _decide(locale, egress_ip=egress_ip, proxy=proxy,
                                  may_discover=False, discovery_failure=egress_err),
                          where.accuracy if where else None)
    ip: Optional[str] = egress_ip
    try:
        if ip is None:  # the discovery above failed
            raise egress_err or GeoTimezoneError("egress IP discovery failed")
        where = _coordinate(ip)
        zone = ip_to_timezone(ip, _geoip_database(ip, proxy_set))
    except GeoTimezoneError:
        raise  # "auto" could not be honoured: see the module docstring
    except Exception as exc:  # noqa: BLE001
        raise GeoTimezoneError(f"the egress timezone could not be resolved: {exc}",
                               kind="geoip_unavailable") from exc
    return SessionGeo(zone, exit,
                      where.latitude if where else None,
                      where.longitude if where else None,
                      _decide(locale, egress_ip=ip, proxy=proxy, may_discover=False),
                      where.accuracy if where else None)
