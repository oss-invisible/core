"""Forces the order of the race of the per-family UDP verdict: the IPv6 answer comes after the window of the exchange has closed.

The tests of that verdict send at 0, 0.15 and 0.3 s, so a family the exit lacks is waited for until 0.3 s after the start at
the latest. A loaded runner can hold the thread of one responder back for longer: here the IPv6 responder answers 0.6 s late,
every time. It is still well inside the exchange (1.2 s), so a relay that delivers that answer first is read right.
"""
import sys
import time

LATE = 0.6


class _LateSocket:
    def __init__(self, sock):
        self._sock = sock

    def sendto(self, data, peer):
        time.sleep(LATE)
        return self._sock.sendto(data, peer)

    def __getattr__(self, name):
        return getattr(self._sock, name)


def pytest_collection_modifyitems(items):
    fake = sys.modules["_udp_gateway"].FakeStun   # the module the collected test imported
    serve = fake._serve

    def late(self):
        if ":" in self.mapped_ip:
            self._sock = _LateSocket(self._sock)
        serve(self)

    fake._serve = late
