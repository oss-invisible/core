"""Reads the end of a connection the peer closes, with a hang guard that makes the test fail by assertion instead of hanging."""
from __future__ import annotations

import socket


def read_end_of_stream(sock: socket.socket, hang_guard: float = 10) -> bytes | None:
    """Read one byte of ``sock`` (``b""`` is the end of the stream the peer closed). The bound is a hang guard only, as in ``UdpGateway.wait_until``:
    when it runs out nothing came and this returns None, so the test that reads the end fails with its assertion instead of hanging."""
    sock.settimeout(hang_guard)
    try:
        return sock.recv(1)
    except TimeoutError:
        return None
