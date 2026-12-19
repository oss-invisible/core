"""Behind an HTTP proxy the wait for the reply to the CONNECT is bound by the time left of the question, not by the connect half of its slice.

THE CLASS: a real HTTP proxy that answers the ``CONNECT`` after about 5.25 s. The probes asked it with ``(slice / 2, slice / 2)``, and
urllib3 reads the reply to the ``CONNECT`` under the first half (the socket keeps the connect timeout until the tunnel is open), so a reply
that came after that half failed every probe with ``read_timeout`` and the launch with it, where the retail Firefox waits for the proxy and
loads. The TCP connect to the proxy keeps the connect half; the wait for the reply to the ``CONNECT`` has the time left of the question.

THE DOUBLE sits at the boundary of the CLIENT's real socket, where the timeout in force can be read and the server cannot read it: the proxy
of the laboratory (``tests/_tunnel_lab.py``) answers at once and for real, and the first read the client makes on a socket connected to it,
which is the wait for the reply to the ``CONNECT``, is a reply that comes at the delay ``D`` of a slow proxy: it comes if and only if the
socket's own ``gettimeout()`` at that read is at least ``D``; otherwise the read raises ``socket.timeout`` as the real socket would when the
timeout ran out. Nobody tells the product a timeout and nothing sleeps. ``D`` is derived from the defaults of the product: strictly between
the connect half of the slice of a question and the budget of the question, so a client that waits for the reply under the connect half
does not get it and a client that waits for the time left of the question does. The outcome is read from the measurement of the exit: the
families it has and whether the twin on port 80 was tunnelled.

The names of the code under test are read inside the tests: the file is collected on the code before the change too, where the test is red
by an assertion.
"""
from __future__ import annotations

import inspect
import socket
import threading
import weakref

import pytest

from _tunnel_lab import EXIT4, laboratory
from invisible_core import _geo

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _the_delay_of_a_slow_proxy() -> float:
    """``D``: strictly between the connect half of the slice of a question and the budget of the question, from the defaults of the
    product (the ``timeout`` and the ``budget`` of ``measure_exit``, and the budget of a question of IPv4)."""
    parameters = inspect.signature(_geo.measure_exit).parameters
    timeout, budget = parameters["timeout"].default, parameters["budget"].default
    question = min(budget, _geo._QUESTION_BUDGET.get("v4", budget))
    half = min(timeout, question) / 2
    return (half + question) / 2


class _SlowProxy:
    """The reply of a proxy that comes at ``delay``, as the client's socket sees it: the first read of a socket connected to ``port``."""

    def __init__(self, port: int, delay: float) -> None:
        self.port, self.delay = port, delay
        #: The timeout in force on each client socket at its first read: what the socket waited for the reply to the CONNECT with.
        self.waited: "list[float | None]" = []
        self._first = weakref.WeakSet()
        self._lock = threading.Lock()

    def at_a_read(self, sock: socket.socket) -> None:
        """Called before every read of a plain socket: raises ``socket.timeout`` when the reply to the CONNECT does not come in the
        time the socket waits for it."""
        try:
            peer = sock.getpeername()[1]
        except OSError:
            return
        if peer != self.port:
            return
        with self._lock:
            if sock in self._first:
                return
            self._first.add(sock)
            bound = sock.gettimeout()
            self.waited.append(bound)
        if bound is not None and bound < self.delay:
            raise socket.timeout("timed out")

    def install(self, monkeypatch) -> None:
        slow = self
        recv, recv_into = socket.socket.recv, socket.socket.recv_into

        def gated_recv(self, *args, **kwargs):
            slow.at_a_read(self)
            return recv(self, *args, **kwargs)

        def gated_recv_into(self, *args, **kwargs):
            slow.at_a_read(self)
            return recv_into(self, *args, **kwargs)

        monkeypatch.setattr(socket.socket, "recv", gated_recv)
        monkeypatch.setattr(socket.socket, "recv_into", gated_recv_into)


def test_behind_an_http_proxy_that_answers_the_connect_late_the_exit_is_measured_with_the_time_left_of_the_question(lab, monkeypatch):
    delay = _the_delay_of_a_slow_proxy()
    proxy = lab.proxy("http", addresses=True, names=True, port_80=True)
    slow = _SlowProxy(proxy.server_address[1], delay)
    slow.install(monkeypatch)

    exit = _geo.measure_exit(proxy.proxy, ())

    assert slow.waited, "no reply to a CONNECT was waited for: the double saw no read"
    assert exit.v4 == EXIT4, (
        "the reply of the proxy comes after %s s; the sockets waited for it with %r and the exit was (v4, error) = %r"
        % (delay, slow.waited, (exit.v4, exit.seen_error)))
    assert exit.forms.port_80 == "accepted", (
        "the twin on port 80 got the same slow reply and was not tunnelled: forms %r, waited %r" % (exit.forms, slow.waited))
