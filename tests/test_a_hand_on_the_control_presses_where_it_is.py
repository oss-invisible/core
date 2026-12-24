"""A user who presses a control again does not move the mouse: the pointer is on it and the pause was short (F340)."""
from invisible_core import juggler
from invisible_core.juggler.actions import Actions

PERSONA = juggler.PointerPersona.from_seed(4242)
BOX = (100.0, 100.0, 160.0, 60.0)
INSIDE = (170.0, 120.0)


def test_a_pointer_that_rests_on_the_control_after_a_short_pause_stays():
    assert juggler.presses_where_it_is(PERSONA, INSIDE, BOX, 50.0)
    assert juggler.presses_where_it_is(PERSONA, (100.0, 100.0), BOX, PERSONA.pause_median_ms - 1)


def test_a_pointer_outside_a_long_pause_a_held_button_or_no_event_yet_move():
    assert not juggler.presses_where_it_is(PERSONA, (260.0, 120.0), BOX, 50.0)
    assert not juggler.presses_where_it_is(PERSONA, (170.0, 99.0), BOX, 50.0)
    assert not juggler.presses_where_it_is(PERSONA, INSIDE, BOX, PERSONA.pause_median_ms)
    assert not juggler.presses_where_it_is(PERSONA, INSIDE, BOX, None)


class _Connection:
    def __init__(self):
        self.sent = []

    def send(self, method, params, **_):
        self.sent.append((params["type"], params["x"], params["y"]))
        return {}


def _page():
    connection = _Connection()
    return Actions(connection, "S", None, None, acts=juggler.PageActs(1), session_seed=4242), connection


def test_the_second_press_on_the_same_point_sends_no_move():
    page, connection = _page()
    assert page.pointer_rest_ms() is None
    page._approach((170.0, 120.0))
    with page.resting():
        page._approach((170.0, 120.0))
    assert connection.sent == [("mousemove", 170.0, 120.0)]
    assert page.pointer_rest_ms() is not None


def test_only_a_resting_hand_skips_the_move():
    """The hop that ends a walk may be under half a pixel: outside `resting` the action's own move is sent."""
    page, connection = _page()
    page._approach((170.0, 120.0))
    page._approach((170.2, 120.0))
    assert len(connection.sent) == 2


def test_a_held_button_is_not_a_rest():
    page, _ = _page()
    page._mouse_event("mousedown", (5.0, 5.0), buttons=1, click_count=1)
    assert page.pointer_rest_ms() is None
    page._mouse_event("mouseup", (5.0, 5.0), buttons=0, click_count=1)
    assert page.pointer_rest_ms() is not None
