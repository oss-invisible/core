"""The hand of a context (`keyboard.Hand`): it is waited for no longer than the command that asks for it, and it brings a page to the
front when a command takes it, never in the middle of one and never for a release.

No browser: the hand is a queue, and the page is what it is asked to send."""
import threading

import pytest

from invisible_core.juggler import keyboard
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


def test_a_release_brings_no_page_to_the_front():
    taken = []

    class Recorder(keyboard.Hand):
        def take(self, page=None, deadline=None):
            taken.append(page)
            return super().take(None, deadline)

    class Connection:
        def send(self, method, params=None, *, session=None, timeout=None):
            return {}

    keys = keyboard.Keyboard(Connection(), "opener", acts=None, hand=Recorder())
    keys.down("Enter")
    assert taken and all(p is keys for p in taken)
    taken.clear()
    keys.up("Enter")
    assert taken and all(p is None for p in taken)
