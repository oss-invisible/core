"""A SOCKS proxy is connected to as the browser connects to it: a backup connection beside the first, as late as Firefox opens it, and never a third.

THE RULE, Firefox's (the sources are those of Firefox 159 as the engine carries it, cited in ``_geo._SOCKS_BACKUP_AFTER``): the socket of a SOCKS
proxy is connected only when the negotiation is over (``nsSOCKSIOLayer.cpp:1288-1307``), so a transport whose negotiation has not finished after
``network.http.connection-retry-timeout`` (250 ms, ``all.js:1197``) gets a backup transport to the same address (``DnsAndConnectSocket.cpp:313-327``),
and ``DnsAndConnectSocket.cpp:272-291`` says what follows: the first connection to SUCCEED is used; when one fails the other is waited for; both
failed, the error is the first one's; a connection that fails before the timer opens no backup; no third connection.

THE CASES, each on the real ``requests``, ``urllib3`` and PySocks over loopback with the SOCKS5 gateway of ``tests/_tunnel_lab.py``:

  * a gateway that keeps the FIRST ``CONNECT`` to each destination open and never answers it, and serves the second: the exit is measured,
    and each destination was sent exactly two ``CONNECT`` (the connection and its backup);
  * a gateway that takes the TCP connection and never answers the negotiation: the exit is not measured, the error is of the class
    ``socks_unanswered`` and says that the proxy accepted the connection and never answered, and each destination was sent two ``CONNECT`` and not three;
  * a gateway that refuses every destination at once is sent one ``CONNECT`` per destination, or two when the refusal reached the code after the time
    of the backup, never three; that a refusal that arrives before that time opens nothing is proved by the function with fake connections (its first case).

and, on the function that decides it (``_geo._connect_with_backup``), with fake connections that block on events and no socket:

  * a primary that fails at once opens no backup, and its error is the one raised;
  * a primary that finishes before the time of the backup opens no backup, and the wait for it is the whole time of Firefox (the timer of the
    function is replaced by one that never expires before the primary ends, and records what it was asked to wait);
  * a primary that is slow gets a backup, the first success wins and the connection that lost is closed;
  * both failed: the error is the primary's, and the connection was opened twice, not three times;
  * the failure of the backup, while the primary goes on, does not end the wait: the primary's success is the result;
  * the time of the backup is the preference ``network.http.connection-retry-timeout`` of Firefox, 250 ms, with its source cited beside the constant.

No case reads a clock: the time of the backup is an argument of the function (``after``), the blocked connections wait on events, and the
gateways keep a request open until the test closes them. The names of the code under test are read inside the tests, so that the file is
collected on the code before the change and the cases of the gateways fail by assertion there.
"""
from __future__ import annotations

import collections
import inspect
import queue
import socket
import threading
import types

import pytest
import socks

from _tunnel_lab import EXIT4, LITERAL6, NAME4, NAME6, laboratory
from invisible_core import _geo

pytestmark = pytest.mark.unit

#: The budget of the measurement behind a gateway that never answers: the question ends when it runs out, and the measurement has failed. It is a
#: parameter of the measurement and not an outcome of a test: nothing asserts how long it took.
BUDGET = 4

#: The connect timeout handed to the connection in the case of the TCP connection: a value nothing else uses, so that the one the socket has is its own.
CONNECT_TIMEOUT = 1.5


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _sent(gateway) -> "collections.Counter":
    return collections.Counter((r.host, r.port) for r in gateway.connects())


def test_a_socks5_gateway_that_keeps_the_first_connect_to_each_destination_open_is_asked_a_second_time_and_the_exit_is_measured(lab):
    gateway = lab.proxy("socks5", addresses=True, names=True, holds_first=("127.0.0.1", NAME4))
    exit = _geo.measure_exit(gateway.proxy, ())
    saw = "the exit was (seen, v4, v6) = %r with seen_error %r; the gateway was sent:\n%s" % ((exit.seen, exit.v4, exit.v6), exit.seen_error,
                                                                                         gateway.describe())
    held = {(r.host, r.port) for r in gateway.held()}
    assert held == {("127.0.0.1", lab.echo.port), (NAME4, lab.echo.port), ("127.0.0.1", 80), (NAME4, 80)}, \
        "the gateway did not keep the first CONNECT of each of the four IPv4 destinations (443 and its twin on 80), so the case was not made: " + saw
    assert exit.seen == EXIT4 and exit.v4 == EXIT4, "the exit of a gateway that serves the second connection to each destination is measured: " + saw
    assert exit.seen_error is None, "the measurement of the exit failed: " + saw
    sent = _sent(gateway)
    wrong = {"%s:%d" % target: sent[target] for target in held if sent[target] != 2}
    assert not wrong, "a destination whose first CONNECT was kept open was not sent exactly two CONNECT (the connection and its backup): %r\n%s" % (wrong, saw)


def test_a_socks5_gateway_that_never_answers_the_negotiation_is_asked_twice_never_three_times_and_the_error_says_so(lab):
    hosts = ("127.0.0.1", NAME4, NAME6, LITERAL6)
    gateway = lab.proxy("socks5", addresses=True, names=True, holds=hosts)
    exit = _geo.measure_exit(gateway.proxy, (), budget=BUDGET)
    error = exit.seen_error
    saw = "the exit was (seen, v4, v6) = %r with seen_error %r; the gateway was sent:\n%s" % ((exit.seen, exit.v4, exit.v6), error, gateway.describe())
    assert exit.seen is None and error is not None, "a gateway that answers nothing gave an exit: " + saw
    assert error.kind == "socks_unanswered", "the class of the failure of a gateway that accepted the connection and never answered the negotiation: " + saw
    assert "the proxy accepted the connection and never answered the SOCKS negotiation" in str(error), \
        "the message does not say that the proxy accepted the connection and never answered: " + saw
    assert "nothing accepted a connection" not in str(error), "the message says that nothing accepted a connection, and the proxy did: " + saw
    sent = _sent(gateway)
    assert {host for host, _ in sent} == set(hosts), "the gateway was not sent a CONNECT to each of the four hosts, so the case was not made: " + saw
    wrong = {"%s:%d" % target: count for target, count in sent.items() if count != 2}
    assert not wrong, "a destination was not sent exactly two CONNECT, the connection and its backup (never a third): %r\n%s" % (wrong, saw)


def test_a_socks5_gateway_that_refuses_every_destination_at_once_is_never_sent_a_third_connect_to_a_destination(lab):
    """A destination the gateway refuses at once is sent one ``CONNECT``, or two when the refusal reached the code after the time of the backup: never
    three. Whether the second was due cannot be read from the doubles (the instant a double sees a connection is the one at which its thread had the CPU),
    so that a refusal that arrives before the time opens no backup is proved by the function with fake connections
    (``test_a_primary_that_fails_at_once_opens_no_backup_and_its_error_is_raised``)."""
    gateway = lab.proxy("socks5", addresses=False, names=False)
    exit = _geo.measure_exit(gateway.proxy, ())
    saw = "the exit was (seen, v4, v6) = %r with seen_error %r; the gateway was sent:\n%s" % ((exit.seen, exit.v4, exit.v6), exit.seen_error,
                                                                                         gateway.describe())
    sent = _sent(gateway)
    assert sent, "the gateway was sent nothing: " + saw
    wrong = {"%s:%d" % target: count for target, count in sent.items() if count not in (1, 2)}
    assert not wrong, "a destination the gateway refused at once was not sent one CONNECT, or two with the backup, never three: %r\n%s" % (wrong, saw)


# --- the function that decides it, on fake connections ------------------------------------------------------------------------


class _Connection:
    """A fake socket: it records that it was shut down and closed."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.closed = threading.Event()

    def shutdown(self, how) -> None:
        pass

    def close(self) -> None:
        self.closed.set()


class _Opener:
    """``open_one(register)`` for the legs of ``_connect_with_backup``: the n-th call (from 0) is handed ``plans[n]``, a function of the
    connection it opens that returns it or raises."""

    def __init__(self, *plans) -> None:
        self.plans = plans
        self.opened = []
        self._lock = threading.Lock()

    def __call__(self, register):
        with self._lock:
            number = len(self.opened)
            connection = _Connection("connection-%d" % number)
            self.opened.append(connection)
        register(connection)
        return self.plans[number](connection)


def test_a_primary_that_fails_at_once_opens_no_backup_and_its_error_is_raised():
    def fails(connection):
        raise ConnectionRefusedError("the proxy answered no")

    opener = _Opener(fails, lambda connection: pytest.fail("a backup was opened"))
    with pytest.raises(ConnectionRefusedError, match="the proxy answered no"):
        _geo._connect_with_backup(opener, None, after=3600)    # the time of the backup is never reached: the primary ends first
    assert len(opener.opened) == 1, "a primary that failed before the time of the backup opened %d connections" % len(opener.opened)


class _TimedQueue:
    """The queue of ``_geo._connect_with_backup`` with a timer that never expires before the answer: ``get`` records the ``timeout`` it was asked
    and waits for the answer without a limit, so a primary that finishes before the time of the backup (shortly before or long before is the same)
    ends the wait on its own, and the one thing left to read is how long the code asked to wait."""

    def __init__(self) -> None:
        self._real: "queue.Queue" = queue.Queue()
        self.waits: list = []

    def put(self, item) -> None:
        self._real.put(item)

    def get(self, block=True, timeout=None):
        self.waits.append(timeout)
        return self._real.get()


def test_a_primary_that_finishes_before_the_time_of_the_backup_opens_no_backup_and_the_wait_is_the_time_of_firefox(monkeypatch):
    """Red when a backup is opened before the wait ends, when the wait is shorter than ``_geo._SOCKS_BACKUP_AFTER``, or when it has another value.
    ``after`` is not given: its default is read from the constant at the call. The timer is the wait on the queue, replaced by one that does not
    expire before the primary ends, which is a primary that finishes before the time of the backup."""
    timed = _TimedQueue()
    monkeypatch.setattr(_geo, "queue", types.SimpleNamespace(Queue=lambda: timed, Empty=queue.Empty))
    opener = _Opener(lambda connection: connection, lambda connection: pytest.fail("a backup was opened"))
    won = _geo._connect_with_backup(opener, None)
    assert timed.waits == [_geo._SOCKS_BACKUP_AFTER], "the waits asked were %r, not one of the whole time of the backup of Firefox" % (timed.waits,)
    assert len(opener.opened) == 1, "a primary that finished before the time of the backup opened %d connections" % len(opener.opened)
    assert won is opener.opened[0], "the connection that won is not the primary"


def test_the_time_of_the_backup_is_the_preference_connection_retry_timeout_of_firefox():
    """Firefox 159, ``modules/libpref/init/all.js:1197``: ``pref("network.http.connection-retry-timeout", 250);``, in milliseconds."""
    assert _geo._SOCKS_BACKUP_AFTER == 250 / 1000, "the time of the backup is %r s, not the 250 ms of the preference" % (_geo._SOCKS_BACKUP_AFTER,)
    source = inspect.getsource(_geo)
    assert "modules/libpref/init/all.js:1197" in source and "network.http.connection-retry-timeout" in source, \
        "the source of the time of the backup is not cited beside the constant"


def test_a_slow_primary_gets_a_backup_the_first_success_wins_and_the_connection_that_lost_is_closed():
    release = threading.Event()

    def slow(connection):
        release.wait()                  # the primary does not finish until the test lets it
        raise OSError("closed under it")

    opener = _Opener(slow, lambda connection: connection)
    try:
        won = _geo._connect_with_backup(opener, None, after=0)
        assert won is opener.opened[1], "the connection that won is not the backup that succeeded"
        assert len(opener.opened) == 2, "the connection was opened %d times, not twice" % len(opener.opened)
        assert opener.opened[0].closed.is_set(), "the connection that lost was not closed"
        assert not opener.opened[1].closed.is_set(), "the connection that won was closed"
    finally:
        release.set()


def test_both_connections_failing_the_error_is_the_primary_s_and_nothing_is_opened_a_third_time():
    backup_failed = threading.Event()
    primary_error = OSError("the primary")

    def primary(connection):
        backup_failed.wait()            # the primary fails after the backup did
        raise primary_error

    def backup(connection):
        try:
            raise OSError("the backup")
        finally:
            backup_failed.set()

    opener = _Opener(primary, backup, lambda connection: pytest.fail("a third connection was opened"))
    with pytest.raises(OSError) as raised:
        _geo._connect_with_backup(opener, None, after=0)
    assert raised.value is primary_error, "the error is not the primary's: %r" % (raised.value,)
    assert len(opener.opened) == 2, "the connection was opened %d times, not twice" % len(opener.opened)
    assert all(connection.closed.is_set() for connection in opener.opened), "a connection that failed was left open"


def test_a_backup_that_fails_while_the_primary_goes_on_does_not_end_the_wait():
    backup_failed = threading.Event()

    def primary(connection):
        backup_failed.wait()            # the primary succeeds after the backup failed
        return connection

    def backup(connection):
        try:
            raise OSError("the backup")
        finally:
            backup_failed.set()

    opener = _Opener(primary, backup)
    won = _geo._connect_with_backup(opener, None, after=0)
    assert won is opener.opened[0], "the result is not the primary's success"
    assert len(opener.opened) == 2
    assert opener.opened[1].closed.is_set() and not opener.opened[0].closed.is_set(), "the failed backup stays open or the winner was closed"


def test_the_tcp_connection_to_the_proxy_is_made_under_the_connect_timeout_of_the_request(monkeypatch):
    """The TCP connect is not made by ``socksocket.connect`` (which applies the timeout it keeps), so the socket must already have the connect
    timeout of the request when ``connect`` is called on it: the one thing that tells a proxy that is not there. The connect is replaced by a
    function that records the timeout of the real socket at the moment it is called and refuses the connection, as a closed port does."""
    seen = []

    def refuse(self, address):
        seen.append(socket.socket.gettimeout(self))
        raise ConnectionRefusedError("nothing listens")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    options = {"socks_version": socks.PROXY_TYPE_SOCKS5, "proxy_host": "127.0.0.1", "proxy_port": 1080, "rdns": False,
               "username": None, "password": None}
    with pytest.raises(socks.ProxyConnectionError):
        _geo._open_through_socks(options, ("203.0.113.9", 443), CONNECT_TIMEOUT, None, None, (), lambda sock: None)
    assert seen == [CONNECT_TIMEOUT], "the real socket had the timeouts %r when the TCP connection to the proxy was made, not the connect timeout" % (seen,)
