"""A wait on the commit or on DOMContentLoaded asks the engine of firefox-80 to say them at once.

The engine may tell the commit and the DOMContentLoaded of a document late unless the client says it is waiting for them
(`Page.setEarlySignals`, engine 80): the core turns the command on for as long as such a wait lasts, once per frame, and
off when the last one ends, however it ends.

Which engine that is comes from the connection (`Connection.browser_version`, set by `launch`), so no caller of
`Lifecycle` can leave it out.

A state machine fed by events, tested by feeding it events: no browser and no clock. The launch is the one with the
fake browser on real pipes.
"""
from __future__ import annotations

import pytest

from _exit_support import a_session_without_a_proxy
from invisible_core.juggler import connection
from invisible_core.juggler.connection import EventListeners, ProtocolError
from invisible_core.juggler.injected import FrameDetached
from invisible_core.juggler.lifecycle import Lifecycle
from test_a_launch_has_one_deadline import _Browser

# The only time limit: what bounds a hang if a wait below is never answered.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

ON = ("Page.setEarlySignals", "F1", True)
OFF = ("Page.setEarlySignals", "F1", False)
NAVIGATE = ("Page.navigate", "F1")

#: What the engine says of a navigation that reaches its load, all of it after the reply's place in the stream.
ARRIVES = (("Page.navigationStarted", {"frameId": "F1", "navigationId": "N2"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N2", "url": "http://x/2"}),
           ("Page.eventFired", {"frameId": "F1", "name": "DOMContentLoaded"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))


class Engine(EventListeners):
    """A connection that records the commands, and answers `Page.navigate` with `navigating`."""

    def __init__(self, navigating=ARRIVES, version="162.0") -> None:
        super().__init__()
        self.browser_version = version
        self.sent: list = []
        self.replies: list = []
        self.navigating = navigating

    def send(self, method, params=None, session=None, timeout=None):
        return None

    def send_async(self, method, params=None, session=None, on_done=None):
        return None

    def send_placed(self, method, params=None, session=None, timeout=None, on_done=None):
        self.sent.append((method, params["frameId"]))
        if isinstance(self.navigating, Exception):
            raise self.navigating
        place = self.delivered
        for event, told in self.navigating:
            self.dispatch_event(event, told, "S1")
        return {"navigationId": "N2"}, place

    def post(self, method, params=None, session=None, on_done=None):
        if method == "Page.setEarlySignals":
            assert session == "S1"
            self.sent.append((method, params["frameId"], params["enabled"]))
            self.replies.append(on_done)


def loaded(version="162.0", navigating=ARRIVES):
    """A page on a loaded document, frame F1, on an engine of this version."""
    engine = Engine(navigating, version)
    page = Lifecycle(engine, "S1")
    for method, params in (
            ("Page.frameAttached", {"frameId": "F1"}),
            ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N1"}),
            ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N1", "url": "http://x/"}),
            ("Page.eventFired", {"frameId": "F1", "name": "DOMContentLoaded"}),
            ("Page.eventFired", {"frameId": "F1", "name": "load"})):
        engine.dispatch_event(method, params, "S1")
    return engine, page


@pytest.mark.parametrize("until", ["commit", "domcontentloaded"])
def test_a_goto_asks_before_it_navigates_and_stops_asking_when_it_has_arrived(until):
    engine, page = loaded()
    page.goto("http://x/2", frame_id="F1", until=until, timeout=None)
    assert engine.sent == [ON, NAVIGATE, OFF]


def test_a_goto_to_the_load_asks_nothing():
    engine, page = loaded()
    page.goto("http://x/2", frame_id="F1", until="load", timeout=None)
    assert engine.sent == [NAVIGATE]


@pytest.mark.parametrize("state", ["load", "networkidle", "networkidle2", None])
def test_a_wait_for_another_state_asks_nothing(state):
    engine, page = loaded()
    page.new_navigation_wait("F1", page.mark("F1"), state, timeout=None).drop()
    assert engine.sent == []


@pytest.mark.parametrize("state", ["commit", "domcontentloaded"])
def test_a_wait_of_a_history_command_asks_while_it_lasts(state):
    """`reload`, `go_back` and `go_forward` wait in `new_navigation_wait`."""
    engine, page = loaded()
    wait = page.new_navigation_wait("F1", page.mark("F1"), state, timeout=None)
    assert engine.sent == [ON]
    wait.drop()
    wait.drop()
    assert engine.sent == [ON, OFF]


def test_two_waits_on_one_frame_ask_once_and_stop_with_the_last():
    engine, page = loaded()
    first = page.state_wait("F1", "domcontentloaded", timeout=None)
    second = page.state_wait("F1", "commit", timeout=None)
    assert engine.sent == [ON]
    first.drop()
    assert engine.sent == [ON]
    second.drop()
    assert engine.sent == [ON, OFF]


def test_each_frame_has_its_own_count():
    engine, page = loaded()
    engine.dispatch_event("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}, "S1")
    one = page.state_wait("F1", "commit", timeout=None)
    other = page.state_wait("F2", "commit", timeout=None)
    other.drop()
    one.drop()
    assert engine.sent == [ON, ("Page.setEarlySignals", "F2", True), ("Page.setEarlySignals", "F2", False), OFF]


def test_a_navigation_the_engine_refuses_stops_asking():
    engine, page = loaded(navigating=ProtocolError("Page.navigate: invalid url"))
    with pytest.raises(ProtocolError, match="invalid url"):
        page.goto("nowhere", frame_id="F1", until="domcontentloaded", timeout=None)
    assert engine.sent == [ON, NAVIGATE, OFF]


def test_a_frame_that_leaves_during_the_wait_stops_asking():
    engine, page = loaded(navigating=(("Page.frameDetached", {"frameId": "F1"}),))
    with pytest.raises(FrameDetached):
        page.goto("http://x/2", frame_id="F1", until="domcontentloaded", timeout=None)
    assert engine.sent == [ON, NAVIGATE, OFF]


@pytest.mark.parametrize("version", ["156.0", "159.0", "161.0.2"])
def test_an_older_engine_is_never_sent_the_command(version):
    engine, page = loaded(version)
    page.goto("http://x/2", frame_id="F1", until="domcontentloaded", timeout=None)
    assert engine.sent == [NAVIGATE]


@pytest.mark.parametrize("version", [None, "", "0.0", "nightly"])
def test_a_connection_that_does_not_say_its_version_is_an_error_never_a_silence(version):
    """`0.0` is what `read_version` returns for a binary with no readable `application.ini`."""
    engine, page = loaded(version)
    with pytest.raises(RuntimeError, match="does not say the version of its browser"):
        page.goto("http://x/2", frame_id="F1", until="domcontentloaded", timeout=None)
    assert engine.sent == []


class Reply:
    def __init__(self, refusal) -> None:
        self.refusal = refusal

    def outcome(self):
        raise self.refusal


def test_only_the_refusal_of_a_frame_that_left_is_ignored():
    engine, page = loaded()
    page.state_wait("F1", "commit", timeout=None).drop()
    heard = engine.replies[0]
    heard(Reply(ProtocolError("Page.setEarlySignals: Failed to find frame with id = F1")))
    with pytest.raises(ProtocolError, match="no method"):
        heard(Reply(ProtocolError("Page.setEarlySignals: no method of that name")))


def test_a_launched_connection_says_the_version_of_application_ini(tmp_path, monkeypatch):
    (tmp_path / "application.ini").write_text("[App]\nVersion=162.0\n", encoding="utf-8")
    browser = _Browser()
    monkeypatch.setattr(connection, "_spawn_windows", browser.spawn)
    monkeypatch.setattr(connection, "_spawn_posix", browser.spawn)
    c = connection.launch(str(tmp_path / "firefox"), str(tmp_path / "profile"),
                          proxy_command=a_session_without_a_proxy())
    try:
        assert c.browser_version == "162.0"
    finally:
        c.close()
