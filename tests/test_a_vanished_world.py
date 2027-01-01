"""A command aimed at an execution context that no longer exists.

⛔ THE KNOWN-BAD INPUT, measured on firefox-41 on 2026-10-12
(`C:/tmp/b230/reattach_events.py`): `goto(..., "domcontentloaded")` on a page
that replaces itself, then `locator("body").count()` at once. 5 in 5 when the
page calls `location.replace` from its `<head>`, 5 in 5 at 0 ms after `load`,
with the engine's raw text reaching the caller:

    Runtime.callFunction: ... Failed to find execution context with id = id-35

The id was read, the frame navigated, and the engine refused the command
(`Runtime.js`, `findExecutionContext`). Nothing recognised that answer. Now it
is `ContextDestroyed`; one of this package's reads (values only) is made again
in the frame's current world, within the caller's time; one carrying an element
is not, because the element went with its world; and the action loop starts
over on it only while it has not acted.

⛔ AND THE CALLER'S CODE IS NEVER MADE AGAIN ([B285]). The same refusal is the
answer to a call that RAN and was waiting on a promise when its page navigated
(Juggler sends the waiting message again to the new document), and the engine's
other answer, `Execution context was destroyed!`, says so outright. Sending
`page.evaluate` again made a script with an effect run twice.
"""
from __future__ import annotations

import threading

import pytest
from _module_time import own_time

from invisible_core.juggler import PageActs, deadline
from invisible_core.juggler.actions import Actions, ElementNotActionable
from invisible_core.juggler.connection import EventListeners, ProtocolError
from invisible_core.juggler.injected import (
    CALLER_WORLD, UTILITY_WORLD, ContextDestroyed, EvaluationError, InjectedScript)

pytestmark = pytest.mark.unit

S = "S1"
F = "frame-1"


class _Engine(EventListeners):
    """Runtime commands answered per context. A context in `dead` is refused
    with Juggler's own text; `on_refusal` runs once, on the first refusal (the
    navigation's new world being born)."""

    def __init__(self):
        super().__init__()
        self.dead = set()
        #: Contexts destroyed under a call that was waiting on a promise: the
        #: engine rejects it with its other text.
        self.interrupted = set()
        self.on_refusal = None
        self.sent = []
        self.asked = []

    def world(self, context, name=UTILITY_WORLD):
        self.dispatch_event("Runtime.executionContextCreated",
                            {"executionContextId": context,
                             "auxData": {"frameId": F, "name": name}}, S)

    def post(self, method, params=None, session=None, on_done=None):
        self.asked.append((method, params))        # a world asked for: the test makes it with `world`

    def send(self, method, params=None, session=None, timeout=None):
        params = params or {}
        context = params.get("executionContextId")
        self.sent.append((method, context))
        if method == "Page.setInitScripts":
            return {}
        if context in self.interrupted:
            raise ProtocolError(
                '%s: error in channel "content::1/2/3": exception while running '
                'method "%s" in namespace "page": Execution context was '
                'destroyed!' % (method, method.split(".")[1]))
        if context in self.dead:
            if self.on_refusal is not None:
                hook, self.on_refusal = self.on_refusal, None
                hook()
            raise ProtocolError(
                '%s: error in channel "content::1/2/3": exception while running '
                'method "%s" in namespace "page": Failed to find execution '
                'context with id = %s' % (method, method.split(".")[1], context))
        if method == "Runtime.evaluate" and not params.get("returnByValue"):
            return {"result": {"objectId": "script@" + context}}
        return {"result": {"value": "ran in " + context}}


def _injected():
    engine = _Engine()
    inj = InjectedScript(engine, S)
    engine.world("c1")
    return engine, inj


def test_a_call_of_values_is_made_in_the_frames_new_world():
    engine, inj = _injected()
    assert inj.call(F, "(i, s) => 1", "body") == "ran in c1"
    engine.dead.add("c1")
    engine.on_refusal = lambda: engine.world("c2")
    assert inj.call(F, "(i, s) => 1", "body") == "ran in c2"
    assert ("Runtime.callFunction", "c1") in engine.sent


def test_the_dead_world_is_forgotten_before_its_destruction_is_announced():
    """The refusal can arrive before `executionContextDestroyed`: the new
    world is born a moment later, and until then the call waits for it rather
    than being sent to the dead id again."""
    engine, inj = _injected()
    inj.call(F, "(i) => 1")
    engine.dead.add("c1")
    engine.on_refusal = lambda: threading.Timer(0.3, engine.world, ("c2",)).start()
    engine.sent.clear()
    assert inj.evaluate(F, "1") == "ran in c2"
    assert engine.sent.count(("Runtime.evaluate", "c1")) == 1


def test_a_call_carrying_an_element_is_not_made_again():
    engine, inj = _injected()
    inj.call(F, "(i) => 1")
    engine.dead.add("c1")
    engine.on_refusal = lambda: engine.world("c2")
    with pytest.raises(ContextDestroyed, match="Execution context was destroyed"):
        inj.call(F, "(i, el) => el.textContent", {"objectId": "element@c1"})
    assert not any(c == "c2" for m, c in engine.sent if m == "Runtime.callFunction")


def test_an_explicit_context_that_is_gone_is_typed():
    engine, inj = _injected()
    engine.dead.add("c1")
    with pytest.raises(ContextDestroyed):
        inj.call_raw("c1", "() => 1", [])


def test_a_world_that_never_comes_back_ends_at_the_callers_time():
    engine, inj = _injected()
    engine.dead.add("c1")
    with pytest.raises(TimeoutError):
        inj.evaluate(F, "1", timeout=0.5)


class _Resolver:
    """The injected half of an action: `element_states` refuses once, as a
    navigation under the resolution would."""

    def __init__(self, refuse_states=0):
        self.refuse_states = refuse_states

    def context_id(self, frame, timeout=None):
        return "context"

    def query_selector(self, frame, selector, strict=False):
        return "element"

    def element_states(self, frame, element, states, unless_hidden=False):
        if self.refuse_states:
            self.refuse_states -= 1
            raise ContextDestroyed("Execution context was destroyed")
        return {"ok": True}

    def dispose(self, frame, element):
        pass


class _Lifecycle:
    main_frame = F


def _actions(resolver):
    return Actions(object(), S, _Lifecycle(), resolver, acts=PageActs(1))


def test_the_action_loop_starts_over_when_the_world_goes_during_resolution():
    acted = []
    actions = _actions(_Resolver(refuse_states=1))
    actions._retry("#b", lambda f, el, p: acted.append(el) or "done",
                   states=["visible"], needs_point=False, timeout=5)
    assert acted == ["element"]


@pytest.mark.parametrize("gone", [ContextDestroyed("Execution context was destroyed"),
                                  ProtocolError("Runtime.callFunction: Cannot find object with id = 7")])
def test_a_check_does_not_click_twice_when_its_click_takes_the_world_away(monkeypatch, gone):
    """`check` reads the box after its click; a click that submits a form
    destroys that world. Starting over there would click on the next page.
    Playwright says the element is not attached (`_setChecked`, `isChecked`)."""
    clicked = []
    actions = _actions(_Resolver())

    def element_state(frame, element, state):
        if clicked:
            raise gone
        return False

    actions.inj.element_state = element_state
    monkeypatch.setattr(actions, "_act_on_target", lambda *a, **kw: clicked.append("click"))
    retry = actions._retry
    monkeypatch.setattr(actions, "_retry", lambda selector, run, **how: retry(selector, run, needs_point=False, states=["visible"],
                                                                              timeout=how["timeout"]))
    with pytest.raises(EvaluationError, match="not attached"):
        actions.check("#b", timeout=5)
    assert clicked == ["click"]


def test_what_was_done_to_an_element_of_a_document_that_left_is_done_again_in_the_next():
    """A `fill` that the page reloads under: the field it wrote in is gone, and Playwright fills the one of the next document
    (`evaluateInUtility` answers `error:notconnected`, and the selector starts over). A handle names the one that is gone."""
    acted = []

    def run(f, element, point):
        acted.append(element)
        if len(acted) == 1:
            raise ContextDestroyed("Execution context was destroyed")
        return "done"

    actions = _actions(_Resolver())
    assert actions._retry("#b", run, states=["visible"], needs_point=False, timeout=5) == "done"
    assert len(acted) == 2
    del acted[:]
    with pytest.raises(ContextDestroyed):
        actions._retry("<element>", run, states=["visible"], needs_point=False, timeout=5, element_id="E")
    assert acted == ["E"]


class _Box:
    """The connection of an action that reads the quad of its element. `at` gives the left edge of each reading, in order; the last one
    stays. More than `limit` readings are a loop that nothing ends."""

    def __init__(self, at=(10.0,), limit=2000):
        self.at, self.limit, self.reads = list(at), limit, 0

    def send(self, method, params=None, session=None, timeout=None):
        assert method == "Page.getContentQuads"
        self.reads += 1
        assert self.reads <= self.limit, "the loop reads the box again and again and never looks at its time"
        x = self.at.pop(0) if len(self.at) > 1 else self.at[0]
        return {"quads": [{"p1": {"x": x, "y": 0.0}, "p2": {"x": x + 20, "y": 0.0},
                           "p3": {"x": x + 20, "y": 10.0}, "p4": {"x": x, "y": 10.0}}]}


class _Moving(_Box):
    """An element that is somewhere else at every reading."""

    def send(self, method, params=None, session=None, timeout=None):
        self.at = [float(self.reads)]
        return super().send(method, params, session, timeout)


class _Scroller(_Resolver):
    """The injected half whose scroll is refused with each of `refusals`, one a time, and then answered."""

    def __init__(self, *refusals):
        super().__init__()
        self.refusals = list(refusals)

    def scroll_into_view(self, frame, element, rect=None):
        if self.refusals:
            raise ProtocolError(
                'Page.scrollIntoViewIfNeeded: error in channel "content::1/2/3": exception while running method '
                '"scrollIntoViewIfNeeded" in namespace "page": ' + self.refusals.pop(0))


def _pointed(box, resolver):
    return Actions(box, S, _Lifecycle(), resolver, acts=PageActs(1))


GONE = ("Node is detached from document", "Node does not have a layout object")


@pytest.mark.parametrize("sentence", GONE, ids=("detached", "no-box"))
def test_the_action_loop_starts_over_when_the_page_takes_the_node_away_before_the_scroll(sentence):
    """A page that draws its list again puts a new node in the place of the one whose box was just read. The scroll is asked of the engine
    on every turn, so the refusal can come to any click."""
    acted = []
    actions = _pointed(_Box(), _Scroller(sentence, sentence))
    actions._retry("#b", lambda f, el, p: acted.append(p) or "done")
    assert acted == [(20.0, 5.0)]


@pytest.mark.parametrize("sentence", GONE, ids=("detached", "no-box"))
def test_a_client_that_tries_once_gets_the_engines_sentence_for_a_node_that_is_gone(sentence):
    """Selenium turns that sentence into its stale element."""
    actions = _pointed(_Box(), _Scroller(sentence))
    with pytest.raises(ProtocolError, match=sentence):
        actions._retry("#b", lambda f, el, p: "done", once=True)


def test_another_refusal_of_the_scroll_is_the_callers():
    actions = _pointed(_Box(), _Scroller("Failed to find frame with id = frame-1"))
    with pytest.raises(ProtocolError, match="Failed to find frame"):
        actions._retry("#b", lambda f, el, p: "done")


def test_an_action_that_does_not_wait_for_a_still_element_acts_on_one_that_never_stops():
    """`select_text` asks for a visible element and nothing else."""
    acted = []
    actions = _pointed(_Moving(), _Scroller())
    actions._retry("#b", lambda f, el, p: acted.append(p) or "done", states=["visible"])
    assert len(acted) == 1


def test_a_turn_that_starts_over_from_its_middle_still_ends_in_time(monkeypatch):
    """The clock of the deadline goes on by one at every reading of the box: no time of the machine is in the outcome."""
    box = _Moving()
    own_time(monkeypatch, deadline, monotonic=lambda: float(box.reads))
    with pytest.raises(ElementNotActionable, match="scrolled it in and starting over"):
        _pointed(box, _Scroller())._retry("#b", lambda f, el, p: "done")


def test_a_call_interrupted_while_it_waited_is_typed_and_its_world_forgotten():
    """The engine's other answer for a context that went away under a call."""
    engine, inj = _injected()
    engine.interrupted.add("c1")
    with pytest.raises(ContextDestroyed, match="Execution context was destroyed"):
        inj.call_raw("c1", "() => new Promise(() => {})", [])
    assert (F, UTILITY_WORLD) not in inj.contexts


def test_the_callers_code_in_its_world_is_sent_once():
    """`evaluate_in_caller` runs `page.evaluate`: refused, it is not made again
    in the new world, which would run a script that may have run already."""
    engine, inj = _injected()
    engine.world("m1", name=CALLER_WORLD)
    engine.dead.add("m1")
    engine.on_refusal = lambda: engine.world("m2", name=CALLER_WORLD)
    with pytest.raises(ContextDestroyed):
        inj.evaluate_in_caller(F, "localStorage.runs = 1", timeout=5)
    assert [c for m, c in engine.sent if m == "Runtime.evaluate"] == ["m1"]


def test_a_read_in_the_callers_world_declared_repeatable_is_made_in_the_new_world():
    """The MCP's snapshot is a fixed read without effects, run in the caller's
    world; its caller declares it, and the page moving on under it is answered
    by the new document."""
    engine, inj = _injected()
    engine.world("m1", name=CALLER_WORLD)
    engine.dead.add("m1")
    engine.on_refusal = lambda: engine.world("m2", name=CALLER_WORLD)
    assert inj.evaluate_in_caller(F, "document.title", repeatable=True,
                                  timeout=5) == "ran in m2"
    assert [c for m, c in engine.sent if m == "Runtime.evaluate"] == ["m1", "m2"]


def test_a_declaration_carrying_the_callers_code_is_sent_once():
    engine, inj = _injected()
    inj.call(F, "(i) => 1")
    engine.dead.add("c1")
    engine.on_refusal = lambda: engine.world("c2")
    engine.sent.clear()
    with pytest.raises(ContextDestroyed):
        inj.call(F, "(i, s) => { window.runs++ }", "body", repeatable=False)
    assert not any(c == "c2" for m, c in engine.sent if m == "Runtime.callFunction")


def test_a_read_of_every_match_is_made_in_the_frames_new_world():
    """`all_inner_texts` is this package's read, not the caller's code: the
    page moving on under it is answered by the new document, as `read_match`
    is ([B282]), while the caller's `$$eval` is sent once ([B285])."""
    engine, inj = _injected()
    inj.call(F, "(i) => 1")
    engine.dead.add("c1")
    engine.on_refusal = lambda: engine.world("c2")
    engine.sent.clear()
    assert inj.read_all(F, "p", "innerText") == "ran in c2"
    assert [c for m, c in engine.sent if m == "Runtime.callFunction"] == ["c1", "c2"]
