"""Proxy translation: ONE reading of the endpoint, ONE road to the engine.

⛔ THERE USED TO BE THREE ROADS FOR ONE FACT - where does this session's
traffic go - and the scheme picked between them. SOCKS was routed by writing
``network.proxy.*``; HTTP/HTTPS was handed back for the Playwright driver to
route per channel; HTTP/HTTPS without a driver got different prefs and a
refusal whenever credentials were present. When the Node driver was removed the
middle road stopped existing, and ``proxy=`` with an ``http`` scheme was
accepted and dropped: the page resolved its own DNS and went out on the host
address while the timezone, the locale and the WebRTC candidate had all been
resolved THROUGH the proxy. Announcing one country and connecting from another
is the exact signal this package exists to avoid, manufactured by the package.

Reported from outside on 2026-08-30, and the report is what settled the design:
adding the missing call would have left two roads, which is the shape that
produced the defect. So the other roads are DELETED, not fixed.

**The one road is the engine's ``Browser.setBrowserProxy``.** It has always been
there, it carries credentials, and it covers ``http``, ``https``, ``socks`` and
``socks4`` alike - so the scheme decides nothing any more. ``parse_proxy`` reads
the endpoint once; whoever holds the protocol connection sends the command. A
caller with no connection is not given a second road: ``build_launch_plan``
refuses a proxy and names the wrapper.

What stays here is what was never routing: the prefs that close the channels a
proxied session can still leak through.
"""
from __future__ import annotations

from typing import Any, Dict, NamedTuple, Optional, Tuple
from urllib.parse import unquote


#: What a caller may write on the left, the four names the engine's
#: ``setBrowserProxy`` declares on the right. ``socks5`` is what everybody
#: writes and is NOT one of them.
_PROXY_TYPES = {"http": "http", "https": "https",
                "socks": "socks", "socks5": "socks", "socks4": "socks4"}

#: What the `udp` field of the proxy declaration may say (`_udp_exit` measures it).
UDP_EXIT_VALUES = ("coherent", "no", "unmeasured")

#: The port Playwright documents as the default for each scheme.
_DEFAULT_PORT = {"http": 80, "https": 443, "socks": 1080, "socks4": 1080}


class Road(NamedTuple):
    """What a session's road to the internet is, for the one question the measurement asks of it: how is an echo asked."""

    #: Who resolves the name of an echo: where the request goes. True only for a direct session (the system resolves it, and the
    #: echoes are asked BY NAME). False behind any proxy: the browser resolves the name itself (DoH through the proxy) and the
    #: proxy only ever gets an address, the destination of a SOCKS request or the target of an HTTP CONNECT, so the echoes are asked
    #: BY LITERAL.
    by_name: bool
    #: The address families the road carries to a literal (``4``, ``6``). Empty for a road asked by name.
    literal_families: "Tuple[int, ...]"
    #: The scheme ``requests`` is given for the proxy, so that it sends what the browser sends: a literal stays a literal (a
    #: SOCKS5 destination of type 1 or 4, never a name of type 3; ``socks5h`` and ``socks4a`` would send the name; an HTTP or HTTPS
    #: proxy gets ``CONNECT <address>:443``, as the engine's tunnel writes it).
    scheme: Optional[str]
    #: Whether the road carries UDP through a relay of the proxy (SOCKS5 UDP ASSOCIATE), so whether its UDP exit is measured
    #: (:mod:`invisible_core._udp_exit`) and declared with the proxy (``as_engine_command``). True only for SOCKS5: SOCKS4 has no
    #: UDP, HTTP and HTTPS carry no datagram, and a direct session has no proxy to ask.
    udp_relay: bool
    #: Whether the road asks a DUAL-STACK echo, by name, for ``seen`` (the address a site sees). Only a road asked by name can, and
    #: only where the PROXY picks the family of a request by name: no road does today (HTTP and HTTPS name the address in the CONNECT
    #: since the engine 74, so they are asked by literal like SOCKS). On every road ``seen`` is derived from the two families
    #: (``_geo._seen_of``: IPv6 when the exit has it), as the browser would connect.
    asks_seen: bool


# ⛔ THE ROADS ARE DATA, NOT CASES. One row per kind of session, read by one function (:func:`road_of`), and no line of the
# measurement compares a scheme: a new kind of proxy is a new row, and whether a road has a UDP relay is a column of it
# (``udp_relay``), never a comparison of its type. The sources are in the engine (citations are of commits read with ``git show``,
# never of a working tree):
#
# * Behind any proxy the browser resolves the name itself, by DoH through the proxy. The proxy info Juggler builds for a session
#   carries only the UDP flag (``automation/juggler/src/juggler/SessionRoute.js:140`` of the series main: ``udpFlagFor(proxy)``),
#   never ``TRANSPARENT_PROXY_RESOLVES_HOST``; the test of the series is
#   ``network/doh/src/juggler/tests/proxy_info_leaves_name_resolution_to_the_browser.test.mjs``.
# * SOCKS: the socket transport sends the address of the lookup (ATYP 1 or 4).
# * HTTP and HTTPS (engine 74, commit ``d1ec171b4c``): the tunnel names the address the browser resolved, not the name. A
#   transaction to a name waits for its own lookup (``netwerk/protocol/http/StealthConnectTarget.cpp:221-248``, from
#   ``nsHttpConnectionMgr.cpp:2022``), the answer is the FIRST address of the record (``StealthConnectTarget.cpp:136``,
#   ``GetNextAddrAsString``; the others are not tried), and the three places that write the origin of a CONNECT write it from there:
#   HTTP/1.1 ``nsHttpConnection.cpp:2069`` (``MakeConnectString``), the HTTP/2 tunnel ``Http2StreamTunnel.cpp:312`` and the HTTP/3 one
#   ``Http3StreamTunnel.cpp:588``. An IPv6 address is an authority between brackets (``StealthConnectTarget.cpp:57-68``). An origin
#   that already is a literal needs no lookup (``StealthConnectTarget.cpp:37-40``): the CONNECT carries it as it is.
#
#   session        who resolves the name                          how the core asks the echoes
#   direct         the system                                     by NAME, a socket of the host; `seen` DERIVED, no dual-stack echo
#   http, https    the browser (DoH through the proxy), then      by LITERAL, through ``http://`` or ``https://`` (the proxy gets
#                  a literal in the CONNECT                       ``CONNECT 1.1.1.1:443`` and ``CONNECT [2606:4700:4700::1111]:443``;
#                                                                 no name reaches the proxy or the resolver of the host)
#   socks (v5)     the browser (DoH through the proxy), then a    by LITERAL, through ``socks5://`` (PySocks sends an address of
#                  literal, ATYP 1 or 4                           type 1 or 4; no name passes the host's resolver)
#   socks4         the browser, then an IPv4 literal only (the    by LITERAL IPv4, through ``socks4://`` (never 4a, which sends
#                  protocol has no IPv6)                          a name), and no IPv6 literal at all
#
# And only a road whose ``udp_relay`` is true (socks v5: UDP ASSOCIATE) has its UDP exit measured and declared with the proxy, and only
# a road whose ``asks_seen`` is true would ask a dual-stack echo for the address a site sees (none does: every road derives ``seen``).
ROADS: "Dict[Optional[str], Road]" = {
    None: Road(by_name=True, literal_families=(), scheme=None, udp_relay=False, asks_seen=False),
    "http": Road(by_name=False, literal_families=(4, 6), scheme="http", udp_relay=False, asks_seen=False),
    "https": Road(by_name=False, literal_families=(4, 6), scheme="https", udp_relay=False, asks_seen=False),
    "socks": Road(by_name=False, literal_families=(4, 6), scheme="socks5", udp_relay=True, asks_seen=False),
    "socks4": Road(by_name=False, literal_families=(4,), scheme="socks4", udp_relay=False, asks_seen=False),
}


def road_of(endpoint: Optional[ProxyEndpoint]) -> Road:
    """The road of a session: a lookup of its proxy type (``None``: no proxy) in :data:`ROADS`."""
    return ROADS[endpoint.type if endpoint is not None else None]


class ProxyEndpoint(NamedTuple):
    """One proxy, in the terms the engine uses. ``type`` is one of the four."""

    type: str
    host: str
    port: int
    username: str
    password: str
    bypass: tuple
    #: The measured UDP exit of a SOCKS5 proxy: ``coherent``, ``no`` or ``unmeasured``. ``parse_proxy`` NEVER sets it
    #: (a ``udp`` key in what the caller wrote is not read, whatever road it came by): only `_udp_exit` does, from its
    #: measurement, with ``_replace``. None means nothing was measured, and the command then has no field.
    udp: Optional[str] = None

    @property
    def has_credentials(self) -> bool:
        return bool(self.username or self.password)

    def as_engine_command(self) -> Dict[str, Any]:
        """The params of ``Browser.setBrowserProxy`` / ``setContextProxy``.

        Credentials are OMITTED rather than sent empty: the engine declares
        them Optional, and an empty string is a value, not an absence.
        """
        params: Dict[str, Any] = {"type": self.type, "host": self.host,
                                  "port": self.port, "bypass": list(self.bypass)}
        if self.username:
            params["username"] = self.username
        if self.password:
            params["password"] = self.password
        # The measured UDP exit travels WITH the proxy, for a road that has a UDP relay only (SOCKS5); absent means `no` to the engine.
        if self.udp is not None and road_of(self).udp_relay:
            params["udp"] = self.udp
        return params


def parse_proxy(proxy: Optional[Dict[str, Any]]) -> Optional[ProxyEndpoint]:
    """The ONE place that reads what the caller wrote. Raises, never guesses.

    ``None`` means "no proxy was asked for", which is the only case a caller may
    treat as "carry on". Anything present and unreadable RAISES, because the
    caller cannot otherwise tell that apart from a proxy that was silently
    dropped - and a dropped proxy has to stop the launch.
    """
    if not proxy:
        return None
    server = str(proxy.get("server") or "").strip()
    if not server or server.lower() == "direct://":
        return None

    rest = server
    scheme = "http"                     # Playwright's default for a bare host
    if "://" in rest:
        scheme, rest = rest.split("://", 1)
        scheme = scheme.lower()
    if scheme not in _PROXY_TYPES:
        raise ValueError(
            "proxy server %r uses scheme %r, which the engine cannot express. "
            "It takes one of: %s"
            % (server, scheme, ", ".join(sorted(_PROXY_TYPES))))
    kind = _PROXY_TYPES[scheme]

    rest = rest.split("/", 1)[0]
    # Credentials in the URL (`http://user:pass@host:port`), percent-decoded
    # as a URL's userinfo is. They were read as part of the host, the colon of
    # `user:pass` taken for the port's. Given in the URL and in the fields
    # too, they are refused: which pair the caller meant is a guess.
    username = str(proxy.get("username") or "")
    password = str(proxy.get("password") or "")
    if "@" in rest:
        userinfo, _, rest = rest.rpartition("@")
        if username or password:
            raise ValueError(
                "proxy server %r carries credentials and so do the username "
                "and password fields: give them in one place" % server)
        user_text, _, password_text = userinfo.partition(":")
        username, password = unquote(user_text), unquote(password_text)
    if rest.startswith("["):            # an IPv6 literal keeps its brackets
        host, _, tail = rest.partition("]")
        host, port_text = host[1:], (tail[1:] if tail.startswith(":") else "")
    elif ":" in rest:
        # ⛔ `rpartition` ON THE COLON, and the branch has to be on whether a
        # colon EXISTS rather than on whether the head came back empty: with
        # the second test `http://:80` read as the host "80" on the default
        # port, which is a proxy nobody wrote. Caught by the known-bad case,
        # not by review.
        host, _, port_text = rest.rpartition(":")
    else:
        host, port_text = rest, ""
    if not host:
        raise ValueError("proxy server %r names no host" % server)

    if port_text:
        try:
            port = int(port_text)
        except ValueError:
            raise ValueError(
                "proxy server %r has a port that is not a number" % server)
        if not 1 <= port <= 65535:
            raise ValueError(
                "proxy server %r has a port outside 1-65535" % server)
    else:
        port = _DEFAULT_PORT[kind]

    bypass = proxy.get("bypass")
    if isinstance(bypass, str):
        bypass = [b.strip() for b in bypass.split(",") if b.strip()]
    # ⛔ `proxy.get("udp")` IS NOT READ, HERE OR ANYWHERE: this function is the one entry every road to the engine's
    # proxy command passes through (the launch, a context, a hand-made dict), so the caller cannot declare where the
    # UDP leaves from. The value is measured (`_udp_exit`) and attached to the endpoint after this returns.
    return ProxyEndpoint(type=kind, host=host, port=port,
                         username=username,
                         password=password,
                         bypass=tuple(bypass or ()))


def configure_proxy(
    proxy: Optional[Dict[str, str]],
    prefs: Dict[str, Any],
) -> Optional[Dict[str, str]]:
    """Validate the endpoint, close the leak channels, hand it on. NO routing.

    ⛔ THIS WRITES NO ``network.proxy.*``, AND THAT IS THE POINT. Routing is the
    engine command, sent by whoever holds the connection, for every scheme
    alike - see the module docstring for the three roads this replaced and the
    defect they produced.

    What remains is what was never routing: the prefs below close the channels
    a proxied session can still leak through. They were already applied to both
    schemes and they still are, unchanged.

    Returns the endpoint dict so the caller can hand it to the client that
    sends the command, ``None`` when no proxy was asked for. An unreadable
    endpoint RAISES: a caller cannot tell "none" from "dropped", and dropped
    has to stop the launch.
    """
    if parse_proxy(proxy) is None:
        return None

    # ⛔ NO IPv6 PREF IS WRITTEN HERE. The IPv6 of a session is the `v6` bit of the exit measured on the road of the session
    # (`_geo.measure_exit`), and the ENGINE reads it per context (`netwerk/base/StealthExitFamily.cpp`): the declaration of the
    # launch (`_webrtc_network`) for a context with no proxy of its own, `Browser.setContextProxy` `v6` for one with a proxy of
    # its own. There is no `network.dns.disableIPv6` and the core writes no pref for it: a pref from this side would be a second
    # copy of the same fact.
    #
    # Who picks the family of a request behind a proxy is the browser, for every kind of proxy (`ROADS`): it resolves the name
    # itself (DoH through the proxy, `SessionRoute.js:140` of the series) and the proxy is sent an address of the family it chose,
    # the destination of a SOCKS request or the target of an HTTP CONNECT (engine 74, `StealthConnectTarget.cpp` of `d1ec171b4c`).

    result = dict(proxy)

    # ⛔ WHEN THE PROXY STUMBLES, FIREFOX'S FALLBACK IS TO GO OUT IN THE CLEAR.
    #
    # `network.proxy.allow_bypass` is `true` by default - read from our build's
    # GENERATED header, `dist/include/mozilla/StaticPrefList_network.h`, not from
    # the yaml - and a channel asking for `bypassProxy` skips `ResolveProxy()`
    # entirely (`netwerk/protocol/http/nsHttpChannel.cpp`, the `!BypassProxy()`
    # guard). That channel then resolves the name with the user's resolver,
    # because without `mProxyInfo` the DNS is FORCED with
    # `RESOLVE_IGNORE_SOCKS_DNS` (`DnsAndConnectSocket.cpp`; the upstream comment
    # says it: "force resolution despite global proxy-DNS configuration"). It is
    # not only DNS: it is a DIRECT connection, with the real IP, and it starts at
    # the very moment the proxy is already failing.
    #
    # Who uses it: `services/settings/Utils.sys.mjs` (`fallbackOrReject`, on
    # onerror/ontimeout/onabort) and `TelemetrySend.sys.mjs` (`retryRequest`).
    # Remote Settings runs every session, so the occasion is not rare.
    #
    # MEASURED 2026-08-25 with a local SOCKS5 that refuses those two hosts on
    # purpose and logs every CONNECT - and the log IS the control, because 98
    # CONNECTs all by NAME prove remote resolution was working:
    #
    #   without this pref ->  43 refusals, and `firefox.settings.services.mozilla.com`
    #                         RESOLVED 13 times on the home resolver
    #   with this pref    ->  45 refusals, and ZERO local resolutions; only
    #                         `127.0.0.1`, `local` and `localhost` remain, which
    #                         is the same set as a SOCKS5 that does not fail
    #
    # In both arms browsing stays fine and the relay forwards detectportal,
    # push.services, normandy and the rest as usual: the pref removes the
    # FALLBACK, not the traffic.
    #
    # ⛔ IT HOLDS FOR EVERY SCHEME, HTTP INCLUDED, and it sits AFTER the fork on
    # purpose: the two validations (the port, and credentials that cannot be
    # delivered) must be able to raise FIRST, leaving the dict as they found it.
    # The first draft put it before and dirtied the prefs on a malformed
    # endpoint: two existing tests went red and they were right.
    #
    # On the HTTP branch this is NOT a routing pref and does not touch
    # authentication: the contract pinned by
    # `test_the_delegating_path_does_NOT_change_behaviour` said "whoever
    # delegates writes no prefs" to protect ROUTING and 407, and it now says that
    # in those words instead of with `prefs == {}`.
    prefs["network.proxy.allow_bypass"] = False

    # NAMES: not declared here. The engine (Juggler) derives the DNS-over-HTTPS STATE (`network.trr.mode`,
    # `exclude-etc-hosts`, `excluded-domains`) from the proxies it is given, the browser proxy and every context proxy, so a
    # proxy given per context is covered too. The PROVIDER (`network.trr.uri`, `bootstrapAddr`) is declared once for every
    # session in `prefs.py`, with or without a proxy; this function writes no `network.trr.` key.
    return result
