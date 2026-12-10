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

import ipaddress
import re
import socket
import threading
import time
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple
from urllib.parse import quote, urlsplit
# At import, as in prefs.py: zoneinfo resolves its search path from the real
# platform the first time it is imported.
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

from . import _udp_exit
from ._exit import Exit, prefix6_of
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
        "the proxy answered but refused to open the tunnel - check the plan, the "
        "target, or an allowlist on the provider side",
        "something on this network refused to open the tunnel, so a transparent "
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
    # Raised for a road asked by literal behind an HTTP or HTTPS proxy (engine 74: the CONNECT names the address the browser resolved,
    # `StealthConnectTarget.cpp` of `d1ec171b4c`), when the proxy answers a 4xx other than 407 to the CONNECT of every address asked.
    # The name of the class does not start with `proxy_`: it is made by `_ask` from what `_classify` called `proxy_rejected`, and
    # it is the one class that says WHY the engine's tunnel cannot be made.
    "connect_address_refused": (
        "the proxy refuses a CONNECT to an IP address, and the engine sends the CONNECT to the address it resolved (DoH through "
        "the proxy), never to the name: use a proxy that accepts CONNECT to IP addresses",
        "something on this network refused a tunnel to an IP address, so a transparent proxy is intercepting the request"),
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

#: The class of a proxy that answered a 4xx (not the 407) to the CONNECT to an address (`_ask` makes it, `refusal_of` raises it).
_ADDRESS_REFUSED = "connect_address_refused"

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
# BY NAME, for a direct session only (the system resolves the name; the answer is the whole text, one address). `seen` is a
# DUAL-STACK echo: the address a site sees, whichever family the request took; it is asked only by a road whose `Road.asks_seen` is
# true (none today: a direct session derives `seen` from the two families below, `_seen_of`, and behind a proxy no echo is asked by
# name). `v4` is asked of echoes that have an A record and no AAAA, `v6` of echoes that have an AAAA record and no A, so the family of
# the answer is the question (verified 2026-12-10:
# api64.ipify.org and icanhazip.com have A and AAAA; api.ipify.org, ipv4.icanhazip.com and checkip.amazonaws.com an A only;
# api6.ipify.org and ipv6.icanhazip.com an AAAA only).
_NAME_ECHOES: "Dict[str, Tuple[str, ...]]" = {
    "seen": ("https://api64.ipify.org", "https://icanhazip.com"),
    "v4": ("https://api.ipify.org", "https://ipv4.icanhazip.com", "https://checkip.amazonaws.com"),
    "v6": ("https://api6.ipify.org", "https://ipv6.icanhazip.com"),
}
# BY LITERAL, behind every proxy (an address in the URL, so no name is resolved by anything on the way, and the proxy is sent an
# address: ``CONNECT 1.1.1.1:443`` and ``CONNECT [2606:4700:4700::1111]:443`` for an HTTP or HTTPS proxy, a destination of type 1
# or 4 for SOCKS): the answer is lines of ``key=value`` and the address is the ``ip=`` line, from an endpoint whose certificate is
# valid for the address. Two addresses of each family.
_LITERAL_ECHOES: "Dict[str, Tuple[str, ...]]" = {
    "v4": ("https://1.1.1.1/cdn-cgi/trace", "https://1.0.0.1/cdn-cgi/trace"),
    "v6": ("https://[2606:4700:4700::1111]/cdn-cgi/trace", "https://[2606:4700:4700::1001]/cdn-cgi/trace"),
}

#: How long a question may take, whatever the budget of the step: the IPv6 echo is the one that can hang (a path that drops IPv6
#: instead of refusing it), and nothing else waits for it but the launch. The budget of the IPv6 probe of the code before this one.
_IPV6_PROBE_BUDGET = 6.0
_QUESTION_BUDGET = {"v6": _IPV6_PROBE_BUDGET}

#: The question each address family is asked as, and the family each question's answer must be of (``seen`` is of either).
_FAMILY_QUESTION = {4: "v4", 6: "v6"}
_QUESTION_VERSION = {"v4": 4, "v6": 6}
#: The family of the socket a DIRECT request is made on: ``seen`` would be left to the system (a road that asks it directly), the
#: other two are bound to one family. Behind a proxy the family is the proxy's business and this is not read.
_SOCKET_FAMILY = {"seen": socket.AF_UNSPEC, "v4": socket.AF_INET, "v6": socket.AF_INET6}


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

    ORDER IS LOAD-BEARING in three places, and each is marked below. The general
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


def _proxies_for(endpoint: ProxyEndpoint, road: Road) -> Dict[str, str]:
    """The ``requests`` proxies mapping for ``endpoint``, with the scheme its road names (:data:`invisible_core._proxy.ROADS`).

    The scheme is the one that sends what the BROWSER sends: the plain SOCKS spellings hand the proxy the address of the
    destination (the spellings that resolve at the proxy would hand it a name, which the engine's session road does not do), and
    an HTTP or HTTPS proxy is given a URL whose host is an address, so ``requests`` writes ``CONNECT <address>:443``, as the
    engine's tunnel does (``netwerk/protocol/http/nsHttpConnection.cpp:2069`` of commit ``d1ec171b4c``). The endpoint is what :func:`invisible_core._proxy.parse_proxy` read, the one reader of
    what the caller wrote, so the measurement and the browser cannot disagree on the host, the port or the credentials.
    Credentials are URL-encoded."""
    host = f"[{endpoint.host}]" if ":" in endpoint.host else endpoint.host
    auth = f"{quote(endpoint.username, safe='')}:{quote(endpoint.password, safe='')}@" if endpoint.username else ""
    url = f"{road.scheme}://{auth}{host}:{endpoint.port}"
    return {"http": url, "https": url}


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


class _BoundAdapter(requests.adapters.HTTPAdapter):
    """An adapter whose pool opens every socket bound to ``source_address``.

    ``source_address`` reaches ``create_connection`` for plain and for TLS
    connections alike: urllib3 hands the pool's connection keywords to both."""

    def __init__(self, source_address: "tuple[str, int]", **kwargs: Any) -> None:
        # Before the base class: its __init__ builds the pool manager, which
        # asks for this.
        self._source_address = source_address
        super().__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        pool_kwargs["source_address"] = self._source_address
        super().init_poolmanager(connections, maxsize, block, **pool_kwargs)


def _http_get(url: str, proxies: Optional[Dict[str, str]] = None,
              timeout: Any = None, family: int = socket.AF_INET):
    """One GET of an echo endpoint. THE seam to the network of this module.

    Through a proxy the address family is the proxy's business and the request is
    a plain ``requests.get``; so it is direct with no family asked (``AF_UNSPEC``:
    the system chooses, as it does for a browser). Direct and bound to a family, it
    is made by a private session bound to ``family``, which keeps the choice off
    every global."""
    if proxies or family == socket.AF_UNSPEC:
        return requests.get(url, proxies=proxies, timeout=timeout)
    source = _V6_SOURCE if family == socket.AF_INET6 else _V4_SOURCE
    with requests.Session() as session:
        adapter = _BoundAdapter(source)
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
) -> Exit:
    """The exit of a session as ONE fact (:class:`invisible_core._exit.Exit`), measured once, on the road the session uses.

    One round, nothing kept: the echoes for ``seen``, ``v4`` and ``v6`` run side by side on threads, and the UDP exchange
    through the relay of a SOCKS5 proxy runs beside them (:mod:`invisible_core._udp_exit`; ``stun_servers`` are the servers it
    asks, as :func:`invisible_core._udp_exit.stun_servers` returns them, and a road with no relay ignores them). NO SERVER, NO
    EXCHANGE: ``stun_servers=()`` opens no UDP exchange at all (no UDP ASSOCIATE reaches the proxy) and ``Exit.udp`` is ``None``;
    the addresses are measured as always. It is what a caller that only compares addresses asks for (the periodic check of a
    session, which has no use for the verdict of the relay). Which echoes are
    asked, how, and through what, is the table of roads (:data:`invisible_core._proxy.ROADS`), read by the same code for every session:

    * ``v4`` and ``v6`` are asked BY NAME when the name is resolved where the request goes: the system, for a direct session. A
      name-only echo of one family (an A record only, or an AAAA record only) makes the family of the answer the question. ``seen`` is
      asked of a dual-stack echo, by name, only by a road whose ``asks_seen`` is true (none today); a direct session derives it like the
      roads behind a proxy do (:func:`_seen_of`: IPv6 when the exit has it).
    * They are asked BY LITERAL, through the proxy, when the browser resolves the name itself and the proxy only ever sees an
      address: every proxy. For SOCKS the engine's proxy info does not ask the proxy to resolve, so the name is resolved by the
      browser's DoH through the proxy and the proxy gets an IPv4 or IPv6 address; for HTTP and HTTPS, from engine 74, the CONNECT
      names the address the browser resolved the same way (``netwerk/protocol/http/StealthConnectTarget.cpp`` of commit
      ``d1ec171b4c``), so the proxy is sent ``CONNECT 1.1.1.1:443`` and ``CONNECT [2606:4700:4700::1111]:443``. Only the families the
      road carries are asked, and ``seen`` is not asked at all: it is derived (:func:`_seen_of`).
    * A proxy that answers a 4xx other than 407 to the CONNECT of every address asked, so that no echo answers, is a proxy the
      engine's tunnel cannot use: the measurement keeps it as ``Exit.seen_error`` of kind ``connect_address_refused``, and
      :func:`refusal_of` makes the launch refuse it. A proxy that refuses only one family leaves that family absent (``v4`` or
      ``v6`` is ``None``), as the browser would see it. Nothing falls back to a name.

    So the questions of a session are: direct, ``v4`` and ``v6`` by name; HTTP, HTTPS and SOCKS5, ``v4`` and ``v6`` by literal;
    SOCKS4, ``v4`` by literal. ``seen`` is derived on every road.

    ``timeout`` bounds ONE request; ``budget`` bounds the whole step, for each question: the remaining budget is handed to
    each request in turn, so a slow first endpoint shortens the second and the step ends within ``budget`` however many
    endpoints the lists grow to. The IPv6 question has less: its deadline is ``min(budget, _IPV6_PROBE_BUDGET)`` (6 s), the other
    questions keep the whole ``budget``. THE WORST CASE, by construction: the questions run in parallel, so with IPv6 broken the way
    that hangs (a black hole: the path drops the packets and nothing answers) the launch is made longer by at most
    ``_IPV6_PROBE_BUDGET``, and by nothing else; with no IPv6 (the connect fails at once) or with IPv6 that works it costs
    nothing. The UDP exchange has its own end and is waited for after.

    NOTHING IS KEPT: every launch asks again, so what the exit costs is seen on each one. WITHOUT A PROXY, launches that ask at
    the SAME MOMENT wait for the one measurement in flight instead of making their own; the flight ends with the measurement
    and holds no answer after it. WITH A PROXY nothing is shared: a rotating proxy answers with a different exit for every
    connection, so each call is its own measurement, and they run side by side.

    It does not raise for a failed measurement: ``Exit.seen`` is ``None`` and ``Exit.seen_error`` is the
    :class:`GeoTimezoneError` that names the cause, one attempt per endpoint, for the caller that needs an address."""
    if _proxy_is_set(proxy):
        return _measure_exit(proxy, stun_servers, timeout, budget)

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
        flight.exit = _measure_exit(None, stun_servers, timeout, budget)
    except BaseException as exc:
        flight.error = exc
        raise
    finally:
        with _egress_lock:
            _egress_flight = None
        flight.done.set()
    return flight.exit


def _seen_of(v4: Optional[str], v6: Optional[str]) -> Optional[str]:
    """The address a dual-stack site sees, for a road that does not ask a dual-stack echo (a direct session and every road behind a
    proxy): the IPv6 address when there is one, else the IPv4 one. BEHIND A PROXY the browser names the FIRST address of the DoH answer
    to the proxy, and the answer has the AAAA addresses first. Paths and lines are those of Firefox 159 as the engine 74 carries it
    (commit ``d1ec171b4c``, under ``netwerk/``), read with ``git show``, never of a working tree:

    * The browser resolves the name itself (DoH through the proxy) and the answers are merged with the AAAA addresses FIRST:
      ``dns/TRRQuery.cpp:19-37`` (``merge_rrset``) and ``:260-268`` (the A and the AAAA are merged for ``AF_UNSPEC``).
    * Nothing reorders them by default. ``network.dns.preferIPv6`` is false
      (``modules/libpref/init/StaticPrefList.yaml:17149-17152``) and ``dns/nsHostResolver.cpp:383`` and ``:1629`` sort only when it
      is true (and then put IPv6 first, which is the same order).
    * The proxy is sent that first address and no other. For HTTP and HTTPS the lookup is the engine's
      (``protocol/http/StealthConnectTarget.cpp:127-158``, ``OnLookupComplete``): ``GetNextAddrAsString`` at ``:136`` takes the first
      address of the record and the CONNECT of the three tunnels names it (``nsHttpConnection.cpp:2069``, ``Http2StreamTunnel.cpp:312``,
      ``Http3StreamTunnel.cpp:588``); a refused tunnel does not try the next address. For SOCKS the socket transport takes the first
      address of the record, ``base/nsSocketTransport2.cpp:2166`` (``GetNextAddr``).
    * Happy Eyeballs is off behind a proxy (``protocol/http/nsHttpChannel.cpp:8362-8364``: ``if (mProxyInfo) return false``). The
      connection that races two families (``protocol/http/DnsAndConnectSocket.cpp:166-186``; the backup transport starts after
      ``network.http.connection-retry-timeout`` = 250 ms, ``modules/libpref/init/all.js:1197``, ``DnsAndConnectSocket.cpp:309-310``,
      and asks IPv4 only because ``network.http.fast-fallback-to-IPv4`` is true, ``all.js:1229``, ``DnsAndConnectSocket.cpp:225-228``)
      is the one to the proxy, whose address is not the exit's.

    FOR AN EXIT WITH NO IPv6 the lookup asks only A: the declared network says whether the context's exit has IPv6
    (``netwerk/base/StealthExitFamily.cpp:39-64``, ``StealthExitHasIPv6`` and ``StealthContextHasIPv6``) and the hook of every lookup
    turns the family of a standard lookup into IPv4 when it has not (``netwerk/dns/StealthSessionResolver.cpp:134-156``,
    ``StealthLookupFamily`` and ``StealthApplySessionFlags``, called from ``netwerk/dns/nsHostResolver.cpp:453`` and ``:894``; commit
    ``8f889933d8``). No AAAA is asked, and that is the exit whose ``v6`` is ``None`` here. There is no pref for it: ``network.dns.disableIPv6``
    is not written, and the engine no longer derives it.

    A DIRECT SESSION connects in the same order, by another path. The system resolver answers (DoH is off without a proxy, decision
    core-19) and Happy Eyeballs v3 starts from ``DualStackPreferV6``: it moves to IPv4 only when ``NetworkConnectivityService`` has
    seen IPv6 ``NOT_AVAILABLE`` and IPv4 ``OK`` (``protocol/http/HappyEyeballsConnectionAttempt.cpp:167-192``). Without Happy Eyeballs
    the connection is ``protocol/http/DnsAndConnectSocket.cpp:166-186``: the primary transport takes the FIRST address of the
    system resolver, in the order of RFC 6724 (IPv6 first on a host that has a global IPv6 address), and the backup transport
    asks IPv4 only after 250 ms (``all.js:1197`` and ``:1229``, ``DnsAndConnectSocket.cpp:225-228`` and ``:309-310``,
    ``base/nsSocketTransport2.cpp:2166``). An IPv6-only echo that answers therefore says "the IPv6 connectivity works", which is what
    makes the browser connect over IPv6. (The paths and lines of this paragraph are those of the commit ``b5d7c1af40`` of the engine,
    read with ``git show``, not of a working tree.)

    THE LIMIT, which this rule does not hide, is the one of the SOCKS roads and of a direct session: the transport of a SOCKS proxy that
    takes more than 250 ms to connect over IPv6 (or a direct IPv6 slower than that) can let the IPv4 backup win, and the site then sees the
    IPv4 address while ``seen`` says the IPv6 one. A cell of the laboratory compares what the proxy receives (the ATYP of the
    destination) with ``seen``. An HTTP or HTTPS proxy has no such limit: its CONNECT is made once, to the first address."""
    return v6 or v4


def _question_urls(road: Road) -> "Dict[str, Tuple[Tuple[str, ...], bool]]":
    """The echoes the road asks: ``{question: (urls, by_literal)}`` (see :data:`invisible_core._proxy.ROADS`). The dual-stack echo
    (``seen``) is asked only by a road whose ``asks_seen`` is true; any other derives ``seen`` (:func:`_seen_of`)."""
    if road.by_name:
        return {key: (urls, False) for key, urls in _NAME_ECHOES.items() if key != "seen" or road.asks_seen}
    return {_FAMILY_QUESTION[family]: (_LITERAL_ECHOES[_FAMILY_QUESTION[family]], True) for family in road.literal_families}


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


def _connect_refusal(exc: BaseException, url: str) -> Optional[str]:
    """What the proxy said, when ``exc`` is the proxy answering a 4xx OTHER THAN 407 to the CONNECT of an echo asked by literal
    (``proxy answered 403 to CONNECT 1.1.1.1:443``), else ``None``. A 407 never gets here (it is ``proxy_auth``, the credentials) and a 5xx
    is the proxy failing: neither says that the proxy will not tunnel to an address."""
    status = _TUNNEL_STATUS.search(f"{type(exc).__name__}: {exc}")
    if status is None or not 400 <= int(status.group(1)) < 500:
        return None
    target = urlsplit(url)      # the netloc keeps the brackets of an IPv6 literal, as the CONNECT writes it
    return f"proxy answered {status.group(1)} to CONNECT {target.netloc if target.port else target.netloc + ':443'}"


def _ask(question: str, urls: "Tuple[str, ...]", by_literal: bool, proxies: "Optional[Dict[str, str]]",
         proxy: Optional[Dict[str, str]], timeout: float, budget: float) -> "Tuple[Optional[str], List[_Attempt]]":
    """One question of the exit (``seen``, ``v4`` or ``v6``): the echoes in turn until one answers with an address of the
    family the question is about. ``(address or None, the attempts that failed)``."""
    attempts: "List[_Attempt]" = []
    deadline = time.monotonic() + budget
    for url in urls:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        started = time.monotonic()
        try:
            # A PAIR, not a scalar. `requests` applies a scalar timeout to the CONNECT phase and then again to the READ
            # phase, so `timeout=10` can spend twenty seconds in a single call and blow a budget of fifteen on its own
            # (measured 2026-08-10 with a proxy that had stopped routing: `20.1s` against `budget=15` and "1 of 3
            # endpoints"). Half per phase guarantees that ONE call cannot exceed what is left, so the loop really does
            # reach the second and third endpoint when the first goes quiet.
            slice_ = min(timeout, remaining)
            # The family of the socket is told only to a request the host makes itself and bound to one family.
            bound = {} if proxies or _SOCKET_FAMILY[question] == socket.AF_UNSPEC else {"family": _SOCKET_FAMILY[question]}
            resp = _http_get(url, proxies=proxies, timeout=(slice_ / 2, slice_ / 2), **bound)
            resp.raise_for_status()
            parsed = ipaddress.ip_address(_echo_address(resp.text, by_literal))   # raises ValueError if not an IP
            wanted = _QUESTION_VERSION.get(question)
            if wanted is not None and parsed.version != wanted:
                raise ValueError(f"the reply is an IPv{parsed.version} address, and this echo is asked for IPv{wanted}")
        except Exception as exc:  # noqa: BLE001 - try the next endpoint
            kind, detail = _classify(exc)
            # Behind a proxy a literal is asked so that the proxy is sent an address, as the engine's tunnel sends it: a proxy
            # that answers a 4xx to that CONNECT does not accept an address, which is not the failure `proxy_rejected` says.
            refusal = _connect_refusal(exc, url) if by_literal and proxies and kind == "proxy_rejected" else None
            if refusal is not None:
                kind, detail = _ADDRESS_REFUSED, refusal
            attempts.append(_Attempt(url, time.monotonic() - started, kind, _without_credentials(detail, proxy)))
            continue

        if any(parsed in net for net in _NOT_ROUTABLE):
            # A well-formed answer that cannot be an egress IP. Recorded as a failed attempt rather than returned, because
            # until 2026-09-02 it WAS returned: a proxy that had stopped routing answered `10.x.x.x` here, sailed through,
            # and failed two steps later as "not present in the geoip database" - which blames the database for a proxy
            # that was not proxying.
            attempts.append(_Attempt(url, time.monotonic() - started, "not_routing",
                                     f"{parsed} is not a routable public address"))
            continue
        if question == "v6":
            try:
                prefix6_of(str(parsed))
            except ValueError:
                # An IPv6 address the engine would refuse as the network of a home (Teredo, 6to4, documentation): not an
                # IPv6 exit, for the declaration it would have to feed.
                attempts.append(_Attempt(url, time.monotonic() - started, "not_routing",
                                         f"{parsed} is not a global unicast address a home could have"))
                continue
        return str(parsed), attempts
    return None, attempts


def _measure_exit(proxy: Optional[Dict[str, str]], stun_servers: Sequence[Any], timeout: float, budget: float) -> Exit:
    """One round of :func:`measure_exit`; see there."""
    started = time.monotonic()
    try:
        endpoint = parse_proxy(proxy) if _proxy_is_set(proxy) else None
    except ValueError as exc:
        # The one reader of a proxy refuses it: nothing can be asked through it.
        return Exit(None, None, None, None, exc)
    road = road_of(endpoint)
    proxies = _proxies_for(endpoint, road) if endpoint is not None else None
    # The UDP exchange runs beside the echoes, through the same proxy: the two are independent until they are compared, so
    # a launch pays the longer of the two and not their sum. A road with no relay starts none.
    pending = _udp_exit.start_measurement(proxy, stun_servers) if road.udp_relay and len(stun_servers) else None

    questions = _question_urls(road)
    answers: "Dict[str, Tuple[Optional[str], List[_Attempt]]]" = {}

    def run(question: str) -> None:
        urls, by_literal = questions[question]
        answers[question] = _ask(question, urls, by_literal, proxies, proxy, timeout,
                                 min(budget, _QUESTION_BUDGET.get(question, budget)))

    threads = [threading.Thread(target=run, args=(question,), name=f"invisible-exit-{question}", daemon=True)
               for question in questions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    v4 = answers.get("v4", (None, []))[0]
    v6 = answers.get("v6", (None, []))[0]
    # `seen` is asked of a dual-stack echo on a road whose `asks_seen` is true (none today) and is None when that echo fails; on any
    # other road it is derived from the two families.
    seen = answers["seen"][0] if "seen" in answers else _seen_of(v4, v6)
    udp = None   # a road with no relay, or no server asked: no exchange was made
    if pending is not None:
        pending.exit_is(v4, v6)
        udp = pending.probe()
    error = None
    if seen is None:
        # The attempts of the questions that would have said `seen`: its own echo, or the two families of a road that derives it.
        said = ("seen",) if "seen" in questions else tuple(questions)
        attempts = [attempt for question in said for attempt in answers[question][1]]
        total = sum(len(questions[question][0]) for question in said)
        if endpoint is not None and all(answers[question][1] and all(a.kind == _ADDRESS_REFUSED for a in answers[question][1])
                                        for question in said):
            # Every family asked was refused a tunnel to an address: nothing falls back to a name, the launch says why.
            error = _address_refused(endpoint, proxy, attempts)
        else:
            error = _unseen(attempts, total, proxy, endpoint is not None, budget, time.monotonic() - started)
    return Exit(seen, v4, v6, udp, error, tuple(answers.get("v4", (None, []))[1]))


def _address_refused(endpoint: ProxyEndpoint, proxy: Optional[Dict[str, str]], attempts: "List[_Attempt]") -> GeoTimezoneError:
    """The error of a proxy that refused the CONNECT to an address, for every family asked (``kind="connect_address_refused"``):
    the proxy (as ``type://host:port``, never its credentials), what it answered to which address, why that matters, and what to do."""
    host = f"[{endpoint.host}]" if ":" in endpoint.host else endpoint.host
    lines = [
        f"the proxy {endpoint.type}://{host}:{endpoint.port} refuses a CONNECT to an IP address ({attempts[0].detail})",
        "why: the engine resolves the name of a site by DoH through the proxy and sends the CONNECT to that address, never to the "
        "name, so a browser behind this proxy cannot connect to any site",
        f"what to do: {_remedy(_ADDRESS_REFUSED, True)}",
    ]
    lines.extend(a.line() for a in attempts)
    message = "\n".join(lines)
    return GeoTimezoneError(_without_credentials(message, proxy), kind="connect_address_refused", attempts=tuple(attempts))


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
    """The refusal a launch makes of this exit, or ``None``. Two shapes, which a launch and a context with a proxy of its own both
    raise, whatever zone was asked for (an explicit zone does not save a browser that cannot connect):

    * a direct session whose exit has ``v6`` and no ``v4`` (``kind="ipv6_only_no_proxy"``);
    * a session behind a proxy that refused the CONNECT to an address for every family asked (``kind="connect_address_refused"``,
      kept by the measurement as ``exit.seen_error``): from engine 74 the CONNECT names the address the browser resolved, so such a
      proxy cannot carry the session, and nothing is asked again by name.

    The message names the IPv4 echoes of THIS measurement that failed (``exit.v4_failed``: URL, class and reason of each, as
    :meth:`_Attempt.line` writes them); nothing is asked again."""
    if proxied:
        error = exit.seen_error
        return error if isinstance(error, GeoTimezoneError) and error.kind == _ADDRESS_REFUSED else None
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
    country cannot be known.

    PRIVATE, and only :func:`invisible_core._locale.decide_session_locale`
    calls it: the country is an INPUT to the decision, not a value any consumer
    may read. Until 36.x a tag took its place (the public
    `resolve_session_locale`), and every consumer that read the raw tag derived
    values the table then contradicted.

    Behind a proxy it reuses the already-discovered ``egress_ip`` (no extra
    round-trip); without a proxy it discovers the host's public IP when it was
    not handed one and ``may_discover`` allows it. On any failure it returns
    None and says so on stderr; the decision then takes en-US (never breaks
    launch - locale is cosmetic, unlike timezone which traps a foreign-proxy
    mismatch).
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
        if ip is None:
            why = (f"{type(discovery_failure).__name__}: {discovery_failure}"
                   if discovery_failure is not None
                   else "no egress IP was resolved")
            _warn_locale_fallback(proxy, why)
            return None
        country = ip_to_country(ip, ensure_geoip_mmdb())
        if country is None:
            _warn_locale_fallback(proxy, f"the geo DB has no country for {ip}")
            return None
        return _Egress(ip, country)
    except Exception as exc:  # noqa: BLE001
        _warn_locale_fallback(proxy, f"{type(exc).__name__}: {exc}")
        return None


def _warn_locale_fallback(proxy: Optional[Dict[str, str]], why: str) -> None:
    """Say that the locale was NOT resolved, on stderr, every time.

    This used to be two bare returns. The docstring called locale "cosmetic",
    and for a lone session it nearly is - but the timezone is resolved from the
    SAME egress IP and does not fall back, so a failure here produces a session
    whose timezone says one country and whose language says the United States.
    That pairing is a cross-field inconsistency of exactly the kind the
    timezone trap exists to prevent, and it was reaching users with no signal
    at all.

    The OUTCOME is deliberately unchanged: raising here would break launches
    that work today, on a field that is recoverable by passing `locale=`
    explicitly. What changes is that it stops being invisible - an absent
    signal must be loud, never silent.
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

    Both TIMEZONE resolvers go through here rather than keeping a copy each.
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
    that path still fails loudly). A direct session on a host with IPv6 and no IPv4
    is refused (:func:`refusal_of`), with or without an explicit zone.

    ``locale`` is what the caller asked for, a tag or "auto", and the returned
    ``SessionGeo.locale`` is the decision (`decide_session_locale`). It is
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
    where it may not look. An explicit zone does not need the address, so a failure to see one is kept and the zone wins; the
    ``"auto"`` branch raises with it (:class:`GeoTimezoneError`)."""
    tz = (timezone or "").strip()
    proxy_set = _proxy_is_set(proxy)
    refusal = refusal_of(exit, proxy_set)
    if refusal is not None:
        raise refusal  # no route for the browser: not a geo gap an explicit zone covers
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
        # asks again, and a failure there is the en-US fallback it announces.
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
