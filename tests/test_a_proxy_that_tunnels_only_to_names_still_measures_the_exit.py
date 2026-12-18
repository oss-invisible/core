"""A proxy that tunnels only to NAMES still has its exit measured, and a proxy that tunnels to nothing is told apart from it.

THE SHAPE UNDER TEST: some proxies (a residential provider's gateway is the usual one) accept a tunnel to a host name and refuse a tunnel
to an IP address: a SOCKS5 request of address type 1 or 4 is answered with reply 2 (not allowed by the ruleset), an HTTP ``CONNECT`` to a
literal (``127.0.0.1:443``, ``[3fff::50]:443``) with a 403. The same proxy tunnels the same request when it names the host (address type
3, ``CONNECT name:443``). The measurement of the exit of a session behind such a proxy must still find the exit: its outcome is judged here
and nothing else, as the fields of the :class:`invisible_core._exit.Exit` that ``measure_exit`` returns, the error it carries, and the
requests the proxy was sent.

THE OUTCOMES, each held by a case below:

  * a proxy that tunnels only to names: the exit is seen (``seen_error`` is None, ``v4`` and ``seen`` are the address the echo reports),
    ``refusal_of`` has no refusal, and the proxy was sent a tunnel request that names the echo (SOCKS5 address type 3 answered 0; an HTTP
    CONNECT to ``name:port`` answered 200);
  * a proxy that refuses names too (SOCKS5 reply 2 to everything, HTTP 403 to everything): nothing is seen and the error is the class
    ``proxy_rejected`` with the advice of that class, for SOCKS5 and for HTTP alike;
  * the control: a proxy that tunnels to addresses (the common one) is measured by address, and is never sent a name.

THE FAKES, all on loopback with port 0 and shut down at the end of each test: a TLS echo, and a SOCKS5 proxy and an HTTP proxy that
follow a policy (tunnel addresses, tunnel names) and record every request they are sent, with the answer they gave. The echo's certificate
(a throwaway, valid for two reserved names and for 127.0.0.1) is the only trust anchor of the request (``REQUESTS_CA_BUNDLE``). The only
thing of the product that is replaced is the table of echoes (``_geo._LITERAL_ECHOES`` and ``_geo._NAME_ECHOES``, the documented point of
injection), so the request itself is the real ``_geo._http_get`` through the real ``requests``. No name reaches a resolver: a name is
answered by the fake proxy, which forwards to the echo. The IPv6 echoes are pointed at a name and a literal that the fakes refuse at once, so
the outcome is judged on the IPv4 family.

The names of the code under test are read inside the tests: the file is collected on the code before the change too, where the cases of
names are red by an assertion.
"""
from __future__ import annotations

import ipaddress
import socket
import socketserver
import ssl
import struct
import threading
from typing import Callable, List, NamedTuple

import pytest

from invisible_core import _geo

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]

_REAL_HTTP_GET = _geo._http_get   # before the autouse fixture of conftest.py refuses it

#: The address the echo reports as the exit: a documentation address, which the measurement accepts as an egress address.
EXIT4 = "203.0.113.7"
#: Two names under the reserved ``.invalid`` top level: the first is the by-name echo of IPv4, which the fake proxies tunnel (when they
#: tunnel names at all); the second is the by-name echo of IPv6, which they always refuse at once.
NAME4 = "echo4.exit-test.invalid"
NAME6 = "echo6.exit-test.invalid"
#: The IPv6 literal echo, a documentation-range address no fake tunnels to.
LITERAL6 = "3fff::50"

# A throwaway self-signed certificate (EC P-256, valid 2020 to 2120) for NAME4, NAME6 and 127.0.0.1, and its key. It protects nothing: it
# is the trust anchor of the loopback echo of this file and of no other connection. The key header is written in two pieces so that a
# scanner of secrets does not take the key of a test for one.
_CERT = """
MIIB9jCCAZ2gAwIBAgIIEjRWeJCrze8wCgYIKoZIzj0EAwIwITEfMB0GA1UEAwwW
ZXhpdCBlY2hvIG9mIHRoZSB0ZXN0czAgFw0yMDAxMDEwMDAwMDBaGA8yMTIwMDEw
MTAwMDAwMFowITEfMB0GA1UEAwwWZXhpdCBlY2hvIG9mIHRoZSB0ZXN0czBZMBMG
ByqGSM49AgEGCCqGSM49AwEHA0IABI49Q+E71yjPR9Ge8ZKAeXY2WXFo4v9B6MsH
hUlUlgfQTBWQWtN4YQMTXE5JtcM/42o5zLVFYxjAdmwwR8xoWdGjgbwwgbkwDwYD
VR0TAQH/BAUwAwEB/zAOBgNVHQ8BAf8EBAMCAoQwEwYDVR0lBAwwCgYIKwYBBQUH
AwEwHQYDVR0OBBYEFNcHsrkuzBpiYDKq6rPZwNDcieIAMB8GA1UdIwQYMBaAFNcH
srkuzBpiYDKq6rPZwNDcieIAMEEGA1UdEQQ6MDiCF2VjaG80LmV4aXQtdGVzdC5p
bnZhbGlkghdlY2hvNi5leGl0LXRlc3QuaW52YWxpZIcEfwAAATAKBggqhkjOPQQD
AgNHADBEAiAtvRslTDFYGE94c2DYzdxh/qJts2FCN+oeaKmBFQ9PSAIgcksu/XTS
n5soS9Xq170h9iyJBaw9nfATCKQlDUaWluE=
"""
_KEY = """
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgVbCsQWImJjFi5dsf
2Ka4RpJy/8/38f1FZlXKkWgGffWhRANCAASOPUPhO9coz0fRnvGSgHl2NllxaOL/
QejLB4VJVJYH0EwVkFrTeGEDE1xOSbXDP+NqOcy1RWMYwHZsMEfMaFnR
"""


def _pem(label: str, body: str) -> str:
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (label, "\n".join(body.split()), label)


# --- the echo -------------------------------------------------------------------------------------------------------------


class _Echo(socketserver.ThreadingTCPServer):
    """A TLS server on loopback that answers ``GET /name`` with the bare address (a by-name echo) and any other path with the lines
    ``key=value`` of a trace whose ``ip=`` line is the address (a by-literal echo)."""

    daemon_threads = True

    def __init__(self, context: ssl.SSLContext):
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
                    text = EXIT4 + "\n" if path == b"/name" else "fl=1\nip=%s\nts=0\n" % EXIT4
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


# --- the proxies ----------------------------------------------------------------------------------------------------------


class _Request(NamedTuple):
    """One request a fake proxy was sent. ``atyp`` is the SOCKS5 address type of the destination (1 IPv4, 3 name, 4 IPv6), and the
    HTTP proxy's own request is classified the same way (a literal v4, a name, a literal v6). ``answer`` is the reply code (SOCKS5) or
    the status (HTTP) the proxy gave."""

    command: str
    atyp: int
    host: str
    port: int
    answer: int

    @property
    def destination(self) -> str:
        return "[%s]:%d" % (self.host, self.port) if self.atyp == 4 else "%s:%d" % (self.host, self.port)


class _Policy(NamedTuple):
    """What a fake proxy tunnels to: addresses, names, or neither. A destination it accepts that is not the echo is unreachable."""

    addresses: bool
    names: bool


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
    """Forward the client to the echo until either side ends."""
    upstream = socket.create_connection(("127.0.0.1", echo_port))
    try:
        back = threading.Thread(target=_splice, args=(upstream, client), daemon=True)
        back.start()
        _splice(client, upstream)
        back.join()
    finally:
        upstream.close()


def _verdict(policy: _Policy, atyp: int, host: str, port: int, echo_port: int) -> str:
    """``tunnel``, ``refuse`` (the proxy does not tunnel to this kind of destination) or ``unreachable`` (it does, and this one is not
    reachable)."""
    if atyp == 3:
        if not policy.names:
            return "refuse"
        return "tunnel" if (host, port) == (NAME4, echo_port) else "unreachable"
    if not policy.addresses:
        return "refuse"
    return "tunnel" if (host, port) == ("127.0.0.1", echo_port) else "unreachable"


class _Proxy(socketserver.ThreadingTCPServer):
    """A fake proxy on loopback, ``socks5`` or ``http``, that follows a :class:`_Policy` and records every request in ``log``."""

    daemon_threads = True

    def __init__(self, kind: str, policy: _Policy, echo_port: int):
        serve: Callable = _serve_socks5 if kind == "socks5" else _serve_http
        proxy = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    serve(proxy, self.request)
                except OSError:
                    pass

        super().__init__(("127.0.0.1", 0), Handler)
        self.kind, self.policy, self.echo_port = kind, policy, echo_port
        #: The answer that means "the tunnel is open" (SOCKS5 reply 0, HTTP 200) and the one that means "not allowed" (2, 403).
        self.opened, self.refused = (0, 2) if kind == "socks5" else (200, 403)
        self.log: List[_Request] = []
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    def record(self, command: str, atyp: int, host: str, port: int, answer: int) -> None:
        with self._lock:
            self.log.append(_Request(command, atyp, host, port, answer))

    def connects(self) -> List[_Request]:
        with self._lock:
            return [r for r in self.log if r.command == "CONNECT"]

    def describe(self) -> str:
        with self._lock:
            lines = ["  %s %s (atyp %d) -> %d" % (r.command, r.destination, r.atyp, r.answer) for r in self.log]
        return "\n".join(lines) or "  (nothing)"

    @property
    def proxy(self) -> dict:
        return {"server": "%s://127.0.0.1:%d" % (self.kind, self.server_address[1])}

    def close(self) -> None:
        self.shutdown()
        self.server_close()
        self._thread.join()


def _serve_socks5(proxy: _Proxy, sock: socket.socket) -> None:
    _, methods = _read(sock, 2)
    _read(sock, methods)
    sock.sendall(b"\x05\x00")                                 # no authentication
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
    reply = {"tunnel": 0, "refuse": 2, "unreachable": 4}[verdict]
    proxy.record("CONNECT", atyp, host, port, reply)
    sock.sendall(b"\x05" + bytes([reply]) + b"\x00\x01" + bytes(6))
    if verdict == "tunnel":
        _tunnel(sock, proxy.echo_port)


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
    verdict = _verdict(proxy.policy, atyp, host, port, proxy.echo_port)
    status, text = {"tunnel": (200, "Connection Established"), "refuse": (403, "Forbidden"), "unreachable": (502, "Bad Gateway")}[verdict]
    proxy.record("CONNECT", atyp, host, port, status)
    sock.sendall(("HTTP/1.1 %d %s\r\n\r\n" % (status, text)).encode())
    if verdict == "tunnel":
        _tunnel(sock, proxy.echo_port)


# --- the laboratory -------------------------------------------------------------------------------------------------------


class _Lab:
    def __init__(self, echo: _Echo):
        self.echo = echo
        self._proxies: List[_Proxy] = []

    def proxy(self, kind: str, *, addresses: bool, names: bool) -> _Proxy:
        made = _Proxy(kind, _Policy(addresses, names), self.echo.port)
        self._proxies.append(made)
        return made

    def close(self) -> None:
        for proxy in self._proxies:
            proxy.close()
        self.echo.close()


@pytest.fixture
def lab(monkeypatch, tmp_path):
    """The real ``_geo._http_get`` over loopback, with the echoes of the measurement pointed at the TLS echo of the test and no proxy of
    the host in between; the echo's certificate is the one trust anchor. Everything is shut down at the end of the test."""
    cert, key = tmp_path / "echo-cert.pem", tmp_path / "echo-key.pem"
    cert.write_text(_pem("CERTIFICATE", _CERT), encoding="ascii")
    key.write_text(_pem("PRIVATE" + " KEY", _KEY), encoding="ascii")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    echo = _Echo(context)
    made = _Lab(echo)
    try:
        monkeypatch.setattr(_geo, "_http_get", _REAL_HTTP_GET)
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy", "CURL_CA_BUNDLE"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(cert))
        port = echo.port
        monkeypatch.setattr(_geo, "_NAME_ECHOES", {"v4": ("https://%s:%d/name" % (NAME4, port),),
                                                   "v6": ("https://%s:%d/name" % (NAME6, port),)})
        monkeypatch.setattr(_geo, "_LITERAL_ECHOES", {"v4": ("https://127.0.0.1:%d/trace" % port,),
                                                      "v6": ("https://[%s]:%d/trace" % (LITERAL6, port),)})
        yield made
    finally:
        made.close()


def _measure(proxy: _Proxy):
    # No STUN server: the UDP exchange of the exit is not what these cases judge, and with none no datagram is sent anywhere.
    return _geo.measure_exit(proxy.proxy, ())


def _saw(exit, proxy: _Proxy) -> str:
    """What the measurement found and what the proxy was sent, for the message of an assertion."""
    error = exit.seen_error
    return "the exit was (seen, v4, v6) = %r with seen_error %s; the proxy was sent:\n%s" % (
        (exit.seen, exit.v4, exit.v6), "None" if error is None else "%s (kind=%r): %s" % (type(error).__name__, getattr(error, "kind", None), error),
        proxy.describe())


# --- (a) a proxy that tunnels only to names: the exit is seen, by name -------------------------------------------------------


def test_behind_a_socks5_proxy_that_tunnels_only_to_names_the_exit_is_measured_by_name(lab):
    proxy = lab.proxy("socks5", addresses=False, names=True)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen_error is None, "the exit was not seen behind a SOCKS5 proxy that tunnels to a name: " + saw
    assert exit.v4 == EXIT4, "the IPv4 address of the exit is the one the echo reports: " + saw
    assert exit.seen == EXIT4, "the address a site sees is the IPv4 one (the IPv6 echo is refused): " + saw
    assert _geo.refusal_of(exit, True) is None, "a proxy that tunnels to names is not a refusal: " + saw
    named = [r for r in proxy.connects() if r.atyp == 3 and r.host == NAME4 and r.port == lab.echo.port and r.answer == 0]
    assert named, "no CONNECT of address type 3 to the name of the IPv4 echo was answered 0: " + saw


def test_behind_an_http_proxy_that_tunnels_only_to_names_the_exit_is_measured_by_name(lab):
    proxy = lab.proxy("http", addresses=False, names=True)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen_error is None, "the exit was not seen behind an HTTP proxy that tunnels to a name: " + saw
    assert exit.v4 == EXIT4, "the IPv4 address of the exit is the one the echo reports: " + saw
    assert exit.seen == EXIT4, "the address a site sees is the IPv4 one (the IPv6 echo is refused): " + saw
    assert _geo.refusal_of(exit, True) is None, "a proxy that tunnels to names is not a refusal: " + saw
    wanted = "%s:%d" % (NAME4, lab.echo.port)
    named = [r for r in proxy.connects() if r.destination == wanted and r.answer == 200]
    assert named, "no CONNECT %s was answered 200: %s" % (wanted, saw)


# --- (b) a proxy that refuses names too: nothing is seen, and the class says the proxy rejected the tunnel ------------------


def test_a_socks5_proxy_that_refuses_names_too_is_a_proxy_that_rejects_the_tunnel(lab):
    proxy = lab.proxy("socks5", addresses=False, names=False)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen is None, "an exit was seen behind a proxy that tunnels to nothing: " + saw
    error = exit.seen_error
    assert isinstance(error, _geo.GeoTimezoneError), "no error of the measurement says why nothing was seen: " + saw
    assert error.kind == "proxy_rejected", "the class of the failure is %r, not proxy_rejected: %s" % (error.kind, saw)
    assert _geo._remedy("proxy_rejected", True) in str(error), "the advice of the class is not in the message: " + saw


def test_an_http_proxy_that_refuses_names_too_is_a_proxy_that_rejects_the_tunnel(lab):
    proxy = lab.proxy("http", addresses=False, names=False)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen is None, "an exit was seen behind a proxy that tunnels to nothing: " + saw
    error = exit.seen_error
    assert isinstance(error, _geo.GeoTimezoneError), "no error of the measurement says why nothing was seen: " + saw
    assert error.kind == "proxy_rejected", "the class of the failure is %r, not proxy_rejected: %s" % (error.kind, saw)
    assert _geo._remedy("proxy_rejected", True) in str(error), "the advice of the class is not in the message: " + saw


# --- (c) the control: a proxy that tunnels to addresses is measured by address and is never sent a name ----------------------


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_proxy_that_tunnels_to_addresses_is_measured_by_address_and_is_never_sent_a_name(lab, kind):
    proxy = lab.proxy(kind, addresses=True, names=False)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen_error is None, "the exit was not seen behind a proxy that tunnels to addresses: " + saw
    assert exit.v4 == EXIT4, "the IPv4 address of the exit is the one the literal echo reports: " + saw
    assert exit.seen == EXIT4, "the address a site sees is the IPv4 one (the IPv6 literal is unreachable): " + saw
    assert _geo.refusal_of(exit, True) is None, "a proxy that tunnels to addresses is not a refusal: " + saw
    opened = [r for r in proxy.connects() if r.destination == "127.0.0.1:%d" % lab.echo.port and r.answer == proxy.opened]
    assert opened, "the literal of the IPv4 echo was never tunnelled: " + saw
    names = [r for r in proxy.connects() if r.atyp == 3]
    assert not names, "a name was sent to a proxy that tunnels to addresses: %r; %s" % ([r.destination for r in names], saw)
    assert proxy.connects() and all(r.atyp in (1, 4) for r in proxy.connects()), "a destination was not a literal: " + saw

