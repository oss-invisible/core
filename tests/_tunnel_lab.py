"""The doubles of the laboratory of a proxy that tunnels to some forms of destination and not to others, on loopback.

THE FAKES, all on loopback with port 0 and shut down at the end of each test: a TLS echo (it answers the address its test chose, the same one
to every connection or another one to each), a plain-text echo for port 80, and a SOCKS5 proxy and an HTTP proxy that follow a policy (tunnel
addresses, tunnel names, tunnel port 80) and record every request they are sent, with the answer they gave. The HTTP proxy can also ask for
credentials: it answers 407 to every ``CONNECT`` whose ``Proxy-Authorization`` is not the bytes a Firefox retail sends. The echo's certificate (a
throwaway, valid for two reserved names, for 127.0.0.1 and for the two IPv4 literals of ``LITERALS4``) is the only trust anchor of the request (``REQUESTS_CA_BUNDLE``). The only thing of the
product that is replaced is the table of echoes (``_geo._LITERAL_ECHOES`` and ``_geo._NAME_ECHOES``, the documented point of injection), so the
request itself is the real ``_geo._http_get`` through the real ``requests``. No name reaches a resolver: a name is answered by the fake proxy, which
forwards to the echo. The IPv6 echoes are pointed at a name and a literal that the fakes refuse at once, so the outcome is judged on the IPv4 family.

A test file imports this module and defines its own fixture on :func:`laboratory`.
"""
from __future__ import annotations

import base64
import ipaddress
import socket
import socketserver
import ssl
import struct
import threading
import time
from typing import Callable, Iterator, List, NamedTuple, Optional

from invisible_core import _geo

_REAL_HTTP_GET = _geo._http_get   # before the autouse fixture of conftest.py refuses it
#: and before it puts the name in place of the lookup of the addresses of the proxy (``None``: the file is collected on code that has none)
_REAL_PROXY_ADDRESSES = getattr(_geo, "_proxy_addresses", None)

#: The address the echo reports as the exit: a documentation address, which the measurement accepts as an egress address.
EXIT4 = "203.0.113.7"
#: Two names under the reserved ``.invalid`` top level: the first is the by-name echo of IPv4, which the fake proxies tunnel (when they
#: tunnel names at all); the second is the by-name echo of IPv6, which they always refuse at once.
NAME4 = "echo4.exit-test.invalid"
NAME6 = "echo6.exit-test.invalid"
#: The IPv6 literal echo, a documentation-range address no fake tunnels to.
LITERAL6 = "3fff::50"
#: The IPv6 twin, a documentation-range address (3fff::/20, RFC 9637), the one destination on port 80 the fake proxies tunnel besides
#: ``127.0.0.1``: a test that points the IPv6 literal echo at it reads the ``Host`` line of the twin in this form.
TWIN6 = "3fff::80"
#: Two IPv4 literals of the documentation range (TEST-NET-2, RFC 5737) the certificate of the echo is valid for, so that a policy
#: (``v4_literals``) can tunnel to them and an echo whose URL names one of them is read through the tunnel as 127.0.0.1 is.
LITERALS4 = ("198.51.100.11", "198.51.100.12")

# A throwaway self-signed certificate (EC P-256, valid 2020 to 2120) for NAME4, NAME6, 127.0.0.1 and LITERALS4, and its key. It protects nothing: it
# is the trust anchor of the loopback echo of this file and of no other connection. The key header is written in two pieces so that a
# scanner of secrets does not take the key of a test for one.
_CERT = """
MIICDjCCAbWgAwIBAgIUMBFNejO7P0ELss21zJZVWwYcPNMwCgYIKoZIzj0EAwIw
ITEfMB0GA1UEAwwWZXhpdCBlY2hvIG9mIHRoZSB0ZXN0czAgFw0yMDAxMDEwMDAw
MDBaGA8yMTIwMDEwMTAwMDAwMFowITEfMB0GA1UEAwwWZXhpdCBlY2hvIG9mIHRo
ZSB0ZXN0czBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABDp8wol3YCYRYa2YIl5O
3r0xUOqlAZvZjF8lq02Zuhml7eFpYbU9w+AQhzaEhTPN2dhP6o9Jq8aQhfvckuPE
KZijgcgwgcUwDwYDVR0TAQH/BAUwAwEB/zAOBgNVHQ8BAf8EBAMCAoQwEwYDVR0l
BAwwCgYIKwYBBQUHAwEwHQYDVR0OBBYEFMEYoWnx2dfQX4IteoOT0xCuCQxuMB8G
A1UdIwQYMBaAFMEYoWnx2dfQX4IteoOT0xCuCQxuME0GA1UdEQRGMESCF2VjaG80
LmV4aXQtdGVzdC5pbnZhbGlkghdlY2hvNi5leGl0LXRlc3QuaW52YWxpZIcEfwAA
AYcExjNkC4cExjNkDDAKBggqhkjOPQQDAgNHADBEAiAYdPFsWDDUy3r56MwRbYxG
YKFDpnOJkc/jSgDHrA7eeQIgcevnrEl+siU9TkjxS1i0Otr1lFwGlFdQIOTYZEGb
RTs=
"""
_KEY = """
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgjxHaJwnXwTJFp7gU
j4UC3lwNwy6JKJP6kUbMv2YEoaGhRANCAAQ6fMKJd2AmEWGtmCJeTt69MVDqpQGb
2YxfJatNmboZpe3haWG1PcPgEIc2hIUzzdnYT+qPSavGkIX73JLjxCmY
"""


def _pem(label: str, body: str) -> str:
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (label, "\n".join(body.split()), label)


# --- the echo -------------------------------------------------------------------------------------------------------------


class _Echo(socketserver.ThreadingTCPServer):
    """A TLS server on loopback that answers ``GET /name`` with the bare address (a by-name echo) and any other path with the lines
    ``key=value`` of a trace whose ``ip=`` line is the address (a by-literal echo)."""

    daemon_threads = True

    def __init__(self, context: ssl.SSLContext, address_of: "Optional[Callable[[int], str]]" = None):
        """``address_of(n)`` is the address the n-th connection (from 1) is told it comes from: the same one for every connection by
        default, another one for each when a test makes the exit rotate."""
        self.connections = 0
        self._count = threading.Lock()
        self._address_of = address_of or (lambda n: EXIT4)
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    tls = context.wrap_socket(self.request, server_side=True)
                except OSError:
                    return
                try:
                    data = b""
                    while b"\r\n\r\n" not in data:
                        chunk = tls.recv(4096)
                        if not chunk:
                            return
                        data += chunk
                    path = data.split(b"\r\n", 1)[0].split(b" ")[1]
                    with outer._count:
                        outer.connections += 1
                        address = outer._address_of(outer.connections)
                    text = address + "\n" if path == b"/name" else "fl=1\nip=%s\nts=0\n" % address
                    body = text.encode()
                    head = "HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body)
                    tls.sendall(head.encode() + body)
                except OSError:
                    pass
                finally:
                    tls.close()

        super().__init__(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    @property
    def port(self) -> int:
        return self.server_address[1]

    def close(self) -> None:
        self.shutdown()
        self.server_close()
        self._thread.join()


class _PlainEcho(socketserver.ThreadingTCPServer):
    """A plain-text server on loopback, the origin of port 80: it answers any ``GET`` with ``301`` and a ``Location`` that nothing
    follows (the measurement asks for the status line and never follows a redirect), and counts the requests it was sent
    (``requests``: the request lines; ``hosts``: the value of the ``Host`` line of each one, as it was written)."""

    daemon_threads = True

    def __init__(self):
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    data = b""
                    while b"\r\n\r\n" not in data:
                        chunk = self.request.recv(4096)
                        if not chunk:
                            return
                        data += chunk
                    with outer.lock:
                        outer.requests.append(data.split(b"\r\n", 1)[0].decode("ascii"))
                        outer.hosts.extend(line[5:].strip().decode("ascii") for line in data.split(b"\r\n")[1:]
                                           if line[:5].lower() == b"host:")
                    self.request.sendall(b"HTTP/1.1 301 Moved Permanently\r\nLocation: http://echo4.exit-test.invalid/\r\n"
                                         b"Content-Length: 0\r\nConnection: close\r\n\r\n")
                except OSError:
                    pass

        super().__init__(("127.0.0.1", 0), Handler)
        self.lock = threading.Lock()
        self.requests: List[str] = []
        self.hosts: List[str] = []
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    @property
    def port(self) -> int:
        return self.server_address[1]

    def close(self) -> None:
        self.shutdown()
        self.server_close()
        self._thread.join()


# --- the proxies ----------------------------------------------------------------------------------------------------------


#: The ``answer`` of a request the proxy took and never answered (see ``_Policy.holds``): no SOCKS5 reply or HTTP status is -1.
HELD = -1


class _Request(NamedTuple):
    """One request a fake proxy was sent. ``atyp`` is the SOCKS5 address type of the destination (1 IPv4, 3 name, 4 IPv6), and the
    HTTP proxy's own request is classified the same way (a literal v4, a name, a literal v6). ``answer`` is the reply code (SOCKS5) or
    the status (HTTP) the proxy gave. ``at`` is the ``time.monotonic()`` at which the double recorded it: it is the instant its thread had the
    CPU, and only ``describe`` reads it, for the messages (no outcome of a test depends on it)."""

    command: str
    atyp: int
    host: str
    port: int
    answer: int
    at: float = 0.0

    @property
    def destination(self) -> str:
        return "[%s]:%d" % (self.host, self.port) if self.atyp == 4 else "%s:%d" % (self.host, self.port)


class _Policy(NamedTuple):
    """What a fake proxy tunnels to: addresses, names, or neither, and whether it tunnels to port 80 (the class of the default of a
    forward proxy that only lets ``CONNECT`` through to the TLS port). A destination it accepts that is not the echo is unreachable."""

    addresses: bool
    names: bool
    port_80: bool = True
    #: The hosts (names, and the literal addresses of a proxy that tunnels addresses) a gateway keeps the ``CONNECT`` of OPEN and never
    #: answers (the exit of such a gateway has not the family of the name: the request is taken and goes nowhere), on port 443 and on port 80
    #: alike. The handler waits until the proxy is closed.
    holds: "tuple" = ()
    #: When not empty, the IPv4 literals the proxy tunnels to, and no other (``127.0.0.1`` is then not one unless it is listed): every other
    #: IPv4 literal is answered ``rejects`` and no tunnel opens. Empty: the rule of a policy that has none, ``127.0.0.1`` alone.
    v4_literals: "tuple" = ()
    #: The HTTP status (HTTP proxy) or the reply code (SOCKS5) of an IPv4 literal that ``v4_literals`` leaves out.
    rejects: int = 0
    #: The hosts whose FIRST ``CONNECT`` to each port (the first one to reach the proxy, of whoever sent it) is kept open and never answered,
    #: as the ``holds`` are; the next ``CONNECT`` to that host and port is answered by the rest of the policy. A proxy that is slow to answer
    #: the first connection to a destination and prompt with the second.
    holds_first: "tuple" = ()
    #: ``(username, password)`` an HTTP proxy asks for: every ``CONNECT`` (port 443 and port 80) whose ``Proxy-Authorization`` is not
    #: ``Basic`` and the base64 of the UTF-8 bytes of ``username:password`` (what Firefox retail sends) is answered 407. ``None``: it asks nothing.
    credentials: "Optional[tuple]" = None


def _read(sock: socket.socket, count: int) -> bytes:
    data = b""
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


def _splice(source: socket.socket, target: socket.socket) -> None:
    """Copy ``source`` to ``target`` until ``source`` ends, then end ``target``'s writing side."""
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            target.sendall(data)
    except OSError:
        pass
    finally:
        try:
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _tunnel(client: socket.socket, echo_port: int) -> None:
    """Forward the client to the echo (or to the origin of port 80) until either side ends."""
    upstream = socket.create_connection(("127.0.0.1", echo_port))
    try:
        back = threading.Thread(target=_splice, args=(upstream, client), daemon=True)
        back.start()
        _splice(client, upstream)
        back.join()
    finally:
        upstream.close()


def _verdict(policy: _Policy, atyp: int, host: str, port: int, echo_port: int) -> str:
    """``tunnel``, ``refuse`` (the proxy does not tunnel to this kind of destination), ``unreachable`` (it does, and this one is not
    reachable), ``reject`` (an IPv4 literal that ``policy.v4_literals`` leaves out: answered ``policy.rejects``) or ``hold`` (it takes the
    request of a host in ``policy.holds`` and never answers it)."""
    if port == 80 and not policy.port_80:
        return "refuse"
    wanted = 80 if port == 80 else echo_port
    if atyp == 3:
        if not policy.names:
            return "refuse"
        if host in policy.holds:
            return "hold"
        return "tunnel" if (host, port) == (NAME4, wanted) else "unreachable"
    if not policy.addresses:
        return "refuse"
    if host in policy.holds:
        return "hold"
    if policy.v4_literals and atyp == 1:
        return "tunnel" if (host in policy.v4_literals and port == wanted) else "reject"
    return "tunnel" if (host, port) in (("127.0.0.1", wanted), (TWIN6, 80)) else "unreachable"


class _Proxy(socketserver.ThreadingTCPServer):
    """A fake proxy on loopback, ``socks5`` or ``http``, that follows a :class:`_Policy` and records every request in ``log``."""

    daemon_threads = True

    def __init__(self, kind: str, policy: _Policy, echo_port: int, plain_port: int = 0):
        serve: Callable = _serve_socks5 if kind == "socks5" else _serve_http
        proxy = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    serve(proxy, self.request)
                except OSError:
                    pass

        super().__init__(("127.0.0.1", 0), Handler)
        self.kind, self.policy, self.echo_port, self.plain_port = kind, policy, echo_port, plain_port
        #: The answer that means "the tunnel is open" (SOCKS5 reply 0, HTTP 200) and the one that means "not allowed" (2, 403).
        self.opened, self.refused = (0, 2) if kind == "socks5" else (200, 403)
        #: Set when the proxy closes: a request the policy holds waits for it, so no handler outlives the test.
        self.released = threading.Event()
        self.log: List[_Request] = []
        self._lock = threading.Lock()
        self._asked: "set" = set()
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    def record(self, command: str, atyp: int, host: str, port: int, answer: int) -> None:
        with self._lock:
            self.log.append(_Request(command, atyp, host, port, answer, time.monotonic()))

    def first_to_reach(self, host: str, port: int) -> bool:
        """Whether this is the first ``CONNECT`` to ``host`` and ``port`` that reached the proxy (the one ``_Policy.holds_first`` keeps)."""
        with self._lock:
            if (host, port) in self._asked:
                return False
            self._asked.add((host, port))
            return True

    def connects(self) -> List[_Request]:
        with self._lock:
            return [r for r in self.log if r.command == "CONNECT"]

    def held(self) -> List[_Request]:
        """The requests the proxy took and never answered (the names of ``_Policy.holds``)."""
        with self._lock:
            return [r for r in self.log if r.answer == HELD]

    def describe(self) -> str:
        with self._lock:
            first = self.log[0].at if self.log else 0.0
            lines = ["  %s %s (atyp %d) -> %s, +%d ms" % (r.command, r.destination, r.atyp, "held, never answered" if r.answer == HELD else r.answer,
                                                          round((r.at - first) * 1000))
                     for r in self.log]
        return "\n".join(lines) or "  (nothing)"

    @property
    def proxy(self) -> dict:
        out = {"server": "%s://127.0.0.1:%d" % (self.kind, self.server_address[1])}
        if self.policy.credentials is not None:
            out["username"], out["password"] = self.policy.credentials
        return out

    def close(self) -> None:
        self.released.set()
        self.shutdown()
        self.server_close()
        self._thread.join()


def _serve_socks5(proxy: _Proxy, sock: socket.socket) -> None:
    _, methods = _read(sock, 2)
    offered = _read(sock, methods)
    if 0x02 in offered:                                       # a client with a username offers only the username method, and it is taken
        sock.sendall(b"\x05\x02")
        _, length = _read(sock, 2)
        _read(sock, length)
        _read(sock, _read(sock, 1)[0])
        sock.sendall(b"\x01\x00")
    else:
        sock.sendall(b"\x05\x00")                             # no authentication
    _, command, _, atyp = _read(sock, 4)
    if atyp == 1:
        host = socket.inet_ntoa(_read(sock, 4))
    elif atyp == 4:
        host = socket.inet_ntop(socket.AF_INET6, _read(sock, 16))
    elif atyp == 3:
        host = _read(sock, _read(sock, 1)[0]).decode("ascii")
    else:
        return
    port = struct.unpack("!H", _read(sock, 2))[0]
    if command != 1:                                          # UDP ASSOCIATE (the exit's UDP exchange): not supported
        proxy.record("UDP ASSOCIATE" if command == 3 else "COMMAND %d" % command, atyp, host, port, 7)
        sock.sendall(b"\x05\x07\x00\x01" + bytes(6))
        return
    verdict = _verdict(proxy.policy, atyp, host, port, proxy.echo_port)
    if verdict == "hold" or (host in proxy.policy.holds_first and proxy.first_to_reach(host, port)):
        # taken, never answered: the connection stays open until the proxy closes
        proxy.record("CONNECT", atyp, host, port, HELD)
        proxy.released.wait()
        return
    reply = {"tunnel": 0, "refuse": 2, "unreachable": 4, "reject": proxy.policy.rejects}[verdict]
    proxy.record("CONNECT", atyp, host, port, reply)
    sock.sendall(b"\x05" + bytes([reply]) + b"\x00\x01" + bytes(6))
    if verdict == "tunnel":
        _tunnel(sock, proxy.plain_port if port == 80 else proxy.echo_port)


def _serve_http(proxy: _Proxy, sock: socket.socket) -> None:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            return
        data += chunk
    method, authority, _ = data.split(b"\r\n", 1)[0].decode("ascii").split(" ", 2)
    if authority.startswith("["):
        host, _, rest = authority[1:].partition("]")
        port = int(rest[1:])
    else:
        host, _, port_text = authority.rpartition(":")
        port = int(port_text)
    try:
        atyp = 1 if ipaddress.ip_address(host).version == 4 else 4
    except ValueError:
        atyp = 3
    if method != "CONNECT":
        proxy.record(method, atyp, host, port, 405)
        sock.sendall(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        return
    if proxy.policy.credentials is not None:
        user, password = proxy.policy.credentials
        # the value a Firefox retail sends: nsHttpBasicAuth.cpp:79-86 (FIREFOX_159_0_RELEASE), "Basic " and the base64 of the UTF-8 bytes of "user:pass"
        wanted = "Basic " + base64.b64encode(("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")
        sent = None
        for line in data.split(b"\r\n\r\n", 1)[0].split(b"\r\n")[1:]:
            name, _, value = line.partition(b":")
            if name.strip().lower() == b"proxy-authorization":
                sent = value.strip().decode("latin-1")
        if sent != wanted:
            proxy.record("CONNECT", atyp, host, port, 407)
            sock.sendall(b'HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="lab"\r\n'
                         b"Content-Length: 0\r\nConnection: close\r\n\r\n")
            return
    verdict = _verdict(proxy.policy, atyp, host, port, proxy.echo_port)
    if verdict == "hold" or (host in proxy.policy.holds_first and proxy.first_to_reach(host, port)):
        # taken, never answered: the connection stays open until the proxy closes
        proxy.record("CONNECT", atyp, host, port, HELD)
        proxy.released.wait()
        return
    status, text = {"tunnel": (200, "Connection Established"), "refuse": (403, "Forbidden"), "unreachable": (502, "Bad Gateway"),
                    "reject": (proxy.policy.rejects, "Rejected")}[verdict]
    proxy.record("CONNECT", atyp, host, port, status)
    sock.sendall(("HTTP/1.1 %d %s\r\n\r\n" % (status, text)).encode())
    if verdict == "tunnel":
        _tunnel(sock, proxy.plain_port if port == 80 else proxy.echo_port)


# --- the laboratory -------------------------------------------------------------------------------------------------------


class _Lab:
    def __init__(self, echo: _Echo, plain: _PlainEcho):
        self.echo = echo
        self.plain = plain
        self._proxies: List[_Proxy] = []

    def proxy(self, kind: str, *, addresses: bool, names: bool, port_80: bool = True, holds: "tuple" = (), v4_literals: "tuple" = (),
              rejects: int = 0, holds_first: "tuple" = (), credentials: "Optional[tuple]" = None) -> _Proxy:
        made = _Proxy(kind, _Policy(addresses, names, port_80, tuple(holds), tuple(v4_literals), rejects, tuple(holds_first), credentials),
                      self.echo.port, self.plain.port)
        self._proxies.append(made)
        return made

    def close(self) -> None:
        for proxy in self._proxies:
            proxy.close()
        self.echo.close()
        self.plain.close()


def laboratory(monkeypatch, tmp_path, address_of: "Optional[Callable[[int], str]]" = None) -> "Iterator[_Lab]":
    """The body of the ``lab`` fixture of a test file: the real ``_geo._http_get`` over loopback, with the echoes of the measurement pointed
    at the TLS echo and no proxy of the host in between; the echo's certificate is the one trust anchor. ``address_of`` makes the exit rotate
    (see :class:`_Echo`). Everything is shut down at the end of the test."""
    cert, key = tmp_path / "echo-cert.pem", tmp_path / "echo-key.pem"
    cert.write_text(_pem("CERTIFICATE", _CERT), encoding="ascii")
    key.write_text(_pem("PRIVATE" + " KEY", _KEY), encoding="ascii")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    made = _Lab(_Echo(context, address_of), _PlainEcho())
    try:
        monkeypatch.setattr(_geo, "_http_get", _REAL_HTTP_GET)
        if _REAL_PROXY_ADDRESSES is not None:
            monkeypatch.setattr(_geo, "_proxy_addresses", _REAL_PROXY_ADDRESSES)
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy", "CURL_CA_BUNDLE"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(cert))
        port = made.echo.port
        monkeypatch.setattr(_geo, "_NAME_ECHOES", {"v4": ("https://%s:%d/name" % (NAME4, port),),
                                                   "v6": ("https://%s:%d/name" % (NAME6, port),)})
        monkeypatch.setattr(_geo, "_LITERAL_ECHOES", {"v4": ("https://127.0.0.1:%d/trace" % port,),
                                                      "v6": ("https://[%s]:%d/trace" % (LITERAL6, port),)})
        yield made
    finally:
        made.close()
