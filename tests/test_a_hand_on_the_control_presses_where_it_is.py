"""A user who presses a control again does not move the mouse: the pointer is on it and the pause was short (F340)."""
import pytest

from _press_check import PressCheck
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


class _Stands:
    """A client's cursor that stays where it presses: it chooses no other point and walks nowhere."""

    def walk(self, point):
        return None


def _page():
    connection = _Connection()
    return Actions(connection, "S", None, None, acts=juggler.PageActs(1), session_seed=4242), connection


def test_the_second_press_on_the_same_point_sends_no_move():
    page, connection = _page()
    assert page.pointer_rest_ms() is None
    page._approach((170.0, 120.0))
    with page.walking(_Stands()):
        page._approach((170.0, 120.0))
    assert connection.sent == [("mousemove", 170.0, 120.0)]
    assert page.pointer_rest_ms() is not None


def test_only_a_resting_hand_skips_the_move():
    """The hop that ends a walk may be under half a pixel: with no hand that stands, the action's own move is sent."""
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


class _Scale(PressCheck):
    def __init__(self, ratio):
        self.ratio = ratio

    def evaluate(self, frame, expression):
        assert (frame, expression) == ("main", "window.devicePixelRatio")
        return self.ratio


def _hovering(monkeypatch, ratio):
    """A page whose `hover` runs its own action on the point handed as `position`, on an element every point of which answers."""
    page, connection = _page()
    page.lifecycle = type("Lifecycle", (), {"main_frame": "main"})()
    page.inj = _Scale(ratio)
    monkeypatch.setattr(page, "hit_target", lambda f, element, point: "done")
    monkeypatch.setattr(page, "_retry", lambda selector, run, **how: run("main", "E", how["position"]))
    return page, connection


@pytest.mark.parametrize("ratio, again", [(1.0, (170.0, 120.0)), (1.25, (170.0, 120.0)), (1.25, (170.6, 120.0))])
def test_a_hover_on_the_pixel_the_pointer_is_on_moves_beside_it_first(monkeypatch, ratio, again):
    page, connection = _hovering(monkeypatch, ratio)
    page.hover("#x", position=(170.0, 120.0))
    del connection.sent[:]
    with page.walking(_Stands()):
        page.hover("#x", position=again)
    assert [kind for kind, _, _ in connection.sent] == ["mousemove", "mousemove"]
    beside, onto = connection.sent
    assert onto == ("mousemove",) + again
    for other in (again, (170.0, 120.0)):
        assert abs(beside[1] - other[0]) * ratio >= 1 or abs(beside[2] - other[1]) * ratio >= 1


@pytest.mark.parametrize("ratio, there", [(1.0, (171.0, 120.0)), (1.25, (170.8, 120.0)), (1.0, (170.0, 160.0))])
def test_a_hover_on_another_pixel_sends_one_move(monkeypatch, ratio, there):
    page, connection = _hovering(monkeypatch, ratio)
    page.hover("#x", position=(170.0, 120.0))
    del connection.sent[:]
    page.hover("#x", position=there)
    assert connection.sent == [("mousemove",) + there]


@pytest.mark.parametrize("point, beside", [((170.0, 120.0), (172.0, 120.0)), ((799.0, 120.0), (797.0, 120.0))])
def test_with_no_point_of_the_element_beside_it_the_hand_comes_from_outside(monkeypatch, point, beside):
    page, connection = _hovering(monkeypatch, 1.0)
    monkeypatch.setattr(page, "_viewport", lambda: (800, 600))
    page.hover("#x", position=point)
    del connection.sent[:]
    monkeypatch.setattr(page, "hit_target", lambda f, element, at: "done" if at == point else "<html> intercepts")
    page.hover("#x", position=point)
    assert connection.sent == [("mousemove",) + beside, ("mousemove",) + point]
