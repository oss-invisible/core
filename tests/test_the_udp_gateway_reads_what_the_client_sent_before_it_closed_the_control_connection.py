"""The relay of the laboratory's SOCKS5 gateway reads every datagram the client sent before it closed the control connection.

The measurement of the UDP exit sends its datagrams to every server in one go and answers on the first reply, then closes the control connection;
the datagrams it sent are in the buffer of the relay, and the thread of the gateway that reads them may not have run yet. The relay used to be closed
with the control connection, and the datagram that was not read yet was lost: round 50766050392 (Linux, Python 3.14) read one datagram of two
(``the gateway never read a datagram to each of ...``, tests/_udp_gateway.py:178).

Here the order is made, not waited for: the reading thread is held (the test holds the lock the thread takes to record a datagram), two datagrams are
in the relay, the control connection is closed and the test reads the end of the gateway's side of it, and only then is the thread let go.
"""
from __future__ import annotations

import socket
import struct

import pytest

from _udp_gateway import UdpGateway

pytestmark = [pytest.mark.timeout(60)]

SERVERS = [("203.0.113.7", 3478), ("203.0.113.8", 3478)]


def _associate(port: int) -> tuple[socket.socket, tuple[str, int]]:
    control = socket.create_connection(("127.0.0.1", port))
    control.sendall(b"\x05\x01\x00")
    assert control.recv(2) == b"\x05\x00"
    control.sendall(b"\x05\x03\x00\x01" + socket.inet_aton("0.0.0.0") + struct.pack("!H", 0))
    reply = b""
    while len(reply) < 10:
        reply += control.recv(10 - len(reply))
    assert reply[1] == 0, reply
    return control, (socket.inet_ntoa(reply[4:8]), struct.unpack("!H", reply[8:10])[0])


def test_a_datagram_the_client_sent_before_closing_the_control_connection_is_read_after_it():
    with UdpGateway(silent=True) as gw:   # it records what it reads and forwards nothing
        control, relay = _associate(gw.port)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            with gw._read:   # the reading thread cannot record a datagram while the test holds this
                for host, port in SERVERS:
                    udp.sendto(b"\x00\x00\x00\x01" + socket.inet_aton(host) + struct.pack("!H", port) + b"x" * 20, relay)
                control.shutdown(socket.SHUT_WR)   # the client closes the control connection ...
                control.settimeout(10)   # a hang guard only: the event is the end of the stream, which arrives at once when the gateway closes its side
                try:
                    end = control.recv(1)
                except TimeoutError:
                    end = None
                # ... and the gateway has closed its side: it has seen the end, the reading thread is still held. A gateway that waits for the
                # reading thread before it closes (the relay closed with the control connection) sends nothing: the test says so, it does not hang.
                assert end == b"", "the gateway did not close its side of the control connection while the reading thread was held (it waited for the reading thread)"
            gw.wait_until(lambda d: {(h, p) for h, p, _ in d} >= set(SERVERS), "a datagram to each of %s" % SERVERS, hang_guard=10)
        finally:
            udp.close()
            control.close()
