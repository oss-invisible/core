"""A click on a button the page draws again is one click, not an error and not two.

A page that rebuilds its button on a timer, or opens a menu over its trigger on `mousedown`, leaves the release on another
element: no click, or a click on the new node, and the driver that asks where each event landed said `ActionMissed` for a
click a person would have made. The engine now says, with each verdict, whether the element is still in its document
(`kept`), whether the page had a click since (`clicked`, `clickBase`) and whether the press had put something over the
element (`covered`); `Page.clickLandedOn` asks whether that click reached the element the selector names now.

The rules, each held here: a press that landed and took the element away, or covered it, did its job; a click that reached
the element the selector names now did it too; a click that reached anything else is a miss and is never repeated; with no
click at all and the element gone, the driver presses once more, as a person does.

The second press comes later than the double-click time of Windows. The engine counts the presses as Windows does
(dom/base/StealthClickCount.h), so within that time, on the same spot, the page would read a double click (detail 2 and
dblclick) that the client never asked for (F399).

No call here names a time limit: every case ends on an outcome, and the one that ends because no time is left runs on a
clock of its own.
"""
from __future__ import annotations

import dataclasses

import pytest

from invisible_core.juggler import actions as actions_module
from invisible_core.juggler import deadline as deadline_module
from invisible_core.juggler._behaviour import DOUBLE_CLICK_TIME_MS, PageActs, TypingPersona, plan_hesitation
from invisible_core.juggler.actions import ActionMissed, ElementNotActionable
from invisible_core.juggler.injected import ContextDestroyed

from _module_time import own_time
from test_a_click_is_delivered_once import _Connection, _Injected, _Page, _actions


def _down(landed=True, kept=True):
    return {"type": "mousedown", "landed": landed, "kept": kept, "seen": 1, "on": "" if landed else "body"}


def _up(landed=False, kept=True, clicked=False, covered=None):
    verdict = {"type": "mouseup", "landed": landed, "kept": kept, "seen": 1, "clickBase": 4, "clicked": clicked,
               "on": "" if landed else "div"}
    if covered is not None:
        verdict["covered"] = covered
    return verdict


#: A press and release that reach the element and make its click.
_A_CLICK = (_down(), _up(landed=True, clicked=True))


class _Engine(_Connection):
    """Answers each press with its scripted verdicts, the last pair for every press after it."""

    def __init__(self, presses, reached=False):
        super().__init__(None)
        self.presses_script = list(presses)
        self.reached = reached
        self.press_number = 0

    def send(self, method, params=None, session=None, timeout=None):
        answer = super().send(method, params, session=session, timeout=timeout)
        if method == "Page.clickLandedOn":
            if isinstance(self.reached, BaseException):
                raise self.reached
            return {"landed": self.reached}
        if method == "Page.dispatchMouseEvent" and "landsOn" in (params or {}):
            kind = params["type"]
            if kind == "mousedown":
                self.press_number += 1
            pair = self.presses_script[min(self.press_number, len(self.presses_script)) - 1]
            return {"landing": pair[0] if kind == "mousedown" else pair[1]}
        return answer

    def commands(self, name):
        return [p for m, p in self.sent if m == name]


class _Names(_Injected):
    """Names a new element on every resolution, as a page that drew its button again does, and remembers which were
    let go."""

    def __init__(self, page):
        super().__init__(page)
        self.named = 0
        self.disposed = []

    def query_selector(self, frame, selector, strict=False):
        self.named += 1
        return "element-%d" % self.named

    def dispose(self, frame, element):
        self.disposed.append(element)


def _driver(presses, reached=False):
    page = _Page()
    driver = _actions(page)
    driver.inj = _Names(page)
    driver.c = _Engine(presses, reached=reached)
    driver.typing_persona = None
    return driver


@pytest.mark.parametrize("verdicts", [
    (_down(kept=False), _up(kept=False)),
    (_down(), _up(covered=True)),
], ids=["the-press-took-the-element-away", "the-press-put-something-over-it"])
def test_a_press_that_had_its_effect_is_done_without_a_second_press(verdicts):
    driver = _driver([verdicts])
    driver.click("#b")
    assert driver.c.downs() == 1
    assert driver.c.commands("Page.clickLandedOn") == []


def test_something_over_the_element_says_nothing_of_a_press_that_did_not_land_on_it():
    driver = _driver([(_down(landed=False), _up(covered=True))])
    with pytest.raises(ActionMissed, match="mousedown landed on body"):
        driver.click("#b")
    assert driver.c.downs() == 1


def test_a_click_that_reached_the_element_the_selector_names_now_is_the_click():
    driver = _driver([(_down(), _up(kept=False, clicked=True))], reached=True)
    driver.click("#b")
    assert driver.c.downs() == 1
    (asked,) = driver.c.commands("Page.clickLandedOn")
    assert asked == {"frameId": "frame-main", "objectId": "element-2", "since": 4}
    assert "element-2" in driver.inj.disposed, "the element looked up again is let go"


@pytest.mark.parametrize("reached", [False, ContextDestroyed("gone")], ids=["another-element", "the-page-left"])
def test_a_page_that_had_a_click_elsewhere_is_not_clicked_again(reached):
    driver = _driver([(_down(), _up(kept=False, clicked=True)), _A_CLICK], reached=reached)
    with pytest.raises(ActionMissed, match="mouseup landed on div"):
        driver.click("#b")
    assert driver.c.downs() == 1


def test_an_element_taken_away_with_no_click_is_pressed_once_more():
    driver = _driver([(_down(), _up(kept=False)), _A_CLICK])
    driver.click("#b")
    assert driver.c.downs() == 2
    assert driver.inj.named == 2, "the second press is aimed at a fresh resolution"


def test_an_element_that_stays_and_gets_no_click_is_a_miss():
    driver = _driver([(_down(), _up(kept=True)), _A_CLICK])
    with pytest.raises(ActionMissed):
        driver.click("#b")
    assert driver.c.downs() == 1


def test_an_element_that_is_taken_away_every_time_times_out_saying_so(monkeypatch):
    # the clock moves when the driver sleeps, and a little each time it is read, so that a loop that never slept ends too
    now = [0.0]

    def read():
        now[0] += 0.001
        return now[0]

    def sleep(seconds):
        now[0] += seconds

    own_time(monkeypatch, actions_module, monotonic=read, sleep=sleep)
    own_time(monkeypatch, deadline_module, monotonic=read, sleep=sleep)
    driver = _driver([(_down(), _up(kept=False))])
    with pytest.raises(ElementNotActionable, match="no click was born"):
        driver.click("#b")
    assert driver.c.downs() > 1


@pytest.mark.parametrize("call, presses", [
    (lambda driver: driver.click("#b", once=True), 1),
    (lambda driver: driver.click("#b", element_id="held"), 1),
    (lambda driver: driver.dblclick("#b"), 2),
], ids=["one-attempt", "a-handle", "a-double-click"])
def test_what_cannot_be_started_over_is_a_miss(call, presses):
    # every press of the one round misses; a round started over would find a click and report success
    driver = _driver([(_down(), _up(kept=False))] * presses + [_A_CLICK])
    with pytest.raises(ActionMissed):
        call(driver)
    assert driver.c.downs() == presses
    assert driver.c.commands("Page.clickLandedOn") == []


def test_a_handle_is_not_looked_up_by_the_selector():
    driver = _driver([(_down(), _up(kept=False, clicked=True))], reached=True)
    with pytest.raises(ActionMissed):
        driver.click("#b", element_id="held")
    assert driver.c.commands("Page.clickLandedOn") == []


def test_a_verdict_without_what_the_element_did_stays_the_miss_it_was():
    old = ({"type": "mousedown", "landed": True, "seen": 1, "on": ""},
           {"type": "mouseup", "landed": False, "seen": 1, "on": "div"})
    driver = _driver([old, _A_CLICK])
    with pytest.raises(ActionMissed):
        driver.click("#b")
    assert driver.c.downs() == 1


def test_the_hand_stops_before_it_presses_again(monkeypatch):
    slept = []
    own_time(monkeypatch, actions_module, sleep=slept.append)
    driver = _driver([(_down(), _up(kept=False)), _A_CLICK])
    driver.typing_persona = TypingPersona.from_seed(7)
    driver.click("#b")
    hesitation = plan_hesitation(driver.typing_persona, "press-again", PageActs().next("press-again"))
    # one hesitation of the typist, on top of the double-click time and the 50 ms for the two events' latencies (written out:
    # the module under test on the commit before has no name for it, and this file must still load there)
    assert (DOUBLE_CLICK_TIME_MS + 50.0 + hesitation) / 1000.0 in slept


class _Clocked(_Engine):
    """Notes the time of every press, on the clock it is given."""

    def __init__(self, presses, read):
        super().__init__(presses)
        self.read = read
        self.pressed_at = []

    def send(self, method, params=None, session=None, timeout=None):
        if method == "Page.dispatchMouseEvent" and (params or {}).get("type") == "mousedown":
            self.pressed_at.append(self.read())
        return super().send(method, params, session=session, timeout=timeout)


def _clock(monkeypatch):
    """The driver's clock: it moves when the driver sleeps, and a little each time it is read."""
    now = [0.0]

    def read():
        now[0] += 0.001
        return now[0]

    def sleep(seconds):
        now[0] += seconds

    own_time(monkeypatch, actions_module, monotonic=read, sleep=sleep)
    own_time(monkeypatch, deadline_module, monotonic=read, sleep=sleep)
    return read


#: A typist whose hesitations are well under the double-click time.
_QUICK = dataclasses.replace(TypingPersona.from_seed(7), hesitation_median_ms=60.0, hesitation_sigma=0.1)


@pytest.mark.parametrize("persona", [None, _QUICK], ids=["no-persona", "a-quick-hand"])
def test_the_second_press_is_later_than_the_double_click_time(monkeypatch, persona):
    read = _clock(monkeypatch)
    driver = _driver([(_down(), _up(kept=False)), _A_CLICK])
    driver.c = _Clocked(driver.c.presses_script, read)
    driver.typing_persona = persona
    driver.click("#b")
    first, second = driver.c.pressed_at
    assert second - first > DOUBLE_CLICK_TIME_MS / 1000.0


def test_an_action_with_no_time_for_that_wait_does_not_press_again(monkeypatch):
    _clock(monkeypatch)
    driver = _driver([(_down(), _up(kept=False)), _A_CLICK])
    with pytest.raises(ElementNotActionable, match="no click was born"):
        driver.click("#b", timeout=DOUBLE_CLICK_TIME_MS / 1000.0)
    assert driver.c.downs() == 1


#: What the engine says of an event the element's document did not hear.
def _elsewhere(kind):
    return {"type": kind, "landed": False, "on": "the event reached another document"}


class _Reloaded(_Engine):
    """The document of the element resolved before the press is gone, so a question about it fails; one about an element
    resolved after the press is answered."""

    def send(self, method, params=None, session=None, timeout=None):
        answer = super().send(method, params, session=session, timeout=timeout)
        if method == "Page.clickLandedOn" and params["objectId"] == "element-1":
            raise ContextDestroyed("gone")
        return answer


def _after_a_reload(engine, reached):
    driver = _driver([(_elsewhere("mousedown"), _elsewhere("mouseup")), _A_CLICK], reached=reached)
    driver.c = engine(driver.c.presses_script, reached=reached)
    return driver


def test_a_click_the_next_document_gave_the_element_is_the_click():
    driver = _after_a_reload(_Reloaded, reached=True)
    driver.click("#b")
    assert driver.c.downs() == 1
    assert [(p["objectId"], p["since"]) for p in driver.c.commands("Page.clickLandedOn")] == [
        ("element-1", 0), ("element-2", 0)]


def test_a_click_the_next_document_gave_another_element_is_a_miss():
    driver = _after_a_reload(_Reloaded, reached=False)
    with pytest.raises(ActionMissed, match="another document"):
        driver.click("#b")
    assert driver.c.downs() == 1


def test_while_the_element_s_document_is_there_what_took_the_press_is_something_else():
    # the click the document may have had is an earlier one: nothing of this press
    driver = _after_a_reload(_Engine, reached=True)
    with pytest.raises(ActionMissed, match="another document"):
        driver.click("#b")
    assert driver.c.downs() == 1
    assert [p["objectId"] for p in driver.c.commands("Page.clickLandedOn")] == ["element-1"]


def test_a_handle_names_nothing_in_the_next_document():
    driver = _after_a_reload(_Reloaded, reached=True)
    with pytest.raises(ActionMissed, match="another document"):
        driver.click("#b", element_id="held")
    assert driver.c.commands("Page.clickLandedOn") == []


def _elsewhere(kind):
    """What the engine says of an event another document took: no `kept`, the element's own heard nothing of it."""
    return {"type": kind, "landed": False, "on": "the event reached another document"}


def test_the_second_press_of_a_double_click_in_the_next_document_takes_nothing_back():
    """A double click on a link: the first click leaves the document, the second press is the next one's."""
    driver = _driver([_A_CLICK, (_elsewhere("mousedown"), _elsewhere("mouseup"))])
    driver.dblclick("#b")
    assert driver.c.downs() == 2


def test_a_double_click_whose_first_press_missed_is_still_a_miss():
    driver = _driver([(_down(landed=False), _up()), (_elsewhere("mousedown"), _elsewhere("mouseup"))])
    with pytest.raises(ActionMissed, match="mousedown landed on body"):
        driver.dblclick("#b")
