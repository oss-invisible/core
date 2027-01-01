"""A SOCKS5 gateway with a UDP relay, and a STUN responder, on loopback.

For the tests of the UDP-exit measurement (`invisible_core._udp_exit`). Nothing
here touches the internet: the "STUN servers" are sockets on 127.0.0.1 that
only the relay can be asked to reach, and every address a test reports as an
exit is chosen by the test.

What a test can make the gateway do:

* ``associate_reply``  the reply code of UDP ASSOCIATE (0 = granted, 7 = command not supported);
* ``drop_first``       the relay silently drops the first N datagrams sent to EACH destination
                       (a lost first datagram, a lost second one...);
* ``silent``           the relay swallows everything (a firewall that drops UDP);
* ``user``/``password`` the gateway demands them (method 0x02); without them it offers only 0x00 and
                       answers 0xFF to a client that does not offer it;
* ``only_ports``       the relay forwards only the datagrams addressed to one of these ports and records, without forwarding, the
                       others (a provider that carries UDP to port 443 and to no other, as two of the proxies of the survey do);
* ``unspecified_bnd``  BND.ADDR of the grant is 0.0.0.0, so the client must use the address it
                       reached the proxy at;
* ``hold``             a ``threading.Event``: the relay receives and records a datagram but forwards it (and so
                       answers it) only once the event is set: a slow proxy, a slow host;
* ``close_after_associate``  the gateway closes the control connection right after granting the association;
* ``v6_destinations``  a map from a destination the client names by IPv6 literal (ATYP 4, a documentation address) to the
                       (host, port) of a ``FakeStun`` on 127.0.0.1 that answers for it; a datagram to any other IPv6 destination is
                       recorded and goes nowhere (a relay that cannot reach it). Without the map nothing is forwarded over IPv6.
* ``v4_destinations``  the IPv4 twin of ``v6_destinations`` (ATYP 1): when it is given, a datagram the client names by IPv4 literal goes to
                       the mapped (host, port) of a ``FakeStun`` on 127.0.0.1, an IPv4 destination not in the map is recorded and goes
                       nowhere (a test can name public literals without a datagram leaving loopback), and the reply is framed with the
                       address and port the client named. Without it (None) a datagram goes to the address the client named.

Everything it saw is kept: ``associates``, ``datagrams`` (destination, payload, as the relay received
them), ``credentials_seen``, and ``control_open_during_udp`` (was the TCP control connection still
open when a datagram came in: the association dies with it).

The relay reads on a thread of its own, so a datagram the product has already sent may not be in ``datagrams`` yet when
the product returns. A test that reads ``datagrams`` (or any other record) after the measurement waits first:
``wait_for_datagrams(n)`` or ``wait_until(predicate, what)``.
"""
from __future__ import annotations

import select
import socket
import struct
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

#: How long a test waits for the gateway's own thread to read what was already sent to it. It is a hang guard, not a
#: verdict: a healthy wait ends in microseconds, and a wait that runs out fails with what the gateway did see.
HANG_GUARD = 60

_MAGIC = b"\x21\x12\xa4\x42"


def _recv_exact(s: socket.socket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = s.recv(n - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


class FakeStun:
    """A UDP STUN server on loopback that answers every Binding request with
    ``mapped_ip``. ``wrong_txid`` answers with a transaction id that is not the
    request's; ``mode`` is ``xor`` (XOR-MAPPED-ADDRESS) or ``plain`` (MAPPED-ADDRESS). ``mapped_ip`` may be an IPv6
    address: the answer then carries family 2 and 16 address bytes."""

    def __init__(self, mapped_ip: str, mapped_port: int = 40000, *, mode: str = "xor",
                 wrong_txid: bool = False, answer: bool = True):
        self.mapped_ip, self.mapped_port = mapped_ip, mapped_port
        self.mode, self.wrong_txid, self.answer = mode, wrong_txid, answer
        self.requests = 0
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("127.0.0.1", 0))
        self.address: Tuple[str, int] = self._sock.getsockname()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                data, peer = self._sock.recvfrom(2048)
            except ConnectionResetError:
                continue   # Windows: a reply reached a client that had left; the next one is still answered
            except OSError:
                return
            if len(data) < 20 or data[0:2] != b"\x00\x01" or data[4:8] != _MAGIC:
                continue
            self.requests += 1
            if not self.answer:
                continue
            txid = data[8:20]
            if self.wrong_txid:
                txid = bytes(b ^ 0xFF for b in txid)
            v6 = ":" in self.mapped_ip
            ip = socket.inet_pton(socket.AF_INET6 if v6 else socket.AF_INET, self.mapped_ip)
            family = b"\x00\x02" if v6 else b"\x00\x01"
            if self.mode == "xor":
                key = _MAGIC + txid if v6 else _MAGIC   # the XOR key of an IPv6 address is the cookie and the transaction id
                attr = (struct.pack("!HH", 0x0020, 4 + len(ip)) + family
                        + struct.pack("!H", self.mapped_port ^ 0x2112)
                        + bytes(a ^ b for a, b in zip(ip, key)))
            else:
                attr = (struct.pack("!HH", 0x0001, 4 + len(ip)) + family
                        + struct.pack("!H", self.mapped_port) + ip)
            reply = b"\x01\x01" + struct.pack("!H", len(attr)) + _MAGIC + txid + attr
            try:
                self._sock.sendto(reply, peer)
            except OSError:
                return

    def close(self) -> None:
        self._sock.close()


#: What a test sends to `UdpGateway.relay_address` (SOCKS5 UDP framing, any destination) to know the relay has logged everything sent to it
#: before: one socket takes datagrams in the order they were sent. The relay logs it and does nothing else with it.
END_OF_THE_COUNT = b"end-of-the-count"


class UdpGateway:
    def __init__(self, *, associate_reply: int = 0, drop_first: int = 0, silent: bool = False,
                 user: Optional[str] = None, password: Optional[str] = None,
                 unspecified_bnd: bool = False, hold: Optional[threading.Event] = None,
                 close_after_associate: bool = False,
                 v6_destinations: Optional[Dict[Tuple[str, int], Tuple[str, int]]] = None,
                 v4_destinations: Optional[Dict[Tuple[str, int], Tuple[str, int]]] = None,
                 only_ports: Optional[Tuple[int, ...]] = None):
        self.hold, self.close_after_associate = hold, close_after_associate
        self.only_ports = only_ports
        self.v6_destinations = dict(v6_destinations or {})
        self.v4_destinations = None if v4_destinations is None else dict(v4_destinations)
        self.associate_reply, self.drop_first, self.silent = associate_reply, drop_first, silent
        self.user, self.password = user, password
        self.unspecified_bnd = unspecified_bnd
        #: 4 or 6: no answer of the other family is delivered to the client before the first answer of this one (they are held
        #: until then, in their order). ``None``: as they arrive. A test sets it when its verdict must read the answer of a
        #: family the exchange does not wait for to the end.
        self.first_family: Optional[int] = None
        self.associates = 0
        #: Where the relay of the last association listens: a test sends a marker there to know the relay has taken in everything
        #: sent before it (datagrams to one socket arrive in the order they were sent).
        self.relay_address: Optional[Tuple[str, int]] = None
        self.accepts = 0
        self.datagrams: List[Tuple[str, int, bytes]] = []
        self._read = threading.Condition()
        self.credentials_seen: List[Tuple[str, str]] = []
        self.control_open_during_udp: List[bool] = []
        self._per_destination: Dict[Tuple[str, int], int] = {}
        self._control_open = False
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(16)
        self.port: int = self._listener.getsockname()[1]
        self._closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    # --- what the test hands to the product ---
    @property
    def proxy(self) -> dict:
        out = {"server": "socks5://127.0.0.1:%d" % self.port}
        if self.user is not None:
            out.update(username=self.user, password=self.password)
        return out

    def close(self) -> None:
        self._closed = True
        try:
            self._listener.close()
        except OSError:
            pass

    def wait_until(self, predicate: Callable[[List[Tuple[str, int, bytes]]], bool], what: str,
                   hang_guard: float = HANG_GUARD) -> None:
        """Block until ``predicate(datagrams)`` holds on what the relay has read so far. The bound is a hang guard
        only; if it runs out the test fails and says what the gateway had read."""
        end = time.monotonic() + hang_guard
        with self._read:
            while not predicate(list(self.datagrams)):
                left = end - time.monotonic()
                if left <= 0:
                    raise AssertionError("the gateway never read %s; it read %d datagram(s): %r"
                                         % (what, len(self.datagrams), [(h, p) for h, p, _ in self.datagrams]))
                self._read.wait(left)

    def wait_for_datagrams(self, n: int, hang_guard: float = HANG_GUARD) -> None:
        """Block until the relay has read at least ``n`` datagrams."""
        self.wait_until(lambda d: len(d) >= n, "%d datagram(s)" % n, hang_guard)

    def __enter__(self) -> "UdpGateway":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # --- the TCP side ---
    def _accept(self) -> None:
        while not self._closed:
            try:
                conn, _ = self._listener.accept()
            except OSError:
                return
            self.accepts += 1
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _greet(self, c: socket.socket) -> bool:
        ver, n = _recv_exact(c, 2)
        methods = _recv_exact(c, n)
        if ver != 5:
            return False
        if self.user is not None:
            if 2 not in methods:
                c.sendall(b"\x05\xff")
                return False
            c.sendall(b"\x05\x02")
            _recv_exact(c, 1)
            u = _recv_exact(c, _recv_exact(c, 1)[0]).decode()
            p = _recv_exact(c, _recv_exact(c, 1)[0]).decode()
            self.credentials_seen.append((u, p))
            ok = (u, p) == (self.user, self.password)
            c.sendall(b"\x01" + (b"\x00" if ok else b"\x01"))
            return ok
        if 0 not in methods:
            c.sendall(b"\x05\xff")
            return False
        c.sendall(b"\x05\x00")
        return True

    def _handle(self, c: socket.socket) -> None:
        handed = False   # the relay of an association closes itself, after it has read what the client sent (see ``_associate``)
        try:
            if not self._greet(c):
                return
            _ver, cmd, _rsv, atyp = _recv_exact(c, 4)
            if atyp == 1:
                _recv_exact(c, 4)
            elif atyp == 4:
                _recv_exact(c, 16)
            else:
                _recv_exact(c, _recv_exact(c, 1)[0])
            _recv_exact(c, 2)
            if cmd == 3:
                handed = self._associate(c)
            else:
                c.sendall(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
        except (OSError, ConnectionError):
            pass
        finally:
            if not handed:
                self._control_open = False
            try:
                c.close()
            except OSError:
                pass

    # --- the UDP side ---
    def _forward_when_released(self, out: socket.socket, payload: bytes, to: Tuple[str, int]) -> None:
        self.hold.wait()
        try:
            out.sendto(payload, to)
        except OSError:
            pass

    def _associate(self, c: socket.socket) -> bool:
        """Serves one association until the control connection ends; True when the relay is left to close itself (``_control_open`` is its to turn off)."""
        self.associates += 1
        if self.associate_reply != 0:
            c.sendall(b"\x05" + bytes([self.associate_reply]) + b"\x00\x01\x00\x00\x00\x00\x00\x00")
            return False
        relay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        relay.bind(("127.0.0.1", 0))
        out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        out.bind(("127.0.0.1", 0))
        client: List[Optional[Tuple[str, int]]] = [None]
        # where an answer came from -> the IPv6 (or, with ``v4_destinations``, IPv4) literal the client named for it (its reply is framed with that address)
        named_by: Dict[Tuple[str, int], Tuple[str, int]] = {}
        bnd = "0.0.0.0" if self.unspecified_bnd else "127.0.0.1"
        self.relay_address = relay.getsockname()
        self._control_open = True
        c.sendall(b"\x05\x00\x00\x01" + socket.inet_aton(bnd) + struct.pack("!H", relay.getsockname()[1]))

        if self.close_after_associate:
            # Closed before any thread reads the relay: a datagram the product sends there is never answered. (With the threads
            # running first, a request could reach the STUN server and its answer come back before the close: a race.)
            relay.close()
            out.close()
            return False

        closing = threading.Event()   # the control connection ended: what the client sent before is read, then the relay closes
        wake_reader, wake_writer = socket.socketpair()   # written when ``closing`` is set, so the reader wakes on that event

        def inbound() -> None:
            try:
                _read_the_relay()
            finally:
                closing.wait()   # whatever ended the reading, the sockets live as long as the control connection
                relay.close()
                out.close()
                wake_reader.close()
                wake_writer.close()
                self._control_open = False

        def _read_the_relay() -> None:
            relay.setblocking(False)   # a read that would block is an EMPTY buffer: with ``closing`` set, everything the client sent has been read
            while True:
                select.select([relay, wake_reader], [], [])
                try:
                    d, peer = relay.recvfrom(65536)
                except BlockingIOError:
                    if closing.is_set():
                        return
                    continue
                except ConnectionResetError:
                    continue   # Windows: a reply reached a client that had left
                except OSError:
                    return
                if len(d) < 10 or d[0:3] != b"\x00\x00\x00" or d[3] not in (1, 4):
                    continue
                if d[3] == 4:
                    if len(d) < 22:
                        continue
                    host, dport, payload = socket.inet_ntop(socket.AF_INET6, d[4:20]), struct.unpack("!H", d[20:22])[0], d[22:]
                    target = self.v6_destinations.get((host, dport))
                else:
                    host, dport, payload = socket.inet_ntoa(d[4:8]), struct.unpack("!H", d[8:10])[0], d[10:]
                    target = (host, dport) if self.v4_destinations is None else self.v4_destinations.get((host, dport))
                    if payload == END_OF_THE_COUNT:
                        # A test's own marker: logged, and it is neither the client (the replies go to the product) nor forwarded.
                        self.datagrams.append((host, dport, payload))
                        continue
                self.control_open_during_udp.append(self._control_open)
                client[0] = peer
                with self._read:
                    self.datagrams.append((host, dport, payload))
                    self._read.notify_all()
                seen = self._per_destination.get((host, dport), 0) + 1
                self._per_destination[(host, dport)] = seen
                if self.silent or seen <= self.drop_first or target is None:
                    continue
                if self.only_ports is not None and dport not in self.only_ports:
                    continue      # recorded above, goes nowhere: this relay carries UDP to those ports only
                if d[3] == 4 or self.v4_destinations is not None:
                    named_by[target] = (host, dport)
                if self.hold is not None:
                    # Recorded now, forwarded when the event is set (a thread each: the relay goes on receiving).
                    threading.Thread(target=self._forward_when_released, args=(out, payload, target),
                                     daemon=True).start()
                    continue
                try:
                    out.sendto(payload, target)
                except OSError:
                    pass

        def outbound() -> None:
            first_atyp = {4: 1, 6: 4}.get(self.first_family)   # the ATYP that goes first; None once it has gone
            held: List[bytes] = []
            while True:
                try:
                    d, src = out.recvfrom(65536)
                except ConnectionResetError:
                    continue   # Windows: a datagram reached a destination that had left
                except OSError:
                    return
                if client[0] is None:
                    continue
                named = named_by.get((src[0], src[1]))
                if named is not None:
                    v6_named = ":" in named[0]
                    hdr = (b"\x00\x00\x00\x04" if v6_named else b"\x00\x00\x00\x01") \
                        + socket.inet_pton(socket.AF_INET6 if v6_named else socket.AF_INET, named[0]) + struct.pack("!H", named[1])
                else:
                    hdr = b"\x00\x00\x00\x01" + socket.inet_aton(src[0]) + struct.pack("!H", src[1])
                if first_atyp is not None and hdr[3] != first_atyp:
                    held.append(hdr + d)
                    continue
                first_atyp = None
                for datagram in [hdr + d] + held:
                    try:
                        relay.sendto(datagram, client[0])
                    except OSError:
                        pass
                held.clear()

        threading.Thread(target=inbound, daemon=True).start()
        threading.Thread(target=outbound, daemon=True).start()
        try:  # the association lives as long as the control connection
            c.settimeout(None)
            while c.recv(1024):
                pass
        except OSError:
            pass
        finally:
            # A client that sends its datagrams and closes at once (the measurement answers on the first reply and closes the control
            # connection) has its datagrams in the buffer of the relay, and the thread that reads them may not have run yet: the relay
            # is closed by that thread after it has read them all, never before (it reads what the client sent while the control was open).
            wake_writer.send(b"x")   # before ``set``: the reader closes this pair only after it sees ``closing``
            closing.set()
        return True
