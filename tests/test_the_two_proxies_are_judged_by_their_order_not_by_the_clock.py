"""The test of the two proxies says "they did not wait for each other" from the order of the requests, never from a duration.

It was red on a Windows runner that took 2.84 s for two requests of 1.5 s each, against a bound of 2.7 s (run 51197663510). Here the same test runs on
a slow machine (every answer takes 3 s) and stays green, and runs with the two requests made one after the other and is red.
"""
import threading

import pytest

import test_concurrent_launches_measure_the_egress_once as egress
from test_concurrent_launches_measure_the_egress_once import real_network, servers  # noqa: F401 - fixtures

SLOW = 3.0


def test_a_slow_machine_does_not_make_the_two_proxies_wait_for_each_other(real_network, servers, monkeypatch):  # noqa: F811
    egress.test_requests_through_two_proxies_do_not_wait_for_each_other(
        real_network, lambda **kw: servers(**{**kw, "delay": SLOW}), monkeypatch)


def test_two_requests_made_one_after_the_other_are_red(real_network, servers, monkeypatch):  # noqa: F811
    one_at_a_time = threading.Lock()
    seen_of = egress.seen_of

    both = threading.Barrier(2)

    def queued(proxy, **limits):
        if not one_at_a_time.acquire(blocking=False):
            both.abort()   # this request is behind the other one, so the other one can never be met: said by the order, not by a clock
            one_at_a_time.acquire()
        try:
            return seen_of(proxy, **limits)
        finally:
            one_at_a_time.release()

    monkeypatch.setattr(egress, "seen_of", queued)
    monkeypatch.setattr(egress, "meeting", lambda: both)
    with pytest.raises(AssertionError, match="queued behind each other"):
        egress.test_requests_through_two_proxies_do_not_wait_for_each_other(real_network, servers, monkeypatch)
