"""The probes of the exit speak to the user's proxy in the form the browser of the session uses, never in the form of the Python libraries.

A proxy that refuses a form Firefox never sends must refuse neither the browser nor the probe, so the bytes are compared with the ones of
the retail code: the ``CONNECT`` of ``nsHttpConnection::MakeConnectString`` (``netwerk/protocol/http/nsHttpConnection.cpp``) and the SOCKS5
greeting of ``nsSOCKSSocketInfo::WriteV5AuthRequest`` (``netwerk/socket/nsSOCKSIOLayer.cpp``).
"""
from __future__ import annotations

import base64
import socket
import threading
import time

import pytest
import socks

from invisible_core import _geo, _udp_exit
from invisible_core._proxy import parse_proxy
from invisible_core.constants import USER_AGENT

pytestmark = pytest.mark.timeout(60)

_HTTP_GET = _geo._http_get   # the real one, taken before the hermetic fixture of conftest replaces it: the proxy here is on loopback


class _Recorder:
    """A proxy that keeps the first bytes each connection sends it and answers with ``replies``, one per message read."""

    def __init__(self, *replies: bytes) -> None:
        self.replies = replies
        self.received: list = []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        connection, _ = self.listener.accept()
        with connection:
            for reply in self.replies:
                self.received.append(connection.recv(4096))
                connection.sendall(reply)

    def close(self) -> list:
        self.thread.join()
        self.listener.close()
        return self.received


def _expected(authority: str, authorization: str = "") -> bytes:
    lines = [f"CONNECT {authority} HTTP/1.1", f"User-Agent: {USER_AGENT}", "Proxy-Connection: keep-alive", "Connection: keep-alive",
             f"Host: {authority}"]
    if authorization:
        lines.append(f"Proxy-Authorization: {authorization}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")


_BASIC = "Basic " + base64.b64encode(b"user:secret").decode("ascii")


def _bounds(**kwargs):
    # the budget is one the product uses; a hang is the pytest timeout's
    return _geo._Bounds(5, 5, time.monotonic() + _geo._IPV6_PROBE_BUDGET, connect_by_http=True, **kwargs)


@pytest.mark.parametrize("url, authority", [("https://192.0.2.1:443/t", "192.0.2.1:443"), ("https://echo.invalid/t", "echo.invalid:443"),
                                            ("https://[2001:db8::1]:443/t", "[2001:db8::1]:443")])
@pytest.mark.parametrize("credentials, authorization", [("", ""), ("user:secret@", _BASIC)])
def test_the_connect_of_the_probe_on_443_is_the_one_of_the_browser(url, authority, credentials, authorization):
    proxy = _Recorder(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
    address = f"http://{credentials}127.0.0.1:{proxy.port}"
    with pytest.raises(Exception, match="Tunnel connection failed: 403 Forbidden"):
        _HTTP_GET(url, {"http": address, "https": address}, _bounds())
    assert proxy.close() == [_expected(authority, authorization)]


@pytest.mark.parametrize("credentials, authorization", [({}, ""), ({"username": "user", "password": "secret"}, _BASIC)])
def test_the_connect_of_the_probe_on_80_is_the_one_of_the_browser(credentials, authorization):
    proxy = _Recorder(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
    endpoint = parse_proxy({"server": f"http://127.0.0.1:{proxy.port}", **credentials})
    with pytest.raises(OSError):
        _geo._connect_to_port_80(endpoint, "192.0.2.1", "/", _bounds(), False)
    assert proxy.close() == [_expected("192.0.2.1:80", authorization)]


_OPENS = [b"HTTP/1.1 200 OK", b"HTTP/2.0 200 OK", b"HTTP/1.0 200 Connection established", b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK"]
_OPENS_NOT = [b"HTTP/1.1 204 No Content", b"HTTP/1.1 201 Created", b"HTTP/2.0 403 Forbidden", b"HTTP/1.1 101 Switching Protocols", b"nonsense"]


def _on_443(proxy):
    address = f"http://127.0.0.1:{proxy.port}"
    with pytest.raises(Exception) as failed:
        _HTTP_GET("https://192.0.2.1:443/t", {"http": address, "https": address}, _bounds())
    return str(failed.value)


@pytest.mark.parametrize("status", _OPENS)
def test_a_tunnel_to_443_opens_on_200_whatever_the_version(status):
    proxy = _Recorder(status + b"\r\n\r\n", b"not TLS")
    failed = _on_443(proxy)
    assert "Tunnel connection failed" not in failed
    received = proxy.close()
    assert received[1][:2] == b"\x16\x03", "the client did not begin TLS through the tunnel"


@pytest.mark.parametrize("status", _OPENS_NOT)
def test_a_tunnel_to_443_opens_on_no_other_answer(status):
    proxy = _Recorder(status + b"\r\n\r\n")
    assert "Tunnel connection failed" in _on_443(proxy)
    proxy.close()


@pytest.mark.parametrize("status", _OPENS)
def test_a_tunnel_to_80_opens_on_200_whatever_the_version(status):
    proxy = _Recorder(status + b"\r\n\r\n", b"HTTP/1.1 301 Moved Permanently\r\n\r\n")
    endpoint = parse_proxy({"server": f"http://127.0.0.1:{proxy.port}"})
    assert _geo._connect_to_port_80(endpoint, "192.0.2.1", "/", _bounds(), False) == 301
    proxy.close()


@pytest.mark.parametrize("status", _OPENS_NOT)
def test_a_tunnel_to_80_opens_on_no_other_answer(status):
    proxy = _Recorder(status + b"\r\n\r\n")
    endpoint = parse_proxy({"server": f"http://127.0.0.1:{proxy.port}"})
    with pytest.raises(OSError, match="Tunnel connection failed"):
        _geo._connect_to_port_80(endpoint, "192.0.2.1", "/", _bounds(), False)
    proxy.close()


_SOCKS = [
    pytest.param("", "", [b"\x05\x01\x00"], id="no-credentials"),
    pytest.param("", "secret", [b"\x05\x01\x00"], id="password-only"),
    pytest.param("user", "secret", [b"\x05\x01\x02", b"\x01\x04user\x06secret"], id="both"),
    pytest.param("user", "", [b"\x05\x01\x02", b"\x01\x04user\x00"], id="username-only"),
]


def _replies(username: str, last: bytes) -> list:
    return ([b"\x05\x02", b"\x01\x00"] if username else [b"\x05\x00"]) + [last]


@pytest.mark.parametrize("username, password, greeting", _SOCKS)
def test_the_socks5_greeting_of_a_tcp_probe_is_the_one_of_the_browser(username, password, greeting):
    proxy = _Recorder(*_replies(username, b"\x05\x02\x00\x01" + bytes(6)))
    options = {"proxy_host": "127.0.0.1", "proxy_port": proxy.port, "socks_version": socks.SOCKS5, "rdns": True,
               "username": username or None, "password": password or None}
    with pytest.raises(socks.GeneralProxyError, match="0x02"):
        _geo._open_through_socks(options, ("192.0.2.1", 443), 5, None, None, None, lambda sock: None)
    assert proxy.close() == greeting + [b"\x05\x01\x00\x01\xc0\x00\x02\x01\x01\xbb"]


@pytest.mark.parametrize("username, password, greeting", _SOCKS)
def test_the_socks5_greeting_of_the_udp_probe_is_the_one_of_the_browser(username, password, greeting):
    proxy = _Recorder(*_replies(username, b"\x05\x07\x00\x01" + bytes(6)))
    endpoint = parse_proxy({"server": f"socks5://127.0.0.1:{proxy.port}", "username": username, "password": password})
    with socket.create_connection(("127.0.0.1", proxy.port)) as control:
        with pytest.raises(_udp_exit._Refused):
            _udp_exit._associate(control, endpoint, _udp_exit._Budget(5))
    assert proxy.close() == greeting + [b"\x05\x03\x00\x01" + bytes(6)]
