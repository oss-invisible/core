"""Where a SOCKS5 proxy's UDP leaves from, MEASURED, and told to the engine as the road of the exit.

A page behind a proxy that grants SOCKS5 UDP ASSOCIATE, but whose UDP leaves from an address other than the TCP
exit, sees a server-reflexive candidate that is not the address of its HTTP: the classic leak. A home line has ONE
address PER FAMILY. So the exit measurement the core already makes for the TCP side (:func:`invisible_core._geo.measure_exit`:
the addresses a site sees, one fact, :class:`invisible_core._exit.Exit`) also measures the UDP side through the same proxy,
beside the echoes. The answer is the UDP VERDICT of the exit (:attr:`invisible_core._exit.Exit.udp_verdict`), one of

    ``coherent``    the relay carries EVERY family the exit has (a STUN Binding response came back for it) with the SAME
                    address as the exit's, carries no family the exit lacks, and carries at least one
    ``no``          the proxy refused UDP (ASSOCIATE refused, or the method refused), or the relay shows a family the exit
                    does not have, lacks one it does have, or shows another address (a dual-stack network that filters
                    UDP over one family is this)
    ``unmeasured``  the schedule of the exchange ended with no response, the control connection closed, or an error
                    before the answer
    (None)          not a SOCKS5 proxy: nothing measured

It travels to the engine as the ``udp`` of the ROAD of the exit (:meth:`invisible_core._exit.Exit.to_road`), in the field ``road`` of
``Browser.setBrowserProxy``, ``Browser.setContextProxy`` and ``Browser.setNoBrowserProxy``: ``whole`` when the verdict is ``coherent``
(or when there is no proxy), ``none`` for anything else. The engine acts on ``coherent`` alone, that is, on ``whole``; ``no`` and
``unmeasured`` are both "a router that drops UDP". The distinction stays in the verdict, for the report: a silence is not a refusal.
``udp`` of the road says what the road of the datagrams does, not that the UDP was measured. This core speaks only to an engine
that declares ``road``: an engine that does not declare it refuses these commands. A proxy goes to
the engine with its FINAL verdict, never with a promise of one (a page could see the hold).

NO DEADLINE OF OUR OWN
----------------------
A page must see a server-reflexive candidate or not depending on the proxy, never on the speed of the host that
measured it. Until 70.83.0 the measurement had a wall-clock budget of three seconds of its own: a host that took longer
to reach the proxy (a loaded runner, a slow first connection) read the same proxy as ``unmeasured`` and the page saw no
srflx. Now the exchange ends only by one of

* an answer (a Binding success: ``coherent`` or ``no``),
* a refusal (ASSOCIATE or the method refused: ``no``),
* the control connection closing (the association dies with it: ``unmeasured``),
* the schedule of nICEr, the STUN client of the engine (:func:`nicer_schedule`: the time Firefox itself gives a STUN
  server, 11.1 s): no response by then is the answer Firefox itself would get (``unmeasured``).

The verdict is an object (:class:`UdpVerdict`) that is final or not yet. WHAT A PAGE CAN SEE NEVER DEPENDS ON THE WAIT:
a launch (``prepare_session_geo``) and a context given a proxy (``Browser.new_context``) wait for the final value and
only then send the proxy, with it, to the engine. There is no value for "still running" on the pipe and no command that
completes a declaration later: the road of a command is that of an :class:`Exit`, which only exists once measured.

Within one browser the exit of a proxy endpoint, verdict included, is kept (:class:`ExitCache`, held by the ``Browser``, gone
with it): only the first context with that proxy pays the wait, and every fact that context shows a page (its zone, language
and position, its IPv6 and its UDP verdict) comes from that one measurement (:func:`context_exit`).

The measurement is pure sockets (no third-party code), and it never resolves a name on the host: the STUN servers
are IP LITERALS. (The proxy itself is reached the way the TCP discovery reaches it.) The credentials are used on the
socket and nowhere else: not logged, not in the environment, not on a command line.

How it asks, and why
--------------------
TCP connect to the proxy, the greeting (one method, 0x02 with a username and 0x00 without, as Firefox), UDP ASSOCIATE
(CMD 0x03, DST 0.0.0.0:0), then a STUN Binding request (RFC 5389/8489: the 20-byte header, the magic cookie
0x2112A442, a random 96-bit transaction id, no attributes) wrapped in the SOCKS5 UDP header (RSV 0x0000, FRAG 0x00,
ATYP 0x01 and an IPv4 address, or ATYP 0x04 and an IPv6 one, then the port) and sent to the relay. The control connection stays open for the whole exchange: the
association dies with it.

RETRANSMISSION is nICEr's (:func:`nicer_schedule`): at 0, 100, 300, 700, 1500, 3100 and 6300 ms, the same transaction
id each time, so a lost first datagram still gives ``coherent``. EVERY transmission goes to EVERY server, and not
alternately: alternating would give each server fewer transmissions and a dead server would cost a round; sending to
all gives each transmission an independent chance per server (a server down, a datagram lost, one anycast site slow). The
transaction id is per server and constant across retransmissions, so a reply says which server it came from and a
duplicate is harmless. The clock of the schedule starts with the exchange, connect and handshake included: what is due
while the association is not made goes out ONCE when it is (the engine holds its datagrams the same way). The exchange
ends at the end of nICEr's schedule, 11.1 s after it began, if nothing ended it before.

PER FAMILY. The exchange asks a STUN server by IPv4 literal (ATYP 1) and a STUN server by IPv6 literal (ATYP 4) in the SAME
association, and keeps the mapped address each family gave. It ends when every family the exit has (and a server was asked
for) has answered, or at the end of the schedule: a relay that carries IPv4 only behind an exit with IPv6 therefore costs the
whole schedule, and answers ``no``. The comparison is on the address after ``ipaddress`` normalisation
(an IPv4-mapped IPv6 result never equals either family).
A family is answered when ANY server of that family answers, on any port, so a server the relay does not carry (a port it drops)
costs nothing once another server of the family has answered.

THE SERVERS ARE AN EXPLICIT PARAMETER OF THE LAUNCH, never an environment variable and never a browser declaration.
:data:`DEFAULT_STUN_SERVERS` are the defaults; ``udp_stun_servers`` (a list of ``"ip:port"`` IPv4 literals and
``"[ipv6]:port"`` IPv6 literals) overrides them, and
is how a hermetic test points the measurement at a fake STUN only the relay can reach. It is a keyword of
``prepare_session_geo``, ``build_launch_plan``, ``get_default_stealth_prefs``, ``invisible_core.juggler.launch`` and, in the
Playwright wrapper, of ``InvisiblePlaywright(...)`` and ``launch_server(...)``, which keep it on the session so the
launch and every later ``new_context(proxy=...)`` measure with the SAME list. A name, an unbracketed IPv6 literal or a bad
port raises ``ValueError`` naming ``udp_stun_servers``. The list is the Python process's alone: the environment, the argv,
the pipe and the prefs of the browser never carry it.
"""
from __future__ import annotations

import copy
import ipaddress
import logging
import os
import select
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from ._exit import Exit, UdpProbe, udp_verdict_of
from ._proxy import UDP_EXIT_VALUES, ProxyEndpoint, parse_proxy, road_of
from ._waits import about_to_wait

log = logging.getLogger(__name__)

#: The STUN servers asked when the launch names none, in the form the ``udp_stun_servers`` parameter takes (``"ip:port"`` and
#: ``"[ipv6]:port"``: an IP literal and a port, the core never resolves a name). The first three are the two public anycast IPv4
#: prefixes and the IPv6 address of the second operator's STUN name, on port 3478, the port the operator documents: the two IPv4
#: prefixes are different, so a lost datagram, a slow site or one prefix refused by the proxy's network does not make the
#: measurement blind. The last two are the IPv4 address of the operator's STUN name and the same IPv6 address, on port 443, for a
#: relay that carries UDP to port 443 only (a class of providers seen in the survey of real proxies). The 443 entries are an
#: addition, never a substitute. Source and date of verification are recorded in the study notes (invisible_WebRTC/notes), not
#: here. The addresses are not guaranteed by their operator: if the 443 entries stop answering, the measurement gives what it gave
#: without them, and a change makes the answer ``unmeasured`` or ``no``, never a wrong ``coherent``.
DEFAULT_STUN_SERVERS: Tuple[str, ...] = ("141.101.90.1:3478", "162.159.207.1:3478", "[2606:4700:49::]:3478",
                                         "162.159.207.0:443", "[2606:4700:49::]:443")

# ── the schedule: nICEr's, not ours ─────────────────────────────────────────
#: The STUN client of the engine (nICEr, `stun_client_ctx.cpp`, read at engine commit 2f8d1d70a7) retransmits a Binding
#: request on a timer that starts at ``rto_ms`` (100: the registry key of the retransmission timeout is never set) and
#: is multiplied by ``retransmission_backoff_factor`` (2.0) after every transmission, up to ``maximum_transmits`` (7:
#: `mStunClientMaxTransmits` in `nricectx.h`, the default of the pref); after the last transmission it waits another
#: ``maximum_transmits_timeout_ms`` (16 * rto) and gives up (`NR_STUN_CLIENT_STATE_TIMED_OUT`). The four numbers are
#: copied from there, with their names; a change of those lines of the engine is a change of these.
NICER_RTO_MS = 100
NICER_BACKOFF = 2.0
NICER_MAX_TRANSMITS = 7
NICER_FINAL_FACTOR = 16


def nicer_schedule(rto_ms: float = NICER_RTO_MS, backoff: float = NICER_BACKOFF,
                   max_transmits: int = NICER_MAX_TRANSMITS,
                   final_factor: float = NICER_FINAL_FACTOR) -> Tuple[Tuple[float, ...], float]:
    """When nICEr transmits a Binding request and when it gives up, in seconds from the first transmission: the timer
    of `nr_stun_client_send_request` after each transmission and the check of `nr_stun_client_timer_expired_cb`, as is."""
    sends = [0.0]
    elapsed_ms = 0.0
    timeout_ms = 0.0
    for sent in range(1, max_transmits + 1):
        if sent >= max_transmits:
            timeout_ms += final_factor * rto_ms          # the final timeout, after the last transmission
        elif timeout_ms:
            timeout_ms *= backoff                        # exponential backoff
        else:
            timeout_ms = rto_ms                          # the initial timeout
        elapsed_ms += timeout_ms
        if sent < max_transmits:
            sends.append(round(elapsed_ms / 1000.0, 6))
    return tuple(sends), round(elapsed_ms / 1000.0, 6)


#: When each round of the request is sent, in seconds from the start of the exchange, and when the exchange ends.
SCHEDULE, END = nicer_schedule()

#: The values of the UDP verdict.
VALUES = UDP_EXIT_VALUES
#: The final ones: what a verdict becomes.
FINAL_VALUES = UDP_EXIT_VALUES

_MAGIC = b"\x21\x12\xa4\x42"
_BINDING_REQUEST = b"\x00\x01\x00\x00" + _MAGIC
_BINDING_SUCCESS = 0x0101
_MAPPED_ADDRESS = 0x0001
_XOR_MAPPED_ADDRESS = 0x0020

Server = Tuple[str, int]


# ── the servers ─────────────────────────────────────────────────────────────
def _server(entry: Any) -> Server:
    """One server, from ``"ip:port"`` (IPv4), ``"[ipv6]:port"`` or from an ``(ip, port)`` pair; an IP literal and a port, or
    ValueError. An IPv6 literal in the text form is bracketed, so that its port is told from its groups."""
    try:
        if isinstance(entry, str):
            text = entry.strip()
            if text.startswith("["):
                host, close, rest = text[1:].partition("]")
                if not close or not rest.startswith(":"):
                    raise ValueError("no port")
                port_text = rest[1:]
            else:
                host, sep, port_text = text.rpartition(":")
                if not sep:
                    raise ValueError("no port")
                if ":" in host:
                    raise ValueError("an IPv6 literal is written in brackets")
            port = int(port_text)
        else:
            host, port = entry
            port = int(port)
        address = ipaddress.ip_address(host)
        if not 1 <= port <= 65535:
            raise ValueError("port outside 1-65535")
    except (ValueError, TypeError) as exc:
        raise ValueError(
            "udp_stun_servers: %r is not an IP literal with a port (\"ip:port\" for IPv4, \"[ipv6]:port\" for IPv6), the "
            "forms the STUN servers are given in: %s" % (entry, exc))
    return str(address), port


def server_text(server: Server) -> str:
    """A server in the text form ``udp_stun_servers`` takes: ``"ip:port"``, or ``"[ipv6]:port"`` for an IPv6 literal."""
    host, port = server
    return "[%s]:%d" % (host, port) if ":" in host else "%s:%d" % (host, port)


def stun_servers(udp_stun_servers: Optional[Sequence[Any]] = None) -> Tuple[Server, ...]:
    """The STUN servers the measurement asks: the ``udp_stun_servers`` parameter of the launch (``"ip:port"`` IPv4 and
    ``"[ipv6]:port"`` IPv6 literals, validated: a name or a bad port raises ValueError naming the parameter), else
    :data:`DEFAULT_STUN_SERVERS`.
    ``None`` means the defaults; an EMPTY list is refused (it would measure nothing and say so late)."""
    if udp_stun_servers is None:
        return tuple(_server(entry) for entry in DEFAULT_STUN_SERVERS)
    if isinstance(udp_stun_servers, str):
        raise ValueError("udp_stun_servers: give a list of \"ip:port\" strings, not one string")
    servers = tuple(_server(entry) for entry in udp_stun_servers)
    if not servers:
        raise ValueError("udp_stun_servers: the list is empty; pass None for the defaults")
    return servers


# ── the exchange ────────────────────────────────────────────────────────────
#: How often an exchange that has an answer and does not yet know the exit looks again (seconds): the exit is told to it by
#: :meth:`PendingMeasurement.exit_is` from another thread, and no socket event says so.
_POLL = 0.05

#: Which families the exit has, as the probe is told (``None`` while it is not known yet).
Wanted = Callable[[], Optional[FrozenSet[int]]]


def _family(address: str) -> int:
    return 6 if ":" in address else 4


class LookupFailed(tuple):
    """What the lookup of the name of a proxy gives when it fails (``invisible_core._geo._proxy_addresses``): the name itself as the only
    element, which is what that function answered before it kept the error, and the ``error`` the resolver gave, kept as it came. Whoever
    connects to the addresses of a measure (:func:`connect_in_turn`) never takes the name of this tuple for an address: it raises the error,
    without asking the resolver again."""

    error: BaseException

    def __new__(cls, name: str, error: BaseException) -> "LookupFailed":
        found = super().__new__(cls, (name,))
        found.error = error
        return found


def connect_in_turn(addresses: Sequence[str], connect: Callable[[str], socket.socket], family: int = socket.AF_UNSPEC) -> socket.socket:
    """The socket ``connect(address)`` opens at the first of ``addresses`` whose TCP connection opens, the addresses of the name of a proxy
    looked up ONCE (the same rule as ``socket.create_connection`` and ``urllib3`` (``util/connection.py``) apply to the addresses of a name:
    in the order the system gave them, the next one only when the connection to the previous one failed, each with the timeout ``connect``
    gives it, and the error of the last one when none opens). ``family`` keeps the addresses of one family (``socket.AF_INET`` or
    ``socket.AF_INET6``; ``socket.AF_UNSPEC``: all), as ``urllib3`` does for a host that cannot use the other.

    ``addresses`` of a lookup that failed (:class:`LookupFailed`) raises that error, a copy of it, and opens nothing: the resolver is
    asked once per measure, whether it answers or not."""
    if isinstance(addresses, LookupFailed):
        raise copy.copy(addresses.error)
    error: Optional[OSError] = None
    for address in addresses:
        if family != socket.AF_UNSPEC and (":" in address) != (family == socket.AF_INET6):
            continue
        try:
            return connect(address)
        except OSError as exc:
            error = exc
    if error is None:
        raise OSError("getaddrinfo returns an empty list")
    raise error


def _monotonic() -> float:
    """The clock of the exchange: one name, so that a test can move it."""
    return time.monotonic()


class _Budget:
    """The end of the exchange: ``seconds`` after it began (the end of nICEr's schedule, see :data:`END`)."""

    def __init__(self, seconds: float) -> None:
        self.start = _monotonic()
        self.end = self.start + seconds

    def left(self) -> float:
        return self.end - _monotonic()


def _read(sock: socket.socket, n: int, budget: _Budget) -> bytes:
    data = b""
    while len(data) < n:
        left = budget.left()
        if left <= 0:
            raise TimeoutError("end of the schedule")
        sock.settimeout(left)
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


class _Refused(Exception):
    """The proxy said no to UDP: a reply code other than 0, or no method it accepts."""


def _associate(ctl: socket.socket, endpoint: ProxyEndpoint, budget: _Budget) -> Tuple[str, int]:
    """Greeting, authentication and UDP ASSOCIATE on the control connection; the relay's (address, port)."""
    user = endpoint.username.encode("utf-8")
    password = endpoint.password.encode("utf-8")
    method = 0x02 if user else 0x00   # ONE method, as Firefox offers it (nsSOCKSIOLayer.cpp, WriteV5AuthRequest)
    ctl.settimeout(max(budget.left(), 0.001))
    ctl.sendall(bytes([0x05, 0x01, method]))
    version, chosen = _read(ctl, 2, budget)
    if version != 5:
        raise ValueError("not a SOCKS5 proxy")
    if chosen != method:
        raise _Refused()
    if method == 0x02:
        if len(user) > 255 or len(password) > 255:
            raise ValueError("credentials too long for the method")
        ctl.sendall(b"\x01" + bytes([len(user)]) + user + bytes([len(password)]) + password)
        _, status = _read(ctl, 2, budget)
        if status != 0:
            raise _Refused()
    ctl.sendall(b"\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00")
    version, reply, _rsv, atyp = _read(ctl, 4, budget)
    if version != 5:
        raise ValueError("not a SOCKS5 proxy")
    if reply != 0:
        raise _Refused()
    peer = ctl.getpeername()[0]
    if atyp == 1:
        host = socket.inet_ntoa(_read(ctl, 4, budget))
    elif atyp == 4:
        host = socket.inet_ntop(socket.AF_INET6, _read(ctl, 16, budget))
    elif atyp == 3:
        _read(ctl, _read(ctl, 1, budget)[0], budget)   # a NAME is never resolved here
        host = peer
    else:
        raise ValueError("unknown address type")
    port = struct.unpack("!H", _read(ctl, 2, budget))[0]
    if ipaddress.ip_address(host.split("%", 1)[0]).is_unspecified:
        host = peer          # a relay that names no address is reached where the proxy was
    return host, port


def _parse_reply(datagram: bytes, transaction_ids: Dict[bytes, Server]) -> Optional[str]:
    """The mapped address of a Binding success response to one of our requests, wrapped in the SOCKS5 UDP header;
    None for anything else."""
    if len(datagram) < 10 or datagram[0:2] != b"\x00\x00" or datagram[2] != 0:
        return None                           # RSV, and FRAG: a fragment is dropped
    atyp = datagram[3]
    if atyp == 1:
        offset = 10
    elif atyp == 4:
        offset = 22
    elif atyp == 3:
        offset = 5 + datagram[4] + 2
    else:
        return None
    stun = datagram[offset:]
    if len(stun) < 20:
        return None
    message_type, length = struct.unpack("!HH", stun[:4])
    transaction_id = stun[8:20]
    if (message_type != _BINDING_SUCCESS or stun[4:8] != _MAGIC
            or transaction_id not in transaction_ids or 20 + length > len(stun)):
        return None
    mapped = xor_mapped = None
    body, i = stun[20:20 + length], 0
    while i + 4 <= len(body):
        kind, size = struct.unpack("!HH", body[i:i + 4])
        value = body[i + 4:i + 4 + size]
        if len(value) < size:
            break
        if kind in (_MAPPED_ADDRESS, _XOR_MAPPED_ADDRESS) and len(value) >= 4:
            family, raw = value[1], value[4:]
            if kind == _XOR_MAPPED_ADDRESS:
                key = _MAGIC + transaction_id
                raw = bytes(a ^ b for a, b in zip(raw, key))
            try:
                if family == 1 and len(raw) == 4:
                    address = str(ipaddress.IPv4Address(raw))
                elif family == 2 and len(raw) == 16:
                    address = str(ipaddress.IPv6Address(raw))
                else:
                    address = None
            except ValueError:
                address = None
            if address is not None:
                if kind == _XOR_MAPPED_ADDRESS:
                    xor_mapped = address
                else:
                    mapped = address
        i += 4 + ((size + 3) & ~3)
    return xor_mapped or mapped


def _mapped(answers: Dict[int, str]) -> UdpProbe:
    return UdpProbe("mapped", answers.get(4), answers.get(6))


def probe_udp_exit(endpoint: ProxyEndpoint, servers: Sequence[Server], budget: Optional[float] = None,
                   schedule: Optional[Sequence[float]] = None, wanted: Optional[Wanted] = None,
                   addresses: Optional[Sequence[str]] = None) -> UdpProbe:
    """The exchange, for a SOCKS5 endpoint. Never raises: whatever goes wrong is an outcome.

    The control connection is opened at ``addresses``, the addresses of the name of the proxy that the measure of the exit looked up once
    (:func:`connect_in_turn`); ``None``: at the name, which the system looks up for it.

    Every transmission goes to every server, an IPv4 one by ATYP 1 and an IPv6 one by ATYP 4, in ONE association; the mapped
    address of each family that answers is kept (the first of each).

    It ends by a refusal, the control connection closing, the end of the schedule (``budget`` seconds after it began:
    :data:`END`, nICEr's, unless a test gives a shorter one with its own ``schedule``), or the answers: ``wanted`` says which
    families the exit has (``None`` from it: not known yet, keep going), and the exchange is complete when every family a
    server was asked for has answered (at once), or when every family the exit has has answered and the transmission that follows
    the round of those answers is due. Without ``wanted`` the first answer completes it. An end with at least one answer is ``mapped``, whatever was
    missing: what is missing is the verdict's to judge.

    HOW LONG A FAMILY THE EXIT DOES NOT HAVE IS WAITED FOR (a server of that family was asked and has not answered, and the exit
    lacks it). The transmissions are at 0, 0.1, 0.3, 0.7, 1.5, 3.1 and 6.3 s from the start (:data:`SCHEDULE`), so the wait is
    until the transmission that follows the round in which the last family the exit has answered, measured from the start of the
    exchange and not from the answer, however late the exit is told: an exit
    that answers to the first transmission is complete at 0.1 s (the wait is under 100 ms), one that answers after the first
    retransmission at 0.3 s (under 200 ms), after the second at 0.7 s (under 400 ms), and so on up to under 3.2 s after the
    sixth; after the seventh transmission there is no next one and it is complete at once. When every family asked for answers
    there is no wait at all. Until the exit is known, or while a family the exit has is silent, nothing completes it before
    the end of the schedule (:data:`END`, 11.1 s)."""
    schedule = SCHEDULE if schedule is None else tuple(schedule)
    clock = _Budget(END if budget is None else budget)
    requested = frozenset(_family(host) for host, _port in servers)
    answers: Dict[int, str] = {}
    answered_in: Dict[int, int] = {}          # family -> the transmissions made when its answer came
    ctl: Optional[socket.socket] = None
    udp: Optional[socket.socket] = None

    def complete(elapsed: float) -> bool:
        """Nothing more can be learned: every family a server was asked for has answered (at once), or every family the exit has
        has answered and the transmission that follows the round of those answers is due, ``schedule[after]`` counted from the start
        of the exchange and not from the moment the exit was told: under 100 ms after the start when the answers came to the first transmission, under 200 ms after the
        retransmission at 0.1 s, under 400 ms after the one at 0.3 s, and so on; with every transmission made there is no next
        one and the answers complete it at once. That is how long a family the exit lacks is waited for, and the time the answer
        of a family it has to the same round has to come in. Without ``wanted`` the first answer completes."""
        if not answers:
            return False
        if requested <= answers.keys() or wanted is None:
            return True
        need = wanted()
        if need is None or not (need & requested) <= answers.keys():
            return False
        after = max(answered_in[family] for family in (need & requested) or answers)
        return after >= len(schedule) or elapsed >= schedule[after]

    def ended(outcome: str) -> UdpProbe:
        return _mapped(answers) if answers else UdpProbe(outcome)

    try:
        connect_timeout = max(clock.left(), 0.001)
        if addresses is None:
            ctl = socket.create_connection((endpoint.host, endpoint.port), timeout=connect_timeout)
        else:
            ctl = connect_in_turn(addresses, lambda address: socket.create_connection((address, endpoint.port), timeout=connect_timeout))
        relay = _associate(ctl, endpoint, clock)
        udp = socket.socket(socket.AF_INET6 if ":" in relay[0] else socket.AF_INET, socket.SOCK_DGRAM)
        # One transaction id per server, the same across retransmissions (ICE's rule).
        transaction_ids: Dict[bytes, Server] = {os.urandom(12): server for server in servers}
        requests: List[bytes] = []
        for transaction_id, (host, port) in transaction_ids.items():
            if ":" in host:
                header = b"\x00\x00\x00\x04" + socket.inet_pton(socket.AF_INET6, host)
            else:
                header = b"\x00\x00\x00\x01" + socket.inet_aton(host)
            requests.append(header + struct.pack("!H", port) + _BINDING_REQUEST + transaction_id)
        sent = 0
        while True:
            elapsed = _monotonic() - clock.start
            if complete(elapsed):
                return _mapped(answers)
            left = clock.left()
            if left <= 0:
                return ended("silent")
            # What is due is sent ONCE, however many rounds of the schedule it covers: the rounds that fell due while
            # the association was being made are the same request, and the engine holds them as one.
            due = sum(1 for at in schedule if at <= elapsed)
            if due > sent:
                for request in requests:
                    udp.sendto(request, relay)
                sent = due
                continue
            wake = min(left, (schedule[sent] - elapsed) if sent < len(schedule) else left)
            if answers:
                wake = min(wake, _POLL)          # waiting for the exit to be told: no socket event says so
            ready, _, _ = select.select([udp, ctl], [], [], max(wake, 0.001))
            if udp in ready:
                try:
                    datagram, _source = udp.recvfrom(65535)
                except (socket.timeout, BlockingIOError, ConnectionResetError):
                    continue   # (Windows reports an ICMP port-unreachable of an earlier send as a reset)
                address = _parse_reply(datagram, transaction_ids)
                if address is not None:
                    family = _family(address)
                    answers.setdefault(family, address)
                    answered_in.setdefault(family, sent)
                    continue
            if ctl in ready:
                # The control connection is readable: the proxy closed it (the association dies with it), or said
                # something nobody reads. An answer that came in the same instant was taken above.
                try:
                    ctl.settimeout(0.001)
                    if not ctl.recv(1024):
                        return ended("closed")
                except (BlockingIOError, socket.timeout):
                    pass
                except OSError:
                    return ended("closed")
    except _Refused:
        return UdpProbe("refused")
    except TimeoutError:
        return ended("silent")
    except ConnectionError:
        return ended("closed")    # the proxy closed the control connection before the association was made
    except Exception as exc:  # noqa: BLE001 - an outcome, not a crash; the TYPE only: no text that could carry a secret
        log.debug("the UDP exit could not be measured: %s", type(exc).__name__)
        return ended("error")
    finally:
        for sock in (udp, ctl):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass


def _endpoint_to_measure(proxy: Optional[Dict[str, Any]]) -> Optional[ProxyEndpoint]:
    """The endpoint when it is a SOCKS5 proxy, else None (nothing to measure; also for one that cannot be read:
    the launch refuses that on its own)."""
    try:
        endpoint = parse_proxy(proxy)
    except ValueError:
        return None
    return endpoint if endpoint is not None and road_of(endpoint).udp_relay else None


class UdpVerdict:
    """The UDP exit of a proxy: not final until the exchange ends, then one of :data:`FINAL_VALUES`, for good.
    Thread-safe.

    It is never declared while it is not final: whoever sends a proxy to the engine waits for it (:meth:`wait`) first,
    so what a page sees never depends on how fast the host got there."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._value: Optional[str] = None

    @property
    def value(self) -> Optional[str]:
        """The final value, or None while the exchange runs."""
        return self._value

    @property
    def final(self) -> bool:
        return self._done.is_set()

    def wait(self, timeout: Optional[float] = None) -> Optional[str]:
        """Block until the verdict is final (``timeout`` is the CALLER's, for a test or a client that gives up; the
        exchange itself has none); the final value, or None if the caller's timeout ended first."""
        about_to_wait()
        self._done.wait(timeout)
        return self._value

    def finish(self, value: str) -> None:
        """Make the verdict final (once: a second call changes nothing)."""
        if value not in FINAL_VALUES:
            raise ValueError("a verdict ends as one of %r, not %r" % (FINAL_VALUES, value))
        with self._lock:
            if self._done.is_set():
                return
            self._value = value
            self._done.set()

    def __repr__(self) -> str:
        return "UdpVerdict(%s)" % (self._value or "not final")


def _families(v4: Optional[str], v6: Optional[str]) -> FrozenSet[int]:
    """The families an exit with these addresses has."""
    return frozenset(family for family, address in ((4, v4), (6, v6)) if address is not None)


def measure_udp_exit(proxy: Optional[Dict[str, Any]], v4: Optional[str], v6: Optional[str], *,
                     udp_stun_servers: Optional[Sequence[Any]] = None, budget: Optional[float] = None,
                     schedule: Optional[Sequence[float]] = None) -> Optional[str]:
    """``coherent`` / ``no`` / ``unmeasured`` for a SOCKS5 ``proxy`` (``{"server", "username", "password"}``) whose exit has
    the addresses ``v4`` and ``v6`` (``None`` for a family it does not have); None for any other proxy (nothing is measured and
    no field is declared).

    ``udp_stun_servers`` (``"ip:port"`` and ``"[ipv6]:port"`` literals) defaults to :data:`DEFAULT_STUN_SERVERS`.
    ``schedule`` and ``budget`` default to nICEr's (:data:`SCHEDULE`, :data:`END`): they are for a test that wants a shorter
    exchange. Blocks until the exchange ends."""
    servers = stun_servers(udp_stun_servers)
    endpoint = _endpoint_to_measure(proxy)
    if endpoint is None:
        return None
    need = _families(v4, v6)
    about_to_wait()
    probe = probe_udp_exit(endpoint, servers, budget, schedule, lambda: need)
    verdict = udp_verdict_of(probe, v4, v6)
    log.debug("the UDP exit through the proxy: %s", verdict)
    return verdict


class PendingMeasurement:
    """A measurement running beside the TCP measurement. :meth:`exit_is` tells it which families the exit has, once known
    (the exchange is complete when those have answered); :meth:`probe` is what it saw, waited for; :meth:`verdict_for` gives
    the verdict of an exit and :meth:`result` is that verdict, waited for."""

    def __init__(self, endpoint: ProxyEndpoint, servers: Sequence[Server], budget: Optional[float] = None,
                 schedule: Optional[Sequence[float]] = None, addresses: Optional[Sequence[str]] = None) -> None:
        self._lock = threading.Lock()
        self._finished = threading.Event()
        self._probe: Optional[UdpProbe] = None
        self._need: Optional[FrozenSet[int]] = None
        self._verdicts: List[Tuple[UdpVerdict, Optional[str], Optional[str]]] = []
        self._thread = threading.Thread(target=self._run, args=(endpoint, tuple(servers), budget, schedule, addresses),
                                        name="invisible-udp-exit", daemon=True)
        self._thread.start()

    def _run(self, endpoint, servers, budget, schedule, addresses) -> None:
        try:
            probe = probe_udp_exit(endpoint, servers, budget, schedule, lambda: self._need, addresses)
        except BaseException:  # noqa: BLE001 - a verdict that never ends would hold a launch for good
            probe = UdpProbe("error")
        with self._lock:
            self._probe = probe
            waiting, self._verdicts = self._verdicts, []
        self._finished.set()
        for verdict, v4, v6 in waiting:
            self._settle(verdict, probe, v4, v6)

    @staticmethod
    def _settle(verdict: UdpVerdict, probe: UdpProbe, v4: Optional[str], v6: Optional[str]) -> None:
        final = udp_verdict_of(probe, v4, v6)
        log.debug("the UDP exit through the proxy: %s", final)
        verdict.finish(final)

    def exit_is(self, v4: Optional[str], v6: Optional[str]) -> None:
        """Tell the exchange which families the exit has (the first telling stands). Until it is told an exchange that has
        an answer keeps waiting for the rest."""
        with self._lock:
            if self._need is None:
                self._need = _families(v4, v6)

    def probe(self) -> UdpProbe:
        """What the exchange saw. Waits for it to end: it ends by itself (the answers the exit needs, a refusal, the control
        connection closing, the end of nICEr's schedule)."""
        about_to_wait()
        self._finished.wait()
        return self._probe

    def verdict_for(self, v4: Optional[str], v6: Optional[str]) -> UdpVerdict:
        """The verdict for a proxy whose exit has ``v4`` and ``v6`` (``None``: that family is not there). Never waits."""
        self.exit_is(v4, v6)
        verdict = UdpVerdict()
        with self._lock:
            probe = self._probe
            if probe is None:
                self._verdicts.append((verdict, v4, v6))
        if probe is not None:
            self._settle(verdict, probe, v4, v6)
        return verdict

    def result(self, v4: Optional[str], v6: Optional[str]) -> str:
        """The final value. Waits for the exchange to end: it ends by itself (the answers the exit needs, a refusal, the
        control connection closing, the end of nICEr's schedule)."""
        return self.verdict_for(v4, v6).wait()


def start_measurement(proxy: Optional[Dict[str, Any]],
                      udp_stun_servers: Optional[Sequence[Any]] = None,
                      addresses: Optional[Sequence[str]] = None) -> Optional[PendingMeasurement]:
    """Start measuring a SOCKS5 proxy's UDP exit on a thread, to be joined with the TCP exit once it is known;
    None when the proxy is not SOCKS5. ``addresses`` are those of the name of the proxy, looked up once by the measure of the exit
    (:func:`invisible_core._geo._proxy_addresses`) and handed to the control connection (:func:`probe_udp_exit`); ``None``: the name."""
    servers = stun_servers(udp_stun_servers)
    endpoint = _endpoint_to_measure(proxy)
    if endpoint is None:
        return None
    return PendingMeasurement(endpoint, servers, addresses=addresses)


# ── what a context's proxy costs ────────────────────────────────────────────
@dataclass(frozen=True)
class _Credentials:
    """The identity of an endpoint's credentials: equal and hashed by value, and neither is in its ``repr``."""

    username: str = field(repr=False)
    password: str = field(repr=False)


def _key_of(endpoint: ProxyEndpoint) -> Tuple[Any, ...]:
    return (endpoint.type, endpoint.host, endpoint.port, _Credentials(endpoint.username, endpoint.password))


class ExitCache:
    """The exits a browser has measured, per proxy endpoint of ANY kind, for the life of that browser.

    The ``Browser`` holds one and it dies with it: the core keeps no memory of an exit between two launches (the state is an
    object a browser owns, never a module's). A context with a proxy of its own shows its page the exit of THAT proxy (its zone,
    language and position, its IPv6, its UDP verdict), and those are one fact (:class:`invisible_core._exit.Exit`), so what is
    kept is the whole fact and not one field of it. The key is the endpoint's scheme, host and port and the IDENTITY of its
    credentials (:class:`_Credentials`: the secret is never in a log line or a repr). Only an exit that SAW an address is kept
    for the contexts born later (``seen`` is not ``None``): one that saw none says nothing of the proxy and the next context
    asks again. The exit the LAUNCH measured is kept apart, whatever it saw, for the one context that is the launch's own (the
    default one): it lives in the same instant, behind the same proxy, so it takes that exit and does not measure it again. Two
    contexts given the same endpoint at the same time run ONE measurement: the second waits for the first and reuses its exit."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._exits: Dict[Tuple[Any, ...], Exit] = {}
        self._launch: Optional[Tuple[Tuple[Any, ...], Exit]] = None
        self._flights: Dict[Tuple[Any, ...], threading.Lock] = {}

    @staticmethod
    def key(proxy: Optional[Dict[str, Any]]) -> Optional[Tuple[Any, ...]]:
        """``(scheme, host, port, credentials)`` of ``proxy``; None when it names none. ValueError for one that cannot
        be read (``parse_proxy`` raises, it never guesses)."""
        endpoint = parse_proxy(proxy)
        return None if endpoint is None else _key_of(endpoint)

    def remember(self, proxy: Optional[Dict[str, Any]], exit: Exit) -> None:
        """Keep the exit the launch's geo step measured for the session's own proxy (``SessionGeo.exit``). It is kept in two
        ways. As the LAUNCH's exit, whatever it saw (even no address: a proxy that answers every CONNECT with a 525 after 10 s), for the default
        context, which is the launch's own and lives in the same instant behind the same proxy (``exit_for(...,
        launch_context=True)``). And, only when it is CONCLUSIVE, with the exits a context born later reuses (and a follower of
        the exit): one that saw no address says nothing of the proxy, and those ask again."""
        key = self.key(proxy)
        if key is None:
            return
        with self._lock:
            self._launch = (key, exit)
            if exit.seen is not None:
                self._exits.setdefault(key, exit)

    def exit_for(self, proxy: Dict[str, Any], measure: Callable[[], Exit], *, launch_context: bool = False) -> Exit:
        """The exit of ``proxy``: the kept one at once, else ``measure()`` (one at a time per endpoint; it waits for the end
        of the exchange) and kept when conclusive. ``launch_context`` is True for the default context only: it is the
        launch's own, so with the endpoint of the launch it takes the exit the launch measured, conclusive or not, and does not
        measure the same proxy a second time in the same instant (a proxy that shows no address would be asked for its whole
        budget twice in a row). A context born after the launch measures when no conclusive exit is kept. ValueError for a proxy
        that names none or cannot be read."""
        key = self.key(proxy)
        if key is None:
            raise ValueError("the proxy names no server")
        if launch_context:
            with self._lock:
                launched = self._launch
            if launched is not None and launched[0] == key:
                return launched[1]
        with self._lock:
            kept = self._exits.get(key)
            if kept is not None:
                return kept
            flight = self._flights.setdefault(key, threading.Lock())
        about_to_wait()
        with flight:
            with self._lock:
                kept = self._exits.get(key)
            if kept is not None:
                return kept
            measured = measure()
            if measured.seen is not None:
                with self._lock:
                    self._exits[key] = measured
            return measured

    def __repr__(self) -> str:
        return "ExitCache(%d endpoints)" % len(self._exits)


def context_exit(proxy: Dict[str, Any], udp_stun_servers: Optional[Sequence[Any]] = None,
                 cache: Optional[ExitCache] = None, *, launch_context: bool = False) -> Exit:
    """The exit of a context's own ``proxy``, as ONE fact: :func:`invisible_core._geo.measure_exit` on the road of that proxy
    (the echoes through it and, for SOCKS5, the UDP exchange beside them), with the STUN servers of the launch. It waits for the
    exchange to end, so nothing is declared before its verdict; through the browser's ``cache`` only the first context with an
    endpoint measures (and the proxy of the launch is already there: :meth:`ExitCache.remember`). ``launch_context`` is True for
    the default context, the launch's own: behind the proxy of the launch it takes the exit the launch measured, conclusive or
    not, since it lives in the same instant and a second measurement would ask the same proxy again for its whole budget; with no
    ``cache`` it changes nothing. ValueError for a proxy that cannot be read or names no server, and for a bad
    ``udp_stun_servers``, before any network."""
    servers = stun_servers(udp_stun_servers)
    if parse_proxy(proxy) is None:
        raise ValueError("the proxy names no server")
    from . import _geo
    if cache is None:
        return _geo.measure_exit(proxy, servers)
    return cache.exit_for(proxy, lambda: _geo.measure_exit(proxy, servers), launch_context=launch_context)


def webrtc_udp_leaves_by_the_exit(proxy: Optional[Dict[str, Any]], exit: Exit) -> bool:
    """Whether the UDP of WebRTC leaves from the exit of the session: with no proxy the host IS the exit; behind a proxy only
    when the ``udp`` of the road the commands carry is ``whole`` (:meth:`Exit.to_road`: a road with a UDP relay, SOCKS5, and a relay
    that carries the families of the exit with its addresses), the one case that makes the engine relay UDP through the proxy
    (``Kind::Socks5`` of ``StealthPcUdpProxy.cpp``, and ``udpFlagFor`` of ``SessionRoute.js``: socks and ``whole``). Any other proxy (HTTP, HTTPS, SOCKS4,
    a SOCKS5 whose verdict is ``no`` or ``unmeasured``) is ``Kind::Blocked``: WebRTC sends no UDP at all, so what the exit lacks is
    not what a candidate would show. PURE; a proxy that cannot be read is a ``ValueError``, as everywhere else."""
    endpoint = parse_proxy(proxy)
    if endpoint is None:
        return True
    return exit.to_road(road_of(endpoint))["exit"]["udp"] == "whole"


def context_proxy_command(proxy: Dict[str, Any], exit: Exit) -> Dict[str, Any]:
    """The params of ``Browser.setContextProxy`` (without the context id) for ``proxy`` whose exit is ``exit``
    (:func:`context_exit`). PURE: no network, so the command is never sent before the exit it declares. It is the proxy as
    ``parse_proxy(...).as_engine_command()`` renders it and the ROAD of that exit (``exit.to_road(road_of(endpoint))``: its forms, its
    families and the UDP road), the one builder of these params: a context's declared network is that of ITS exit, not the launch's.
    Whatever the caller wrote under ``udp``, ``v6``, ``v4`` or ``road`` is not read. ValueError for a proxy that cannot be read or
    names no server."""
    endpoint = parse_proxy(proxy)
    if endpoint is None:
        raise ValueError("the proxy names no server")
    return {**endpoint.as_engine_command(), "road": exit.to_road(road_of(endpoint))}


def _written(value: Any) -> bool:
    """Whether the caller wrote a value for a context option: anything but absent, empty or ``"auto"`` (which asks for the
    exit's own). The ONE rule of "written by the caller" for a context with a proxy of its own."""
    return not (value in (None, "") or (isinstance(value, str) and value.strip().lower() == "auto"))


def own_proxy_context(options: Mapping[str, Any], udp_stun_servers: Optional[Sequence[Any]],
                      cache: Optional[ExitCache], seed: Optional[int], *,
                      launch_context: bool = False) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """For a context given a proxy of its own (``options["proxy"]``): ``(the params of Browser.setContextProxy without the
    context id, a COPY of the options with the exit's facts)``. It is the ONE function of the core for that context, and every
    adapter (the Juggler client, the Playwright wrapper) calls it and translates its exceptions.

    The exit of THAT proxy is measured once per endpoint per browser (:func:`context_exit`, through ``cache``; it waits for the
    UDP exchange, so the engine is never told a proxy without its verdict). ``launch_context`` is True only for the default
    context, the launch's own: with the proxy of the launch it takes the exit the launch measured, even one that saw no address,
    and does not measure it again (the same proxy, the same instant); every context born later measures when no conclusive
    exit is kept. :func:`context_proxy_command` turns the exit into the
    command, ``v6`` and ``udp`` included. The ``timezoneId``, the ``locale`` and the ``geolocation`` the caller did not write
    (absent, empty or ``"auto"``: :func:`_written`) are the exit's, decided by the function the launch decides them with
    (:func:`invisible_core._geo.session_geo_of`), so the edge cases are the launch's and are not decided twice: a zone asked
    as ``"auto"`` with no address to read it from is a :class:`invisible_core._geo.GeoTimezoneError`, a zone written needs no
    address and a language asked as ``"auto"`` with none is the fallback the launch announces. What the caller wrote is
    untouched and wins. The default context (``launch_context``), the launch's own, takes the exit the launch measured, whatever it
    saw; a context created later reuses it only when it saw an address (:meth:`ExitCache.remember`) and otherwise measures, and a
    context given another proxy has the exit of that proxy. ``options`` is never changed.

    ``ValueError`` for a proxy that cannot be read or names no server and for a bad ``udp_stun_servers`` (before any network);
    :class:`invisible_core._geo.GeoTimezoneError` for a zone asked as ``"auto"`` of an exit that cannot be seen or resolved (a proxy that
    opens no tunnel to the echoes is one: a zone written goes on with the exit unmeasured)."""
    from ._geo import session_geo_of
    proxy = options["proxy"]
    exit = context_exit(proxy, udp_stun_servers, cache, launch_context=launch_context)
    command = context_proxy_command(proxy, exit)
    decided = dict(options)
    zone, language = decided.get("timezoneId"), decided.get("locale")
    geo = session_geo_of(exit, zone if _written(zone) else "auto", proxy,
                         language if _written(language) else "auto", seed=seed)
    if not _written(zone):
        decided["timezoneId"] = geo.timezone
    if not _written(language):
        decided["locale"] = geo.locale
    if not decided.get("geolocation"):
        position = geo.geolocation_override()
        if position is not None:
            decided["geolocation"] = position
    return command, decided


def launch_proxy_command(proxy: Optional[Dict[str, Any]], *, exit: Optional[Exit]) -> Tuple[str, Dict[str, Any]]:
    """The FIRST command of a session, as ``(method, params)``, WITHOUT touching the network: ``Browser.setBrowserProxy`` with the
    proxy and the road of its exit when there is a proxy, ``Browser.setNoBrowserProxy`` with the road alone when there is none.

    ``exit`` is the exit the launch's geo step measured (``SessionGeo.exit``), keyword-only and with no default: the caller says it.
    ``None`` means the caller has no exit, and then it is :meth:`Exit.unmeasured` (born there, here and nowhere else): accepted
    forms and the UDP ``whole`` without a proxy, unmeasured forms and ``none`` behind one, the families (v4 yes, v6 no). A proxy
    that cannot be read is a ``ValueError``. This core speaks only to an engine that declares ``road``."""
    endpoint = parse_proxy(proxy)
    if exit is None:
        exit = Exit.unmeasured(proxied=endpoint is not None)
    if endpoint is None:
        return "Browser.setNoBrowserProxy", {"road": exit.to_road(road_of(None))}
    return "Browser.setBrowserProxy", {**endpoint.as_engine_command(), "road": exit.to_road(road_of(endpoint))}
