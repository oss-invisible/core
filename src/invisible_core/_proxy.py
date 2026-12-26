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
``socks4`` alike - so the scheme no longer picks a way to route: it picks the
kind of proxy of the road the command carries (``ROADS``, ``Exit.to_road``),
which the engine reads for what the proxy is sent. ``parse_proxy`` reads
the endpoint once; whoever holds the protocol connection sends the command. A
caller with no connection is not given a second road: ``build_launch_plan``
refuses a proxy and names the wrapper.

What stays here is what was never routing: the one pref that closes the channel
a proxied session can still leak through (``network.proxy.allow_bypass``,
``configure_proxy``).
"""
from __future__ import annotations

import base64
import ipaddress
import json
import re
import urllib.request
from typing import Any, Dict, NamedTuple, Optional, Tuple
from urllib.parse import quote, unquote


#: What a caller may write on the left, the four names the engine's
#: ``setBrowserProxy`` declares on the right. ``socks5`` is what everybody
#: writes and is NOT one of them.
_PROXY_TYPES = {"http": "http", "https": "https",
                "socks": "socks", "socks5": "socks", "socks4": "socks4"}

#: The values of the UDP verdict of an exit (`_udp_exit` measures it, `Exit.udp_verdict` derives it). The proxy commands do not carry it:
#: they carry the road of the exit (`Exit.to_road`), whose `udp` is `whole` or `none`.
UDP_EXIT_VALUES = ("coherent", "no", "unmeasured")

#: The port Playwright documents as the default for each scheme.
_DEFAULT_PORT = {"http": 80, "https": 443, "socks": 1080, "socks4": 1080}


class Road(NamedTuple):
    """What a session's road to the internet is, for the one question the measurement asks of it: which probes can be made through it
    (:func:`invisible_core._geo._probes_of`). A direct session has no proxy to probe: every column but ``udp_relay`` is empty, and its
    exit is asked by name from the host."""

    #: The scheme ``requests`` is given for the proxy when the destination of a probe is an ADDRESS, so that the proxy is sent what the
    #: browser sends for an address: a SOCKS5 destination of type 1 or 4 (``socks5``, never ``socks5h``, which would send a name), an
    #: HTTP or HTTPS proxy gets ``CONNECT <address>:443``. ``None`` for a direct session.
    scheme: Optional[str]
    #: The scheme for a probe whose destination is a NAME, so that the proxy is sent the name and nothing resolves it on the way:
    #: ``socks5h`` (a destination of type 3), and for HTTP and HTTPS the scheme of the proxy (``CONNECT <name>:443``). ``None`` for a
    #: road that cannot be asked by name: a direct session, and SOCKS4 (the retail sends the address: ``network.proxy.socks_remote_dns``
    #: is false, and the protocol without ``4a`` has no name).
    name_scheme: Optional[str]
    #: The address families probed by ADDRESS through the road (``4``, ``6``). Empty for a direct session.
    address_families: "Tuple[int, ...]"
    #: The address families probed by NAME through the road. Empty where ``name_scheme`` is ``None``.
    name_families: "Tuple[int, ...]"
    #: Whether the road carries UDP through a relay of the proxy (SOCKS5 UDP ASSOCIATE), so whether its UDP exit is measured
    #: (:mod:`invisible_core._udp_exit`), and so whether the road of the exit can be ``whole`` behind the proxy (``Exit.udp_road``). True
    #: only for SOCKS5: SOCKS4 has no UDP, HTTP and HTTPS carry no datagram, and a direct session has no proxy to ask.
    udp_relay: bool
    #: Whether the proxy is spoken to by HTTP ``CONNECT`` (HTTP and HTTPS): the tunnel to port 80 is then opened by a ``CONNECT host:80``
    #: written by the core, because ``requests`` sends a plain ``http://`` request to such a proxy as an absolute-URI ``GET`` and never
    #: a ``CONNECT``. False for SOCKS, where ``requests`` opens the tunnel itself.
    http_connect: bool
    #: Whether the connection to the proxy itself is TLS (an HTTPS proxy). Read only where ``http_connect`` is true.
    tls_to_proxy: bool


# ⛔ THE ROADS ARE DATA, NOT CASES. One row per kind of session, read by one function (:func:`road_of`), and no line of the
# measurement compares a scheme: a new kind of proxy is a new row, and whether a road has a UDP relay is a column of it
# (``udp_relay``), never a comparison of its type.
#
# What a row says is how a PROBE is made through the proxy, and which probes can be made. The measurement asks the exit by FORM, not
# by type of proxy: every probe the road allows is made once, side by side, and what the proxy accepted is read from which ones
# answered (:func:`invisible_core._geo.judge_probes`). The sources are in the engine (citations are of commits read with ``git show``,
# never of a working tree):
#
# * Behind any proxy the browser resolves the name itself, by DoH through the proxy. What the proxy is sent is decided by the road:
#   the proxy info Juggler builds for a SOCKS record carries the UDP flag where the UDP of the road is whole
#   (``automation/juggler/src/juggler/SessionRoute.js:154-159``, ``udpFlagFor``) and ``TRANSPARENT_PROXY_RESOLVES_HOST`` exactly where
#   the engine says the name goes to the proxy (``nameFlagFor``, ``SessionRoute.js:110-122``; the rule is ``StealthRouteFor``,
#   ``netwerk/base/StealthRoute.cpp:278-325``): a SOCKS5 road that accepts addresses has no such flag, a SOCKS5 road that does not
#   (names only, or not measured) has it, a SOCKS4 road never has it, and an HTTP or HTTPS proxy never takes it (``SessionRoute.js:116-117``).
#   The test of the series is ``network/doh/src/juggler/tests/proxy_info_leaves_name_resolution_to_the_browser.test.mjs``. The lines of the
#   series files here are those of the series of the version 77 (``e8ee1cf3``); those of Mozilla's files are of the tree it exports.
# * SOCKS: where the road accepts addresses the socket transport sends the address of the lookup (ATYP 1 or 4). A SOCKS4 proxy is asked
#   only by IPv4 address: the retail does not ask a SOCKS proxy to resolve (``network.proxy.socks_remote_dns`` is false,
#   ``StaticPrefList.yaml:16027-16030``).
# * HTTP and HTTPS, where the road accepts addresses: the tunnel names the address the browser resolved, not the name. A transaction to
#   a name waits for its own lookup (``StealthConnectTargetPending``, ``netwerk/protocol/http/StealthConnectTarget.cpp:537``, from
#   ``nsHttpConnectionMgr.cpp:2022``), the answer is the FIRST address of the record that is of a family the exit has
#   (``ChooseConnectAddress``, ``StealthConnectTarget.cpp:293-313``; the others are not tried), and the two places that write the origin
#   of a CONNECT write it from there: HTTP/1.1 ``nsHttpConnection.cpp:2071`` (``MakeConnectString``) and the HTTP/2 tunnel
#   ``Http2StreamTunnel.cpp:312``. The HTTP/3 tunnel is not hooked: only a proxy of the type ``masque`` opens one, and a session has none.
#   An IPv6 address is an authority between brackets (``StealthConnectTarget.cpp:947-958``). An origin that already is a literal needs
#   no lookup (``StealthConnectTarget.cpp:96-98`` and ``:932-941``): the CONNECT carries it as it is. Where the road takes names only
#   or was not measured, the CONNECT names the site.
#
#   session        probes by ADDRESS                          probes by NAME
#   direct         none (the exit is asked by name, from      none (a name is resolved by the system, and `seen` is DERIVED from the
#                  the host, one echo after the other)         two families, no dual-stack echo)
#   http, https    ``CONNECT 1.1.1.1:443``, IPv4 and IPv6     ``CONNECT name:443``, IPv4 and IPv6
#   socks (v5)     destination of type 1 or 4, IPv4 and IPv6  destination of type 3 (``socks5h``), IPv4 and IPv6
#   socks4         an IPv4 address (never ``4a``)             none
#
# And only a road whose ``udp_relay`` is true (socks v5: UDP ASSOCIATE) has its UDP exit measured and its road declared ``whole`` when the verdict is coherent (``Exit.to_road``). No road
# asks a dual-stack echo for the address a site sees: on every road ``seen`` is derived from the two families (``_geo._seen_of``).
ROADS: "Dict[Optional[str], Road]" = {
    None: Road(scheme=None, name_scheme=None, address_families=(), name_families=(), udp_relay=False,
               http_connect=False, tls_to_proxy=False),
    "http": Road(scheme="http", name_scheme="http", address_families=(4, 6), name_families=(4, 6), udp_relay=False,
                 http_connect=True, tls_to_proxy=False),
    "https": Road(scheme="https", name_scheme="https", address_families=(4, 6), name_families=(4, 6), udp_relay=False,
                  http_connect=True, tls_to_proxy=True),
    "socks": Road(scheme="socks5", name_scheme="socks5h", address_families=(4, 6), name_families=(4, 6), udp_relay=True,
                  http_connect=False, tls_to_proxy=False),
    "socks4": Road(scheme="socks4", name_scheme=None, address_families=(4,), name_families=(), udp_relay=False,
                   http_connect=False, tls_to_proxy=False),
}


def road_of(endpoint: Optional[ProxyEndpoint]) -> Road:
    """The road of a session: a lookup of its proxy type (``None``: no proxy) in :data:`ROADS`."""
    return ROADS[endpoint.type if endpoint is not None else None]


# ── no credential leaves in words ──────────────────────────────────────────
# A message of the core is pasted into public reports, so no message, log line or repr of it carries the username or the
# password of a proxy, whichever way they came in (in the URL, as two fields, percent-encoded or not).

#: A scheme a message may write back: it holds no ":", so a password, which follows a ":" in a userinfo, cannot be in it.
_SCHEME_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*\Z")
#: A plain ``host[:port]``: no userinfo, no path, one colon at most (an IPv6 literal keeps its brackets).
_HOST_PORT = re.compile(r"(\[[0-9A-Fa-f:.%]*\]|[^\s:/?#@\[\]]*)(?::([0-9]{1,5}))?\Z")
#: What a text carries that is a credential whatever the proxy is: the userinfo of a URL, the ``username`` and ``password``
#: of the JSON Juggler quotes of a command it refuses (``protocol/Dispatcher.js``), and the Proxy-Authorization header.
_URL_USERINFO = re.compile(r"""\b([A-Za-z][A-Za-z0-9+.-]*://)[^\s/?#'"<>]*@""")
#: The value ends at its closing quote, or where a cut text ends it: at the end of the line or of the text.
_JSON_CREDENTIAL = re.compile(r'("(?:username|password)"\s*:\s*)"(?:\\.|[^"\\\r\n])*(?:"|\\?(?=[\r\n])|\\?\Z)')
_AUTHORIZATION = re.compile(r"""(?i)(proxy-authorization["']?\s*[:=]\s*["']?)(?:basic\s+)?[A-Za-z0-9+/_.~=-]+""")


def shown_server(server: str) -> str:
    """The address of a proxy as a message may write it: the one function that takes the credentials out of an address.

    What stands before the last "@" is ``***``. What is left is written only when it is plainly ``host:port``; anything
    that cannot be told apart from a credential (``host:port:user:password``, ``user:password`` with no host, a password
    where the port should be) is ``***`` as a whole, with the scheme kept when it is one."""
    text = str(server)
    scheme, separator, rest = text.partition("://")
    if not separator:
        scheme, rest = "", text
    elif not _SCHEME_TOKEN.match(scheme):
        return "***"
    prefix = scheme + separator
    head, at, tail = rest.rpartition("@")
    if tail.endswith("/"):
        tail = tail[:-1]
    plain = _HOST_PORT.match(tail)
    if not at:
        return prefix + (tail if plain else "***")
    # ``host:port@user:password``, the other way round: what follows the "@" would be the credentials.
    before = _HOST_PORT.match(head)
    reversed_form = bool(before and before.group(2) and ("." in before.group(1) or before.group(1).startswith("[")))
    if plain and plain.group(1) and plain.group(2) and not reversed_form:
        return prefix + "***@" + tail
    return prefix + "***"


def without_credentials(text: str, proxy: Optional[Dict[str, Any]] = None) -> str:
    """``text`` with every credential as ``***``: the shapes that are one whatever the proxy is (above), and, given the
    ``proxy`` dict, the strings it holds, as written, percent-encoded or decoded, JSON-escaped and as a Basic token.

    For a text somebody else wrote (an exception of ``requests``, the engine's answer, its output) before the core
    repeats it. A proxy of the environment is one too: ``requests`` takes it when no proxy is asked, and quotes it,
    password and all, in the error of one it cannot parse."""
    given = proxy or {}
    servers = [str(given.get("server") or "").strip()]
    servers += [value.strip() for scheme, value in urllib.request.getproxies().items()
                if scheme != "no" and "@" in value]
    pairs = [(str(given.get("username") or ""), str(given.get("password") or ""))]
    for server in servers:
        rest = server.partition("://")[2] if "://" in server else server
        userinfo, at, _ = rest.rpartition("@")
        if at:
            user, _, password = userinfo.partition(":")
            pairs.append((user, password))
        if server and shown_server(server) != server:
            text = text.replace(server, shown_server(server))
        # A parser that ends the authority at a raw "/", "?" or "#" quotes only what stands before it (urllib3:
        # "Failed to parse: 'user:pass' is not a valid host or port"): that piece holds part of the password.
        head = re.split(r"[/?#]", userinfo, maxsplit=1)[0]
        if at and head != userinfo and head.partition(":")[2]:
            text = text.replace(head, "***")
    if any(user or password for user, password in pairs):
        together, alone, names = set(), set(), set()
        spellings = (str, unquote, lambda s: quote(s, safe=""), lambda s: json.dumps(s)[1:-1])
        for user, password in pairs:
            if not (user or password):
                continue
            for spell in spellings:
                name, secret = spell(user), spell(password)
                together.add("%s:%s@" % (name, secret))
                alone.add(secret)
                names.add(name)
                basic = "%s:%s" % (unquote(user), unquote(password))
                alone.add(base64.b64encode(basic.encode("utf-8", "replace")).decode("ascii"))
                alone.add(base64.b64encode(basic.encode("latin-1", "replace")).decode("ascii"))
        # The longest first: a spelling holds a shorter one.
        for held in sorted(together, key=len, reverse=True):
            text = text.replace(held, "***@")
        for held in sorted(alone - {""}, key=len, reverse=True):
            text = text.replace(held, "***")
        # A username on its own, as a whole word, and not a piece of a host name. A very short one would eat the words
        # of the message and says nothing by itself.
        for name in sorted(names, key=len, reverse=True):
            if len(name) >= 4:
                text = re.sub(r"(?<![A-Za-z0-9._-])%s(?![A-Za-z0-9_-]|\.[A-Za-z0-9])" % re.escape(name), "***", text)
    text = _URL_USERINFO.sub(r"\1***@", text)
    text = _JSON_CREDENTIAL.sub(r'\1"***"', text)
    return _AUTHORIZATION.sub(r"\1***", text)


def clean_cause(exc: BaseException, proxy: Optional[Dict[str, Any]] = None) -> Optional[BaseException]:
    """What an error that repeats ``exc`` is raised ``from``: ``exc`` when nothing a traceback would print for it, and
    for what it was raised from or while handling, holds a credential; ``None`` (nothing chained) otherwise."""
    pending, seen = [exc], set()
    while pending:
        link = pending.pop()
        if link is None or id(link) in seen:
            continue
        seen.add(id(link))
        for text in (str(link), *getattr(link, "__notes__", ())):
            if without_credentials(text, proxy) != text:
                return None
        pending.append(link.__cause__)
        if not link.__suppress_context__:
            pending.append(link.__context__)
    return exc


class ProxyEndpoint(NamedTuple):
    """One proxy, in the terms the engine uses. ``type`` is one of the four."""

    type: str
    host: str
    port: int
    username: str
    password: str
    bypass: tuple

    def __repr__(self) -> str:
        return "ProxyEndpoint(type=%r, host=%r, port=%r, username=%r, password=%r, bypass=%r)" % (
            self.type, self.host, self.port, "***" if self.username else "", "***" if self.password else "", self.bypass)

    @property
    def has_credentials(self) -> bool:
        return bool(self.username or self.password)

    def as_engine_command(self) -> Dict[str, Any]:
        """The params of ``Browser.setBrowserProxy`` / ``setContextProxy`` WITHOUT their ``road``: the proxy as the caller wrote it.
        The road of the exit travels with it (``Exit.to_road``), added by ``_udp_exit.launch_proxy_command`` and
        ``_udp_exit.context_proxy_command``; this core speaks only to an engine that declares ``road`` (an engine that does not declare it
        refuses the commands).

        Credentials are OMITTED rather than sent empty: the engine declares
        them Optional, and an empty string is a value, not an absence.
        """
        params: Dict[str, Any] = {"type": self.type, "host": self.host,
                                  "port": self.port, "bypass": list(self.bypass)}
        if self.username:
            params["username"] = self.username
        if self.password:
            params["password"] = self.password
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
            % (shown_server(server), scheme if _SCHEME_TOKEN.match(scheme) else "***", ", ".join(sorted(_PROXY_TYPES))))
    kind = _PROXY_TYPES[scheme]

    # ⛔ A "/", "?" or "#" ENDS THE AUTHORITY OF A URL (the URL standard): the userinfo of `http://u:12/34@h:8080` is
    # none, and the proxy would be "u" on port 12 with no credentials. Refused, never guessed: in a URL it is written
    # percent-encoded (%2F, %3F, %23).
    if any(mark in rest.rpartition("@")[0] for mark in "/?#"):
        raise ValueError(
            "proxy server %r: the user name or the password has a character that must be percent-encoded (/ ? #), "
            "or pass username and password apart" % shown_server(server))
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
                "and password fields: give them in one place" % shown_server(server))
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
        # ⛔ A COLON LEFT IN THE HOST IS AN IPv6 ADDRESS OR NOT A HOST: `user:password:host:port`, as providers write it, was
        # read as the host "user:password:host", and the password went into the repr and into a network error.
        if ":" in host:
            try:
                ipaddress.ip_address(host)
            except ValueError:
                raise ValueError(
                    "proxy server %r is not host:port: an IPv6 address goes between brackets, and credentials go before "
                    '"@" or into username and password' % shown_server(server)) from None
    else:
        host, port_text = rest, ""
    if not host:
        raise ValueError("proxy server %r names no host" % shown_server(server))

    if port_text:
        try:
            port = int(port_text)
        except ValueError:
            # From None: the error of int() quotes what it read, which can be a password.
            raise ValueError(
                "proxy server %r has a port that is not a number" % shown_server(server)) from None
        if not 1 <= port <= 65535:
            raise ValueError(
                "proxy server %r has a port outside 1-65535" % shown_server(server))
    else:
        port = _DEFAULT_PORT[kind]

    bypass = proxy.get("bypass")
    if isinstance(bypass, str):
        bypass = [b.strip() for b in bypass.split(",") if b.strip()]
    # ⛔ `proxy.get("udp")` IS NOT READ, HERE OR ANYWHERE: this function is the one entry every road to the engine's
    # proxy command passes through (the launch, a context, a hand-made dict), so the caller cannot declare where the
    # UDP leaves from. It is measured (`_udp_exit`) and travels as the road of the exit (`Exit.to_road`).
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
    # launch (`_webrtc_network`) for a context with no proxy of its own, the `road` of `Browser.setContextProxy` (`exit.v6`) for one with a proxy of
    # its own. There is no `network.dns.disableIPv6` and the core writes no pref for it: a pref from this side would be a second
    # copy of the same fact.
    #
    # Who picks the family of a request behind a proxy is the browser, for every kind of proxy (`ROADS`): it resolves the name
    # itself (DoH through the proxy) and, where the road accepts addresses, the proxy is sent an address of a family the exit has:
    # the destination of a SOCKS request or the target of an HTTP CONNECT (`ChooseConnectAddress`, `StealthConnectTarget.cpp:293-313`
    # of the series of the version 77); where it does not, the proxy is sent the name (`StealthRouteFor`, `StealthRoute.cpp:278-325`).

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

    # NAMES: not declared here. The engine (Juggler, `TrrPrefs.js:265-269`) never writes `network.trr.mode`: the global mode keeps
    # Firefox's default, 0, and the engine's resolver hook makes a lookup TRR_ONLY (over DoH, no fallback to the system resolver)
    # when the context of the lookup has a proxy, the browser proxy or its own, so a proxy given per context is covered too
    # (`StealthSessionResolver.cpp:129-155`). What Juggler writes from the proxies and the roads it is given are three prefs
    # (`network.trr.exclude-etc-hosts`, `network.trr.excluded-domains` and `network.trr.stealth.roads`, `TrrPrefs.js:188-203`). The PROVIDER
    # (`network.trr.uri`, `bootstrapAddr`) is declared once for every session in `prefs.py`, with or without a proxy; this
    # function writes no `network.trr.` key.
    return result
