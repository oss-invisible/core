"""A page sees a server-reflexive candidate or not depending on the PROXY, never on the speed of the host that measured it,
and never on a hold it can see.

The known-bad input: the core measured a SOCKS5 proxy's UDP exit with a wall-clock budget of its own, three seconds from
the start of the measurement. A host that took longer to get its first answer (a loaded runner, a slow first connection
through the proxy) read the same proxy as ``unmeasured`` and the page saw no srflx; a fast host read it ``coherent``. Same
proxy, two pages.

The rule now:

* the measurement has no deadline of its own: it ends by an answer, a refusal, the control connection closing, or the end
  of nICEr's own STUN schedule (the time Firefox itself gives a STUN server, 11.1 s);
* a launch and a context WAIT for the final verdict BEFORE the proxy is sent to the engine: the engine is told ``whole`` or ``none``
  and nothing else (no value for "still running", no later command that completes the declaration);
* a launch has no way to be handed a verdict that is not final: it is given the exit, whose verdict is derived from its probe, and the
  road of the exit (``whole`` for ``coherent``, ``none`` for the rest) is what the first command carries;
* a browser keeps the final verdict of a proxy endpoint for its own life: only the first context with it pays the wait.

The clock of the measurement is the module's (`_udp_exit.time`): a test moves it past three seconds and releases the
answer afterwards, which is a slow host without a slow test.
"""
from __future__ import annotations

import socket
import struct
import threading
import time
import types

import pytest

from _exit_support import echoes
from _udp_gateway import FakeStun, UdpGateway  # END_OF_THE_COUNT is imported by the one test that sends it: the rows of ci/regressions.json run on the parent of 6f84a79, whose helper has no marker

from invisible_core import _geo, _udp_exit
from invisible_core._proxy import UDP_EXIT_VALUES

#: A hang bound only (the plugin kills a test that never ends and fails it with its name and stack): no test waits on a number of
#: seconds, each waits on the event the product promises.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]

EXIT = "203.0.113.7"
OTHER = "198.51.100.4"
FINAL = ("coherent", "no", "unmeasured")


@pytest.fixture
def stuns():
    made = []

    def make(mapped_ip=EXIT, count=2, **kw):
        for _ in range(count):
            made.append(FakeStun(mapped_ip, **kw))
        return ["%s:%d" % s.address for s in made[-count:]]

    yield make
    for s in made:
        s.close()


@pytest.fixture(autouse=True)
def _geoip_of_the_exits(monkeypatch):
    """A context with a proxy of its own takes its zone, language and position from the exit of that proxy, so the geoip lookups
    know the two exits of this file (the zone and the point are made up; nothing here is about them)."""
    from _exit_support import stub_geoip
    stub_geoip(monkeypatch, {EXIT: ("Europe/Rome", "IT", (41.9, 12.5)), OTHER: ("Asia/Tokyo", "JP", (35.7, 139.7))})


def _slow_host(monkeypatch):
    """The module's clock, movable: ``jump(seconds)`` is that much time passing on the host."""
    offset = [0.0]
    real = time.monotonic
    monkeypatch.setattr(_udp_exit, "time", types.SimpleNamespace(monotonic=lambda: real() + offset[0], sleep=time.sleep))

    def jump(seconds):
        offset[0] += seconds

    return jump


class _FrozenClock:
    """The module's clock, STOPPED: it reads 0.0 until ``jump(seconds)`` moves it, and it counts its readings. The real time a
    test takes to look at the gateway then changes nothing the measurement does, and the readings say where the measurement's
    loop is (each pass of it reads the clock twice before it sends or waits)."""

    def __init__(self):
        self.now = 0.0
        self.reads = 0

    def monotonic(self):
        self.reads += 1
        return self.now

    def jump(self, seconds):
        self.now += seconds


def _frozen_host(monkeypatch):
    clock = _FrozenClock()
    monkeypatch.setattr(_udp_exit, "time", types.SimpleNamespace(monotonic=clock.monotonic, sleep=time.sleep))
    return clock


def _let_the_loop_see(clock, seconds, ended):
    """Move the stopped clock on by ``seconds`` and wait until the measurement has LOOKED at it: its loop reads the clock twice a
    pass and a pass that began before the jump may have read the old time, so four readings are two whole passes after it.
    ``ended()`` is a measurement that stopped before that (it reads no more): the caller's assertion says what that means.
    Nothing here waits for time to pass, so what the caller asserts next is a fact about the measurement, not about a timeout."""
    before = clock.reads
    clock.jump(seconds)
    _wait_for(lambda: clock.reads >= before + 4 or ended(), "the measurement never looked at its clock after the jump")


def _wait_for(condition, what):
    """Poll the outcome until it holds, with no duration: a yield to the other threads between looks. ``what`` names the event
    awaited; a wait that never ends is the hang bound's (``pytest.mark.timeout``), which fails the test with this frame in its stack."""
    while not condition():
        time.sleep(0)


class _Conn:
    """The pipe of a browser, recording what is sent: just enough of a connection for a `Browser` to be built on."""

    def __init__(self):
        self.sent = []
        self._contexts = 0

    def send(self, command, params=None, timeout=None):
        self.sent.append((command, dict(params or {})))
        if command == "Browser.createBrowserContext":
            self._contexts += 1
            return {"browserContextId": "ctx-%d" % self._contexts}
        return {}

    def startup_send(self, command, params=None):
        self.sent.append((command, dict(params or {})))

    def add_listener(self, listener):
        pass

    def add_close_listener(self, listener):
        pass

    def close(self):
        pass

    def proxy_commands(self):
        return [(c, p) for c, p in self.sent if c in ("Browser.setContextProxy", "Browser.setBrowserProxy")]


def _browser(servers):
    from invisible_core.juggler.instance import Browser
    conn = _Conn()
    return Browser(conn, "70.0", udp_stun_servers=servers), conn


def _in_a_thread(function):
    box = {}

    def run():
        try:
            box["value"] = function()
        except BaseException as exc:  # noqa: BLE001 - handed back to the test
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, box


# (1) the slow host: the same proxy, the same answer ---------------------------------------------------------------
def test_an_answer_that_comes_after_three_seconds_is_still_the_answer(stuns, monkeypatch):
    """RED ON THE OLD CODE: ``unmeasured``. The relay holds the answer; the host's clock passes three seconds (the old
    budget); the relay answers. The proxy is the same and the answer is the same: ``coherent``."""
    clock = _frozen_host(monkeypatch)
    release = threading.Event()
    with UdpGateway(hold=release) as gw:
        measurement = _udp_exit.start_measurement(gw.proxy, stuns(EXIT))
        verdict = measurement.verdict_for(EXIT, None)
        _wait_for(lambda: gw.datagrams, "the measurement never asked")
        _let_the_loop_see(clock, 4.0, lambda: verdict.final)
        assert not verdict.final, "the measurement ended (%r) when the clock passed three seconds, with its answer on the way" % verdict.value
        release.set()
        assert measurement.result(EXIT, None) == "coherent"


def test_the_same_slow_answer_through_another_exit_is_no_and_not_unmeasured(stuns, monkeypatch):
    clock = _frozen_host(monkeypatch)
    release = threading.Event()
    with UdpGateway(hold=release) as gw:
        measurement = _udp_exit.start_measurement(gw.proxy, stuns(OTHER))
        verdict = measurement.verdict_for(EXIT, None)
        _wait_for(lambda: gw.datagrams, "the measurement never asked")
        _let_the_loop_see(clock, 4.0, lambda: verdict.final)
        assert not verdict.final, "the measurement ended (%r) when the clock passed three seconds, with its answer on the way" % verdict.value
        release.set()
        assert measurement.result(EXIT, None) == "no"


# (2) what ends it ------------------------------------------------------------------------------------------------
def test_no_answer_at_all_ends_by_nicers_schedule_and_not_before(stuns, monkeypatch):
    """Silence is final only at the end of the schedule: one second short of it the verdict is not final."""
    clock = _frozen_host(monkeypatch)
    with UdpGateway(silent=True) as gw:
        measurement = _udp_exit.start_measurement(gw.proxy, stuns(EXIT))
        verdict = measurement.verdict_for(EXIT, None)
        _wait_for(lambda: gw.datagrams, "the measurement never asked")
        _let_the_loop_see(clock, _udp_exit.END - 1.0, lambda: verdict.final)
        assert not verdict.final, "ended (%r) a second before the end of nICEr's schedule" % verdict.value
        clock.jump(1.5)
        assert verdict.wait() == "unmeasured"
        assert verdict.final


def test_an_exit_told_later_ends_the_measurement_in_the_round_of_its_answer(stuns, monkeypatch):
    """RED ON THE OLD CODE: still running. The relay answers over IPv4 to the first transmission, the exit (IPv4 only) is known
    0.2 s later, and the IPv6 server never answers. The transmission that follows the round of the answer (0.1 s) is due, so
    the measurement ends; counted from the transmissions made by then, it waited for the one at 0.3 s."""
    clock = _frozen_host(monkeypatch)
    heard = threading.Event()
    parse = _udp_exit._parse_reply

    def parse_and_tell(datagram, transaction_ids):
        address = parse(datagram, transaction_ids)
        if address is not None:
            heard.set()
        return address

    monkeypatch.setattr(_udp_exit, "_parse_reply", parse_and_tell)
    with UdpGateway() as gw:
        measurement = _udp_exit.start_measurement(gw.proxy, stuns(EXIT, count=1) + ["[2001:db8::1]:3478"])
        heard.wait()
        _let_the_loop_see(clock, 0.0, lambda: False)      # the answer is taken in, still in the first round
        _let_the_loop_see(clock, 0.2, lambda: False)
        verdict = measurement.verdict_for(EXIT, None)
        _let_the_loop_see(clock, 0.0, lambda: measurement._finished.is_set())
        assert measurement._finished.is_set(), "the measurement still waits for a later transmission of the schedule"
        assert verdict.wait() == "coherent"


def test_the_end_of_the_schedule_is_where_the_engine_gives_up():
    """Seven transmissions, the timer doubling from 100 ms, then 16 rto: the loop of `stun_client_ctx.cpp`."""
    sends, end = _udp_exit.nicer_schedule()
    assert sends == (0.0, 0.1, 0.3, 0.7, 1.5, 3.1, 6.3)
    assert end == 11.1
    assert (sends, end) == (_udp_exit.SCHEDULE, _udp_exit.END)


def test_the_control_connection_closing_ends_it_at_once(stuns, monkeypatch):
    """The association dies with its control connection: nothing more can come, so nothing is waited for.

    The clock of the measurement is stopped (``_frozen_host``) and never moves, so the schedule cannot end: the verdict that
    ends is ended by the closing of the connection and not by the schedule."""
    _frozen_host(monkeypatch)
    with UdpGateway(close_after_associate=True) as gw:
        verdict = _udp_exit.start_measurement(gw.proxy, stuns(EXIT)).verdict_for(EXIT, None)
        assert verdict.wait() == "unmeasured"


def test_a_refusal_ends_it_at_once_as_no(stuns, monkeypatch):
    """The clock is stopped and never moves: the verdict is ended by the refusal and not by the schedule."""
    _frozen_host(monkeypatch)
    with UdpGateway(associate_reply=7) as gw:
        assert _udp_exit.start_measurement(gw.proxy, stuns(EXIT)).verdict_for(EXIT, None).wait() == "no"


def test_an_answer_ends_it_at_once_whatever_is_left_of_the_schedule(stuns, monkeypatch):
    """The clock is stopped and never moves: the whole schedule is left, and the verdict is ended by the answer."""
    _frozen_host(monkeypatch)
    with UdpGateway() as gw:
        assert _udp_exit.start_measurement(gw.proxy, stuns(EXIT)).verdict_for(EXIT, None).wait() == "coherent"


def test_what_fell_due_while_the_association_was_made_is_sent_once(stuns, monkeypatch):
    """The engine holds the datagrams of a gather while its association is made and sends each distinct one once; the
    measurement does the same: after a long wait it sends ONE round, not one per round that fell due.

    Nothing here is a wait for the real time to pass. The clock is stopped (``_frozen_host``), so only the first round (due at
    0 s, one datagram per server) is sent; the jump makes six more rounds due at once; the loop of the measurement is known
    to have gone round twice after the jump (its readings of the clock), so everything it was going to send is sent; and a
    marker sent to the relay after that comes out of the relay's log after all of it (one socket takes datagrams in the order
    they were sent). What is counted is what was in the log before the marker."""
    clock = _frozen_host(monkeypatch)
    release = threading.Event()
    with UdpGateway(hold=release) as gw:
        verdict = _udp_exit.start_measurement(gw.proxy, stuns(EXIT, count=2)).verdict_for(EXIT, None)
        _wait_for(lambda: len(gw.datagrams) >= 2, "the first round (two servers) never arrived")
        first = len(gw.datagrams)
        before_the_jump = clock.reads
        clock.jump(10.0)         # every round of the schedule but the last is now due
        # A pass that began before the jump may have read the old time; two whole passes after it cannot all have.
        _wait_for(lambda: clock.reads >= before_the_jump + 4, "the measurement never went round again after the jump")
        from _udp_gateway import END_OF_THE_COUNT

        marker = END_OF_THE_COUNT
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.sendto(bytes([0, 0, 0, 1]) + socket.inet_aton("127.0.0.1") + struct.pack("!H", 9) + marker, gw.relay_address)
        _wait_for(lambda: any(d[2] == marker for d in gw.datagrams), "the relay never took in the marker")
        total = [d[2] for d in gw.datagrams].index(marker)
        release.set()
        assert verdict.wait() == "coherent"
    assert (first, total) == (2, 4), (
        "expected the first round (2 datagrams, one per server) and then ONE round for all that fell due (4 in all); "
        "saw %d after the first round and %d in all" % (first, total))


def test_a_measurement_that_dies_still_ends_its_verdict(monkeypatch):
    """A verdict that never ends would hold a launch for good: a thread that crashes ends it ``unmeasured``."""
    def boom(*args, **kwargs):
        raise MemoryError("not an Exception")

    monkeypatch.setattr(_udp_exit, "probe_udp_exit", boom)
    measurement = _udp_exit.start_measurement({"server": "socks5://127.0.0.1:9"}, ["127.0.0.1:9"])
    assert measurement.verdict_for(EXIT, None).wait() == "unmeasured"


# (3) the verdict object ------------------------------------------------------------------------------------------
def test_a_verdict_is_not_final_until_it_is_and_final_for_good():
    verdict = _udp_exit.UdpVerdict()
    assert verdict.value is None and not verdict.final
    assert verdict.wait(0) is None
    verdict.finish("coherent")
    verdict.finish("no")               # a second word changes nothing
    assert verdict.value == "coherent" and verdict.final
    with pytest.raises(ValueError):
        _udp_exit.UdpVerdict().finish("pending")


def test_there_is_no_value_for_a_verdict_still_running():
    """What the engine can be told is the three final values and nothing else: no `pending`, and no command that
    completes a declaration later."""
    from invisible_core.juggler import protocol
    assert tuple(UDP_EXIT_VALUES) == FINAL
    assert _udp_exit.FINAL_VALUES == FINAL
    assert "setProxyUdp" not in open(protocol.__file__, encoding="utf-8").read()


# (4) a context waits for the final verdict, then declares it -------------------------------------------------------
def test_a_context_with_a_proxy_does_not_return_before_the_verdict_is_final(stuns, monkeypatch):
    """RED ON THE OLD CODE: past the old three seconds the context was declared ``unmeasured`` while the answer was still on
    its way. Now `new_context` does not return, and sends no proxy, until the verdict is final; then it declares it."""
    echoes(monkeypatch, v4=EXIT)
    clock = _frozen_host(monkeypatch)
    release = threading.Event()
    browser, conn = _browser(stuns(EXIT))
    with UdpGateway(hold=release) as gw:
        thread, box = _in_a_thread(lambda: browser.new_context({"proxy": gw.proxy}))
        _wait_for(lambda: gw.datagrams, "the measurement never asked")
        _let_the_loop_see(clock, 4.0, lambda: not thread.is_alive())
        assert thread.is_alive(), "new_context returned before the verdict was final: %r" % (box,)
        assert conn.proxy_commands() == [], "the engine was told a proxy before its verdict was final"
        release.set()
        thread.join()
        assert not thread.is_alive() and "error" not in box, box
    (command, params), = conn.proxy_commands()
    assert command == "Browser.setContextProxy" and params["road"]["exit"]["udp"] == "whole"
    assert params["browserContextId"] == "ctx-1"


@pytest.mark.parametrize("mapped, declared", [(EXIT, "whole"), (OTHER, "none")])
def test_a_context_proxy_carries_a_final_value_and_nothing_else_is_sent(stuns, monkeypatch, mapped, declared):
    echoes(monkeypatch, v4=EXIT)
    browser, conn = _browser(stuns(mapped))
    with UdpGateway() as gw:
        browser.new_context({"proxy": gw.proxy})
    (command, params), = conn.proxy_commands()
    assert params["road"]["exit"]["udp"] == declared
    assert not [c for c, _ in conn.sent if "ProxyUdp" in c], "a command that completes a declaration later was sent"
    assert all(p["road"]["exit"]["udp"] in ("whole", "none") and "udp" not in p for _, p in conn.sent if "road" in p)


def test_a_context_proxy_that_cannot_be_measured_is_declared_none_not_held(monkeypatch):
    """The conftest answers an `error` for a proxy that is not on loopback: the verdict is final at once, as unmeasured, and the road
    of the exit is ``none``."""
    echoes(monkeypatch, v4=EXIT)
    browser, conn = _browser(None)
    browser.new_context({"proxy": {"server": "socks5://192.0.2.1:1080"}})
    (command, params), = conn.proxy_commands()
    assert params["road"]["exit"]["udp"] == "none"


# (5) a launch is handed a final verdict ---------------------------------------------------------------------------
def _launch(monkeypatch, proxy, exit=None, servers=None, captured=None):
    """`instance.launch` against a fake connection: returns (Browser, the connection's `launch` keywords)."""
    from invisible_core.juggler import instance
    conn = _Conn()
    captured = {} if captured is None else captured

    def fake_connection_launch(executable, profile, **kw):
        captured["started"] = True
        captured.update(kw)
        return conn

    class _Files:
        profile = "profile"
        env = {}

        def remove(self):
            pass

    monkeypatch.setattr(instance.connection, "launch", fake_connection_launch)
    monkeypatch.setattr(instance, "SessionFiles", lambda *a, **k: _Files())
    monkeypatch.setattr(instance, "write_user_js", lambda *a, **k: None)
    monkeypatch.setattr(instance, "read_version", lambda executable: "70.0")
    browser = instance.launch("firefox", prefs={}, profile_dir="p", proxy=proxy, exit=exit, udp_stun_servers=servers)
    return browser, captured


def test_a_launch_is_given_an_exit_and_never_a_verdict_to_wait_for():
    """CHANGED with the road on the pipe. A launch handed a ``UdpVerdict`` that was not final, or a word that was no verdict, was
    refused: ``instance.launch`` and ``launch_proxy_command`` took the verdict as a parameter. They take the EXIT now (required,
    keyword-only, no default), and its verdict is derived from its probe (``Exit.udp_verdict``), so a verdict that is not final cannot
    reach the first command: there is no parameter to hand it by."""
    import inspect

    from invisible_core.juggler import instance
    for function in (instance.launch, _udp_exit.launch_proxy_command):
        parameters = inspect.signature(function).parameters
        assert "udp_exit" not in parameters, function.__qualname__
        assert parameters["exit"].kind is inspect.Parameter.KEYWORD_ONLY and parameters["exit"].default is inspect.Parameter.empty
    with pytest.raises(TypeError):
        _udp_exit.launch_proxy_command({"server": "socks5://10.0.0.1:1080"}, udp_exit=_udp_exit.UdpVerdict(), exit=None)


def test_a_launch_given_an_exit_declares_the_road_of_its_verdict(monkeypatch):
    from _exit_support import an_exit
    from invisible_core._exit import UdpProbe
    proxy = {"server": "socks5://10.0.0.1:1080"}
    refused = an_exit(EXIT, udp=UdpProbe("refused"))
    browser, captured = _launch(monkeypatch, proxy, refused)
    method, params = captured["proxy_command"]
    assert method == "Browser.setBrowserProxy" and params["road"]["exit"]["udp"] == "none" and "udp" not in params
    for probe, road in ((UdpProbe("mapped", EXIT, None), "whole"), (UdpProbe("refused"), "none"), (UdpProbe("silent"), "none")):
        assert _udp_exit.launch_proxy_command(proxy, exit=an_exit(EXIT, udp=probe))[1]["road"]["exit"]["udp"] == road, probe
    assert _udp_exit.launch_proxy_command(proxy, exit=None)[1]["road"]["exit"]["udp"] == "none"


def test_the_geo_step_waits_and_its_answer_is_final(stuns, monkeypatch):
    from invisible_core import prepare_session_geo
    echoes(monkeypatch, v4=EXIT)
    clock = _frozen_host(monkeypatch)
    release = threading.Event()
    with UdpGateway(hold=release) as gw:
        thread, box = _in_a_thread(lambda: prepare_session_geo("Asia/Tokyo", gw.proxy, udp_stun_servers=stuns(EXIT)))
        _wait_for(lambda: gw.datagrams, "the measurement never asked")
        _let_the_loop_see(clock, 4.0, lambda: not thread.is_alive())
        assert thread.is_alive(), "the geo step returned before the verdict was final: %r" % (box,)
        release.set()
        thread.join()
    assert box["value"].exit.udp_verdict == "coherent"


# (6) the browser keeps the final verdict of an endpoint, for its own life -----------------------------------------
def test_two_contexts_with_one_proxy_endpoint_run_one_measurement_and_the_second_does_not_wait(stuns, monkeypatch):
    """RED ON THE OLD CODE: every context measured again."""
    echoes(monkeypatch, v4=EXIT)
    browser, conn = _browser(stuns(EXIT))
    with UdpGateway() as gw:
        browser.new_context({"proxy": gw.proxy})
        assert gw.associates == 1
        asked = len(gw.datagrams)
        # From here the relay answers nothing and the clock of the measurement is stopped: a second context that waited for a
        # measurement would never return (the hang bound would end it), so its return is the proof that it did not wait.
        gw.silent = True
        _frozen_host(monkeypatch)
        browser.new_context({"proxy": dict(gw.proxy)})
        assert gw.associates == 1 and len(gw.datagrams) == asked, "the second context measured again"
    declared = [p["road"]["exit"]["udp"] for c, p in conn.proxy_commands()]
    assert declared == ["whole", "whole"]


class _WatchedFlights(dict):
    """The cache's table of the measurements in flight, counting how many contexts have REACHED the lock of an endpoint (the first
    takes it and measures; each other one stops there until it is released), so a test can wait for that instead of for time."""

    def __init__(self):
        super().__init__()
        self.arrived = 0
        self._count = threading.Lock()

    def setdefault(self, key, default=None):
        if key not in self:
            super().__setitem__(key, _WatchedFlight(default, self))
        return self[key]


class _WatchedFlight:
    def __init__(self, lock, flights):
        self._lock, self._flights = lock, flights

    def __enter__(self):
        with self._flights._count:
            self._flights.arrived += 1
        return self._lock.__enter__()

    def __exit__(self, *exc):
        return self._lock.__exit__(*exc)


def test_contexts_made_at_the_same_time_with_one_endpoint_share_the_one_measurement(stuns, monkeypatch):
    echoes(monkeypatch, v4=EXIT)
    release = threading.Event()
    browser, conn = _browser(stuns(EXIT))
    flights = browser.exit_cache._flights = _WatchedFlights()
    with UdpGateway(hold=release) as gw:
        runs = [_in_a_thread(lambda: browser.new_context({"proxy": gw.proxy})) for _ in range(3)]
        _wait_for(lambda: gw.datagrams, "the measurement never asked")
        # All three are at the endpoint's lock: one holds it and measures, the other two are stopped there, and nothing the
        # test does from here lets either of them measure on its own.
        _wait_for(lambda: flights.arrived == 3, "the three contexts never all reached the endpoint's lock (%d did)" % flights.arrived)
        release.set()
        for thread, box in runs:
            thread.join()
            assert not thread.is_alive() and "error" not in box, box
        assert gw.associates == 1
    assert [p["road"]["exit"]["udp"] for c, p in conn.proxy_commands()] == ["whole"] * 3


def test_another_endpoint_is_measured_again(stuns, monkeypatch):
    echoes(monkeypatch, v4=EXIT)
    browser, conn = _browser(stuns(EXIT))
    with UdpGateway() as first, UdpGateway() as second:
        browser.new_context({"proxy": first.proxy})
        browser.new_context({"proxy": second.proxy})
        browser.new_context({"proxy": first.proxy})
        assert (first.associates, second.associates) == (1, 1)


def test_the_same_host_with_other_credentials_is_another_endpoint():
    from _exit_support import an_exit
    one = _udp_exit.ExitCache.key({"server": "socks5://127.0.0.1:1080", "username": "u", "password": "p1"})
    again = _udp_exit.ExitCache.key({"server": "socks5://127.0.0.1:1080", "username": "u", "password": "p1"})
    other = _udp_exit.ExitCache.key({"server": "socks5://127.0.0.1:1080", "username": "u", "password": "p2"})
    assert one == again and one != other
    assert _udp_exit.ExitCache.key({"server": "http://127.0.0.1:8080"}) is not None, "every kind of proxy has an exit"
    assert _udp_exit.ExitCache.key({"server": "direct://"}) is None
    cache = _udp_exit.ExitCache()
    cache.remember({"server": "socks5://127.0.0.1:1080", "username": "u", "password": "p1"}, an_exit(EXIT))
    for text in (repr(one), repr(cache), str(cache)):
        assert "p1" not in text and "p2" not in text, "a credential is in what a log could print"


def test_the_cache_keeps_an_exit_that_saw_an_address_and_only_that():
    from _exit_support import an_exit
    cache = _udp_exit.ExitCache()
    proxy = {"server": "http://127.0.0.1:8080"}
    unseen = an_exit(None, error=ConnectionError("no route"))
    cache.remember(proxy, unseen)
    assert cache.exit_for(proxy, lambda: an_exit(EXIT)).seen == EXIT, "an exit that saw nothing was kept"
    cache.remember(proxy, an_exit(OTHER))
    assert cache.exit_for(proxy, lambda: pytest.fail("measured again")).seen == EXIT, "the first conclusive exit stands"


def test_a_new_browser_measures_again(stuns, monkeypatch):
    echoes(monkeypatch, v4=EXIT)
    servers = stuns(EXIT)
    with UdpGateway() as gw:
        first, _ = _browser(servers)
        first.new_context({"proxy": gw.proxy})
        assert gw.associates == 1
        second, _ = _browser(servers)
        second.new_context({"proxy": gw.proxy})
        assert gw.associates == 2, "a verdict outlived its browser"


def test_a_verdict_that_compared_no_tcp_exit_is_not_kept(stuns, monkeypatch):
    """`unmeasured` because the TCP exit could not be found says nothing of the proxy's UDP: the next context tries again."""
    echoes(monkeypatch)              # no echo can connect: the exit has no address to compare the relay with
    browser, conn = _browser(stuns(EXIT))
    # (the zone and the language the exit would decide are written by the caller: an exit nobody could see decides nothing)
    own = {"timezoneId": "Europe/Rome", "locale": "it-IT"}
    with UdpGateway() as gw:
        browser.new_context(dict(own, proxy=gw.proxy))
        echoes(monkeypatch, v4=EXIT)
        browser.new_context(dict(own, proxy=gw.proxy))
        assert gw.associates == 2
    assert [p["road"]["exit"]["udp"] for c, p in conn.proxy_commands()] == ["none", "whole"]


def test_a_launch_that_measured_a_proxy_spares_its_first_context_the_wait(stuns, monkeypatch):
    echoes(monkeypatch, v4=EXIT)
    with UdpGateway() as gw:
        from _exit_support import an_exit
        from invisible_core._exit import UdpProbe
        measured = an_exit(EXIT, udp=UdpProbe("mapped", EXIT, None))
        browser, captured = _launch(monkeypatch, gw.proxy, measured, stuns(EXIT))
        assert captured["proxy_command"][1]["road"]["exit"]["udp"] == "whole", "the verdict of the launch's exit is the one declared"
        browser.new_context({"proxy": gw.proxy})
        assert gw.associates == 0, "the launch's verdict was measured again for its own proxy"
    assert [p["road"]["exit"]["udp"] for c, p in browser.conn.proxy_commands()] == ["whole"]


def _measure_counter(monkeypatch, result):
    """``_geo.measure_exit`` replaced by one that counts its calls and gives ``result``: the measurements a test asks for."""
    from _exit_support import fake_measure_exit
    calls = []
    monkeypatch.setattr(_geo, "measure_exit", fake_measure_exit(result, calls))
    return calls


def test_the_default_context_of_a_launch_takes_the_exit_the_launch_measured_even_unseen(stuns, monkeypatch):
    """RED ON THE OLD CODE (one measurement): a proxy that shows no address (one that answers every CONNECT with a 525 after 10 s) gives an exit
    that SAW nothing, which the cache did not keep, so the default context, the launch's own and behind the same proxy in the same
    instant, measured it a second time in a row. It takes the exit the launch measured: no measurement, no second exchange, and the
    road it declares is the one of the first command."""
    from _exit_support import an_exit
    proxy = {"server": "http://127.0.0.1:9"}
    calls = _measure_counter(monkeypatch, an_exit(None, error=ConnectionError("525")))
    unseen = an_exit(None, error=ConnectionError("525"))
    browser, captured = _launch(monkeypatch, proxy, unseen, stuns(EXIT))
    browser.default_context({"proxy": proxy, "timezoneId": "Europe/Rome", "locale": "it-IT"})
    assert calls == [], "the default context measured the exit of the launch's proxy again (%d measurement)" % len(calls)
    own = [p for c, p in browser.conn.proxy_commands() if c == "Browser.setContextProxy"]
    assert len(own) == 1
    assert own[0]["road"] == captured["proxy_command"][1]["road"], "the default context declared another road than the launch's"


def test_a_context_born_after_the_launch_measures_an_exit_the_launch_did_not_see(stuns, monkeypatch):
    """The rule of a context that is not the launch's: an exit that saw no address is not kept, so the next context asks again."""
    from _exit_support import an_exit
    proxy = {"server": "http://127.0.0.1:9"}
    calls = _measure_counter(monkeypatch, an_exit(None, error=ConnectionError("525")))
    browser, _ = _launch(monkeypatch, proxy, an_exit(None, error=ConnectionError("525")), stuns(EXIT))
    browser.new_context({"proxy": proxy, "timezoneId": "Europe/Rome", "locale": "it-IT"})
    assert len(calls) == 1, "a context born after the launch did not measure the exit the launch had not seen"
