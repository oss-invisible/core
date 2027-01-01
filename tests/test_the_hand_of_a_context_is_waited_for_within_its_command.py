"""The hand of a context (`keyboard.Hand`): it is waited for no longer than the command that asks for it, and it brings a page to the
front when a command takes it, never in the middle of one and never for a release.

No browser: the hand is a queue, and the page is what it is asked to send."""
import threading
import time

import pytest

from invisible_core.juggler import keyboard, waiting
from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler.actions import Actions
from invisible_core.juggler.connection import Connection
from invisible_core.juggler.deadline import Deadline

pytestmark = pytest.mark.timeout(60)    # only bounds a hang


class _Page:
    def __init__(self, hand, session):
        self.hand, self.session, self.c, self.sent = hand, session, self, []

    def send(self, method, params=None, *, session=None, timeout=None):
        self.sent.append(method)


@pytest.fixture
def held_by_another():
    """A hand another command holds until the end of the test."""
    hand, has_it, done = keyboard.Hand(), threading.Event(), threading.Event()

    def hold():
        with hand.kept():
            hand.take()
            has_it.set()
            done.wait()

    other = threading.Thread(target=hold, daemon=True)
    other.start()
    has_it.wait()
    yield hand
    done.set()
    other.join()


def test_a_take_with_the_time_of_its_action_raises_when_it_is_over(held_by_another):
    with pytest.raises(TimeoutError):
        held_by_another.take(deadline=Deadline(0.05))


def test_a_take_without_one_is_bounded_by_the_time_of_the_command(held_by_another):
    with held_by_another.kept():
        held_by_another.keeping[threading.get_ident()] = Deadline(0.05)
        with pytest.raises(TimeoutError):
            held_by_another.take()


def test_the_front_comes_with_the_hand_and_not_in_the_middle_of_a_command():
    hand = keyboard.Hand()
    page = _Page(hand, "opener")
    hand.front = "popup"
    with hand.kept():
        hand.take(page)
        assert page.sent == ["Page.bringToFront"]
        hand.front = "popup"        # its own event opened a popup, which was born in front
        hand.take(page)
        assert page.sent == ["Page.bringToFront"] and hand.front == "popup"
        hand.front = ""             # the page says it is behind
        hand.take(page)
        assert page.sent == ["Page.bringToFront"] * 2


class _Wire:
    """One connection for the pages of a context: what each was sent, in order. It is the injected script too."""

    def __init__(self):
        self.sent, self.at = [], []    # `at`: the instant of each event in its stroke, in ms, and when it was written
        self._lock, self._pending, self._ended_sessions = threading.Lock(), {}, set()   # what `_end_session` records in

    def send(self, method, params=None, *, session=None, timeout=None):
        self.sent.append((session, (params or {}).get("type") or method))
        self.at.append(((params or {}).get("at"), time.monotonic()))
        return {}

    def call(self, frame_id, declaration, argument, **kw):
        self.sent.append((None, "focusNode"))
        return "done"


def _pages(hand, seed=None):
    wire = _Wire()
    return wire, [Actions(wire, session, None, wire, acts=PageActs(1), session_seed=seed, hand=hand) for session in "ab"]


def _meanwhile(monkeypatch, run):
    """`run` on another thread, up to where it says it is about to wait for the hand, or to its end."""
    stopped = threading.Event()
    monkeypatch.setattr(waiting, "about_to_wait", lambda _for_reply: stopped.set())

    def there():
        try:
            run()
        finally:
            stopped.set()

    thread = threading.Thread(target=there, daemon=True)
    thread.start()
    stopped.wait()
    return thread


def test_the_only_page_of_a_hand_is_not_brought_to_the_front():
    wire = _Wire()
    Actions(wire, "a", None, wire, acts=PageActs(1), hand=keyboard.Hand()).move(1, 1)
    assert wire.sent == [("a", "mousemove")]


def test_a_release_brings_no_page_to_the_front():
    hand = keyboard.Hand()
    wire, (a, b) = _pages(hand)
    b.keyboard.down("Enter")
    assert wire.sent[0] == ("b", "Page.bringToFront")
    hand.front = "a"
    wire.sent.clear()
    b.keyboard.up("Enter")
    b.mouse_up()
    assert wire.sent and "Page.bringToFront" not in [what for _, what in wire.sent]


def test_a_page_born_is_brought_to_the_front_by_its_next_command_and_not_in_the_middle_of_one():
    hand = keyboard.Hand()
    wire, (a, b) = _pages(hand)          # born one after the other: which of them is in front is not known
    b.move(1, 1)
    assert wire.sent[0] == ("b", "Page.bringToFront")
    with hand.kept():
        a.move(1, 1)
        wire.sent.clear()
        Actions(wire, "popup", None, wire, acts=PageActs(1), hand=hand)     # born of that command
        a.move(2, 2)
        assert wire.sent == [("a", "mousemove")]


def test_focus_takes_the_hand_before_it_focuses():
    hand = keyboard.Hand()
    wire, (a, b) = _pages(hand)
    b.move(1, 1)
    wire.sent.clear()
    a.focus("field", element_id="node", frame_id="frame")
    assert wire.sent == [("a", "Page.bringToFront"), (None, "focusNode")]


@pytest.mark.parametrize("press, release", [
    (lambda page: page.mouse_down(), lambda page: page.mouse_up()),
    (lambda page: page.keyboard.down("Shift"), lambda page: page.keyboard.up("Shift")),
    (lambda page: page.keyboard.down("ArrowRight"), lambda page: page.keyboard.up("ArrowRight")),
], ids=["button", "modifier", "key"])
def test_the_hand_stays_with_a_page_that_has_something_down(monkeypatch, press, release):
    monkeypatch.setattr(keyboard, "SILENT_S", 3600)      # only the release can let go: without it the join hangs and the test fails
    wire, (a, b) = _pages(keyboard.Hand())
    press(a)
    other = _meanwhile(monkeypatch, lambda: b.move(1, 1))
    assert "b" not in [session for session, _ in wire.sent], "another page came in the middle of the gesture"
    a.move(40, 40)                       # the page that holds the hand goes on
    release(a)
    other.join()
    assert wire.sent[-1][0] == "b"


def test_a_page_that_keeps_something_down_and_says_no_more_loses_the_hand(monkeypatch):
    monkeypatch.setattr(keyboard, "SILENT_S", 0.5)
    wire, (a, b) = _pages(keyboard.Hand())
    a.mouse_down()
    other = _meanwhile(monkeypatch, lambda: b.move(1, 1))
    assert "b" not in [session for session, _ in wire.sent]
    other.join()
    assert wire.sent[-1][0] == "b"


def test_a_page_born_after_the_only_other_one_closed_is_not_brought_to_the_front():
    hand, wire = keyboard.Hand(), _Wire()
    Actions(wire, "a", None, wire, acts=PageActs(1), hand=hand)
    Connection._end_session(wire, "a")
    Actions(wire, "b", None, wire, acts=PageActs(1), hand=hand).move(1, 1)
    assert wire.sent == [("b", "mousemove")]


def test_the_hand_left_with_a_page_that_closed_is_free(monkeypatch):
    monkeypatch.setattr(keyboard, "SILENT_S", 3600)      # only the close can let go: without it the join hangs and the test fails
    wire, (a, b) = _pages(keyboard.Hand())
    a.mouse_down()
    Connection._end_session(wire, "a")
    _meanwhile(monkeypatch, lambda: b.move(1, 1)).join()
    assert wire.sent[-1][0] == "b"


def _focus(hand, page):
    page.focus("field", element_id="node", frame_id="frame")


def _bring_to_front(hand, page):    # what `bring_to_front` and `switch_to.window` do in the clients
    with hand.kept():
        hand.front = ""
        hand.take(page)


def _first_key_at(wire, page):
    sent = len(wire.at)
    page.keyboard.down("a")
    return wire.at[sent][0]


@pytest.mark.parametrize("comes", [_focus, _bring_to_front], ids=["focus", "bring_to_front"])
def test_the_first_key_after_a_page_came_to_the_front_pays_the_pause(comes):
    hand = keyboard.Hand()
    wire, (a, b) = _pages(hand, seed=4251)
    b.move(1, 1)
    comes(hand, a)
    assert _first_key_at(wire, a) > 100      # the shortest pause of any typist is well above it
    a.keyboard.up("a")
    assert _first_key_at(wire, a) == 0       # once


@pytest.mark.parametrize("gesture", [
    lambda page: page.move(5, 5),
    lambda page: page._notch(0, 1),
], ids=["mouse", "wheel"])
def test_a_gesture_after_the_page_came_to_the_front_leaves_the_keys_no_pause(gesture):
    hand = keyboard.Hand()
    wire, (a, b) = _pages(hand, seed=4251)
    b.move(1, 1)
    _focus(hand, a)
    gesture(a)
    assert _first_key_at(wire, a) == 0


def test_a_click_that_lasts_longer_than_the_limit_keeps_the_hand_to_its_release(monkeypatch):
    monkeypatch.setattr(keyboard, "SILENT_S", 0.3)
    wire, (a, b) = _pages(keyboard.Hand())
    released = threading.Event()
    there = threading.Thread(target=lambda: a._click_at_point((1, 1), delay_ms=1500), daemon=True)
    there.start()
    while "mouseup" not in [what for _, what in wire.sent]:    # written at once, due 1.5 s on
        time.sleep(0.01)
    down = wire.at[[what for _, what in wire.sent].index("mousedown")][1]
    b.move(2, 2)
    there.join()
    moved = wire.at[[session for session, _ in wire.sent].index("b", 1 + [what for _, what in wire.sent].index("mouseup"))][1]
    assert moved - down >= 1.45


def test_a_page_said_to_be_behind_by_another_command_keeps_the_hand_with_what_is_down(monkeypatch):
    monkeypatch.setattr(keyboard, "SILENT_S", 3600)
    hand = keyboard.Hand()
    wire, (a, b) = _pages(hand)
    with hand.kept():
        a.mouse_down()
        hand.front = ""          # what a command of another page writes before it asks for the hand (`_states`)
    other = _meanwhile(monkeypatch, lambda: b.move(1, 1))
    assert "b" not in [session for session, _ in wire.sent]
    a.mouse_up()
    other.join()
    assert wire.sent[-1][0] == "b"
