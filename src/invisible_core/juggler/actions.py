"""The retry loop, and the actions that run inside it.

⛔ THIS IS THE PIECE THAT FAILS SILENTLY, and the reason is the shape of the
loop: if a condition is checked ONCE and then acted on, the page can change
between the check and the action. It doesn't break: it breaks ONE TIME IN
TWENTY, when loading is slower than usual.

THE RIGHT SHAPE, and every line of this file exists to keep it:

    until it expires:
        RESOLVE THE SELECTOR FROM SCRATCH   <- don't reuse the old handle
        ask whether it is actionable
        get the point
        act
        if something says "it's not there anymore": START OVER

⛔ **The selector is resolved on EVERY turn.** Reusing the previous turn's
handle is the mistake that makes the loop pointless: if the DOM has changed,
that handle points to a detached node, and the action goes nowhere without
saying anything.

⛔ **And a timeout must say WHY.** A bare `TimeoutError` on a retry loop is
the least useful thing you can print: the reason for the last turn - "missing
visible", "the selector finds nothing", "no quad" - is the only information
that tells you what to look at.
"""
from __future__ import annotations

import time
from contextlib import nullcontext, suppress
from functools import wraps
from inspect import signature
from typing import Optional, Sequence

from .. import _floats
from . import _pacing, _reach_by_wheel, waiting
from .connection import ProtocolError, ReplyTimeout
from .deadline import Deadline, command, running
from .injected import (CHECK_BOX_JS, CHECK_HIT_TARGET_JS, NODE_DETACHED, NODE_UNKNOWN, NOT_ATTACHED, ContextDestroyed, EvaluationError,
                       WorldNotBorn)
from ._motion import REPORT_PERIOD_MS
from ._stroke import Stroke
from .keyboard import BUTTON_MASK, CAME, Hand, Keyboard

#: The states a pointer action requires, in the order Playwright asks for
#: them. `stable` is the most expensive (waits two frames) and comes first
#: because it is also the one that most often isn't true yet.
ACTION_STATES = ["visible", "stable", "enabled"]
_NO_QUAD = "the element has no quad (it isn't visible)"
#: What the engine says of a node the page has taken away, alone or with its document, and the reason the loop gives for it.
_NODE_GONE = ((NODE_DETACHED, "the node detached while I was using it"),
              (NODE_UNKNOWN, "the document of the node has left"),
              ("Node does not have a layout object", _NO_QUAD))
#: How long before the end of a path the hand looks at its target once more, in ms: a page busy for less answers before the press.
_LOOK_MS = 200.0


class ElementNotActionable(TimeoutError):
    """The loop timed out. The message carries the reason for the LAST turn."""


class ActionMissed(RuntimeError):
    """The event went out and landed on something other than the element.

    ⛔ NOT RETRYABLE, AND THAT IS THE WHOLE DIFFERENCE FROM `WrongHitTarget`.
    That one is raised BEFORE anything happened, so starting over is free.
    This one is raised after: a press has been delivered to whatever was under
    the pointer, and a loop that repeated the action would be pressing twice.

    It exists because the alternative was silence. Measured 2026-09-19 with
    a target that moves (`tests/gates/hover_non_mente.py` in the workbench):
    `hover()` returned normally 2 times out of 8 with the page having seen
    no event at all, and `click()` 8 times out of 8 - the hit-target check
    before the press passed, then the element left between `mousedown` and
    `mouseup`, the two landed on different nodes and no `click` was ever
    born. Nothing after the commit looked, for a reason that is right (see
    `_act_on_target`), so the caller was told "done". [B217]

    A miss the loop may start over from is its own class, `_PressAgain`.
    """


class _PressAgain(ActionMissed):
    """A press gave no click because the page took the element away while the button was down: nothing was clicked, and the
    loop may start over (`_after_a_press_without_a_click`). Raised only for a click whose caller can start over, so a
    caller never sees it; where one did, it would be the miss it is."""


#: How the element is scrolled when an attempt ended with the point on something else, in the order Playwright's server takes them
#: (`_retryPointerAction`): None is the engine's "only if needed" scroll of the point, then the element scrolled to the end, the centre
#: and the start of its boxes, and over again. The engine moves only the axis that is out of view, so a point that is in view but under
#: an overlay scrollbar, or a sticky header, stays where it is however many times it is asked.
#: The element's scroll is `scrollIntoView`, so the page gets no wheel events from it, as from the engine's scroll of the point. A
#: change that makes scrolling go through the wheel has to take this path through the wheel too.
_RETRY_ALIGNMENTS = (None, "end", "center", "start")


def _verdict(answer: dict) -> Optional[dict]:
    """What the engine said of where an event landed. None when a dialog the event opened ended its wait."""
    if answer.get("refused"):
        return {"refused": True, "landed": False, "on": "a document that takes no input of a user yet"}
    return answer.get("landing")


class WrongHitTarget(RuntimeError):
    """The event would have landed on ANOTHER element. RETRYABLE condition.

    ⛔ It's the window that the rest of the loop doesn't close, and it was
    MEASURED, not feared. Between the actionability check and the event a
    couple of commands go by; if the layout moves in that gap - a banner
    appearing, a font finishing loading, a `setTimeout` shifting the page -
    the point calculated earlier no longer belongs to the intended element.

    The case from 2026-08-27: a page that at 1200 ms reveals a block higher
    up. `dblclick` succeeded, the page saw NO `dblclick` event at all, and
    on the same page without that timer the same code worked. No error
    anywhere: the click had landed nineteen pixels higher.
    """


def _normalize_options(options) -> list:
    """A string becomes `{"valueOrLabel": ...}`, and that's NOT a detail.

    ⛔ THE INJECTED SCRIPT'S FILTER STARTS FROM `matches = true` AND NARROWS
    it down ONLY if the criterion carries one of `valueOrLabel`, `value`,
    `label` or `index`. A bare string has none of those, so every option
    matches and **the first one** gets picked.

    Measured on 2026-08-27 on a `<select>` with A/a and B/b: `["b"]`
    answered `['a']`, leaving the value at `a`. No error, no exception, the
    operation succeeded and the option was wrong - which is worse than a
    refusal, because the failure surfaces on the page later. With
    `[{"value": "b"}]` the same call answers `['b']`.
    """
    out = []
    for o in options:
        out.append({"valueOrLabel": o} if isinstance(o, str) else dict(o))
    return out


#: What a notch is worth where the page did not say (a page of the browser's own has no content process to answer):
#: 3 lines of 17 CSS px at the system's scroll speed, the `deltaY` of a retail page.
NOTCH_PX = 102


def _notches(distance: float, worth: int) -> int:
    """How many notches of `worth` CSS px cover `distance`: at least one."""
    return max(1, int(abs(distance) / (worth or NOTCH_PX) + 0.5))


def _as_one_gesture(method):
    """`method` is one gesture of the client (`Connection.gesture`): a dialog that opens anywhere in it ends its waits. And one command,
    whose `timeout=` is the limit of all it does (`deadline.command`). A client that tries `once` has an original with no such limit on a
    reply: there the time bounds only what this side adds."""
    limit = signature(method).parameters.get("timeout")

    @wraps(method)
    def run(self, *args, **kwargs):
        gesture = getattr(getattr(self, "c", None), "gesture", None)
        with (command(kwargs.get("timeout", limit and limit.default), cuts=not kwargs.get("once")), self.hand.kept(),
              nullcontext() if gesture is None else gesture(self.session)):     # None: a bench's stand-in
            return method(self, *args, **kwargs)
    return run


def _heard(what: str, answer):
    """What a call on the element answered, given back. The injected script's `error:` answers are raised, so nothing goes out
    after them: `error:notconnected` starts a selector's loop over and ends a handle's (`Actions._retry`)."""
    if isinstance(answer, str) and answer.startswith("error:"):
        raise EvaluationError("%s: %s" % (what, answer))
    return answer


class Actions:
    #: The session's typing hand, or None when humanising is off. A class
    #: default so that a bench which builds this object without `__init__`
    #: gets "no rhythm", which is what None means.
    typing_persona = None
    #: The hand on the mouse, None for the same reason.
    pointer_persona = None
    #: The session's input latency ([B299]), or None when humanising is off;
    #: a class default for the same benches: None is "born at the dispatch".
    input_latency = None
    #: The page's counter of draws, which `born` reads only with a latency;
    #: None for the same benches.
    acts = None
    #: No generator means every approach is one event, and no budget: class
    #: defaults for a bench that builds this object without `__init__`.
    motion = None
    motion_budget_s = None
    #: Who draws the pointer's approach to a target. False: the CLIENT does
    #: (`cursor`), and with no cursor the approach is one event. True: the
    #: engine side draws it, for a client with no cursor of its own (Selenium,
    #: Puppeteer).
    engine_approach = False
    #: ⛔ THE CLIENT'S OWN CURSOR, given once for the page (the Playwright wrapper's `Pointer`), None without one. The ACTION moves it,
    #: after its checks: a path walked before them was followed by each of their questions, and a busy page read them as a pause
    #: between the pointer that arrives and the button that goes down (F602).
    #: `choose(frame_id, element, position, force)`, once the element passed the checks: the offset to press, as `position` is written,
    #: or None for the action's own point; `WrongHitTarget` when that is not the element's. Whatever it needs of the page is asked here.
    #: `walk(point)`, where the action moves the pointer: the path, without the arrival, and how many events it had; it asks nothing.
    #: `wheel_hand()`: the `_reach_by_wheel.Hand` that brings into view what is out of it.
    cursor = None

    #: While an action commits on an element, that element as (frame id,
    #: object id): every mouse event the commit sends asks the engine where it
    #: LANDED, and the answers are kept in `_landings` by event type. None
    #: outside a commit. See `_act_on_target`.
    _landing_target = None
    #: The looks of the hand at its target while it goes there and before it presses (`_looks_at`), None outside an action that presses.
    _look = None

    #: ⛔ THE STROKE THE POINTER'S EVENTS GO OUT IN (`_stroke.Stroke`), None outside one: a path, a click, a wheel notch. Each event
    #: is written at once, or at most `_stroke.EARLY_MS` before its planned instant, carrying that instant (`at`): the engine holds it
    #: until then, so the client does not sleep before it. Its reply is collected when the stroke ends, so what the engine
    #: answers late never moves the next event. A mouse event sent outside a stroke (`mouse.down()`, one `mouse.move()`) waits for
    #: its own reply, as it always did.
    _stroke = None

    #: ⛔ THE BUTTONS THE MOUSE HOLDS DOWN, as the `buttons` bitmask (left 1,
    #: right 2, middle 4). It is the state of the mouse, so it lives here: set
    #: by `mouse_down`, cleared by `mouse_up`, and carried by every move that
    #: does not name its own. Without it a drag (down, move, up) reached the
    #: page as moves with `event.buttons === 0` - sliders and canvases never
    #: followed, and no real device or stock Playwright says that. A class
    #: default for a bench that builds this object without `__init__`.
    _pressed = 0
    #: When the last pointer event is at the page (`time.monotonic`), None before the first one; and the buttons it carried.
    _pointer_at: Optional[float] = None
    _pointer_buttons = 0

    def __init__(self, connection, session: str, lifecycle, injected, *,
                 acts, session_seed=None, motion_budget_s=None,
                 engine_approach: bool = False, layout: str = "us", hand: Optional[Hand] = None):
        self.c = connection
        self.engine_approach = engine_approach
        self.session = session
        self.lifecycle = lifecycle
        self.inj = injected
        #: ⛔ THE SEED ARRIVES AND THE PERSONAE ARE BUILT HERE, rather than one
        #: ready-made object arriving per rhythm. Two of them already want the
        #: same seed - the keyboard and the pointer - and a transport carrying
        #: built objects would grow a field per rhythm while the thing that is
        #: actually session-scoped stayed the same one number.
        #:
        #: `None` throughout means humanising is off, which has to keep meaning
        #: what it meant: no rhythm, not a default one.
        self.session_seed = session_seed
        self.pointer_persona = None
        self.typing_persona = None
        #: How long after its birth each input event reaches the page
        #: (`InputLatency`, [B299]); None, as the two hands, when humanising
        #: is off.
        self.input_latency = None
        #: ⛔ THE ONE POINTER PATH THE CLIENT CANNOT DRAW. The client's cursor
        #: wrapper does "approach THEN act", which is every action except the
        #: drag: there the movement IS the action, it happens with the button
        #: already down, and the far end is only resolved after the press. So
        #: this side needs a generator of its own - the same generator, on its
        #: own stream, because two streams that produced the same path would be
        #: a repetition a page can read.
        self.motion = None
        self.motion_budget_s = motion_budget_s
        if session_seed is not None:
            from ._behaviour import InputLatency, TypingPersona, session_hand
            self.pointer_persona, motion = session_hand(session_seed)
            self.typing_persona = TypingPersona.from_seed(session_seed)
            self.input_latency = InputLatency.from_seed(session_seed)
            self.motion = motion
        #: ⛔ THE NONCE OF EVERY ACT OF THIS PAGE, and it is REQUIRED, not
        #: defaulted. It carries the page's number in the session
        #: (`PageDispatcher.number`), so two clicks, two fields or two
        #: typed strings never draw the same durations, not even the first act
        #: of two different tabs. Bare counters here restarted at 1 on every
        #: page, and a default would bring that back for whoever forgot to
        #: pass one. The keyboard and the drag draw from this same object.
        self.acts = acts
        #: ⛔ A SINGLE keyboard per page, and that's the point: it holds
        #: the state of the modifiers. Building one per action would lose
        #: "Shift is down" between a `down` and the next key, and
        #: `Shift+a` would type `a`.
        #: The keyboard this persona types on (`keyboard.layout_for`, from the
        #: session's language): which key a character is, with which modifiers.
        #: The hand is the context's (`keyboard.Hand`); without one this page has nobody beside it. A page may be born behind, or be
        #: adopted: at its birth the hand does not know which page is in front, and the next command brings its own.
        self.hand = hand or Hand()
        self.hand.front = "born:" + session
        self.hand.down[session] = lambda: self._pointer_buttons or self.keyboard.modifiers
        self.keyboard = Keyboard(connection, session, self.typing_persona,
                                 acts=acts, latency=self.input_latency,
                                 layout=layout, hand=self.hand)
        #: The last pointer position. Used by the wheel and by drag and
        #: drop, which start from where the mouse IS - not from 0,0.
        self.position = (0.0, 0.0)

    # ── geometry ────────────────────────────────────────────────────────────
    def _viewport(self):
        """The main frame's viewport, or ``(None, None)`` when it cannot be read.

        ⛔ Asked of the PAGE, not of a stored viewport size. The window can be
        resized, and a value cached at launch is a second source for a fact the
        page already knows.

        ⛔ And ONE reader for two callers, since 2026-09-16. `_in_viewport`
        asked this question already; the drag's path needs the same answer to
        keep its waypoints somewhere an event can land. Asking twice in two
        shapes is how the two would come to disagree.
        """
        try:
            size = self.inj.evaluate(
                self.lifecycle.main_frame,
                "({w: window.innerWidth, h: window.innerHeight})")
        except Exception:
            return None, None
        if not isinstance(size, dict):
            return None, None
        return size.get("w"), size.get("h")

    def _center_point(self, frame_id: str, element: str, position=None):
        """The point of `_aim`, without its offset."""
        return self._aim(frame_id, element, position)[0]

    def _in_view(self, point) -> bool:
        """Is a point of the main frame inside its viewport? Yes when the size cannot be read."""
        w, h = self._viewport()
        return w is None or (0 <= point[0] < w and 0 <= point[1] < h)

    def _aim(self, frame_id: str, element: str, position=None):
        """Where the event lands: the quad's centre, or the caller's offset.

        Returns `(point, offset)`: the point in main-frame coordinates and the
        same point from the top-left of the element's box, which is what the
        engine's scroll takes. `(None, None)` when there is no quad.

        ⛔ No quad is NOT an error to propagate: it means "not visible
        right now", i.e. a RETRYABLE condition. Raising here would turn an
        element that's about to appear into a failure.

        ⛔ `position` IS PART OF THE CONTRACT AND WAS NOT IMPLEMENTED. Every
        pointer action in Playwright takes `position={x, y}` - an offset from
        the element's top-left - and this server ignored it, so a caller who
        pinned a point got the centre and no error. Two consequences, and the
        second is the one that matters here:

          * a documented option did nothing, silently;
          * the humanised cursor aims OFF-CENTRE on purpose and passes the
            point back through exactly this option. With it dropped, the last
            event of every element-targeted action landed on the exact
            geometric centre - one number, identical in every install,
            readable from a single event. The landing feature was inert on
            this transport and nothing failed.

        ⛔ Measured from the TOP-LEFT of the PADDING box, as Playwright's server
        does (`_offsetPoint`): the quad is the border box, so the left and top
        border widths are added. The quad is in main-frame coordinates like
        everything else on this path, so the offset is added to its minimum x
        and y rather than to the mean.
        """
        # ⛔ BOUNDED BY THE COMMAND'S TIME, OR BY NOTHING (`deadline.within`). Until
        # 41.38.0 every one of these reads had a 10 s bound of its own, which
        # neither Playwright nor the originals of the other clients have: an
        # action with a 30 s timeout on a loaded host failed in 10.
        r = self.c.send("Page.getContentQuads",
                        {"frameId": frame_id, "objectId": element},
                        session=self.session, timeout=None) or {}
        quads = r.get("quads") or []
        if not quads:
            return None, None
        # The box of the node is the union of its quads (a link on two lines has two).
        corners = [each[k] for each in quads for k in ("p1", "p2", "p3", "p4")]
        if isinstance(position, dict) and "x" in position and "y" in position:
            # ⛔ THE BOX OF EVERY QUAD: an inline element on more than one line
            # has one quad per line, and Playwright measures from the box that
            # holds them all, not from the first line.
            left, top = self.inj.border_widths(frame_id, element)
            point = (min(p["x"] for p in corners) + left + float(position["x"]),
                     min(p["y"] for p in corners) + top + float(position["y"]))
        else:
            q = quads[0]
            points = [q["p1"], q["p2"], q["p3"], q["p4"]]
            point = (_floats.exact_sum(p["x"] for p in points) / 4.0,
                     _floats.exact_sum(p["y"] for p in points) / 4.0)
        return point, (point[0] - min(p["x"] for p in corners),
                       point[1] - min(p["y"] for p in corners))

    # ── the loop ────────────────────────────────────────────────────────────
    def _states(self, frame_id: str, element: str, states: list, lands_on: Optional[str] = None, in_view: bool = False,
                front: bool = True) -> dict:
        """`element_states`, with a covered page brought to the front first (see `_retry`), or left behind when the element is only
        brought into view: it draws no frames, and is not asked to stand still. `lands_on` names the element the
        engine judges the pointer's events against (`_act_on_target`): it holds it from this question on."""
        arm = {} if lands_on is None else {"lands_on": lands_on}
        result = self.inj.element_states(frame_id, element, states, unless_hidden=front, **arm)
        if result.get("hidden") and in_view:
            return self.inj.element_states(frame_id, element, [state for state in states if state != "stable"])
        if result.get("hidden"):
            self.hand.front = ""        # the page says it is behind, whatever was known
            if self.hand.take(self) == CAME:
                result = self.inj.element_states(frame_id, element, states, **arm)
        return result

    def _retry(self, selector: str, run, *, states=None,
               timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
               position=None, element_id: Optional[str] = None,
               trial: bool = False, strict: bool = False,
               force: bool = False, needs_point: bool = True,
               once: bool = False, gesture: bool = False, arm: bool = False, in_view: bool = False,
               front: bool = True):
        """Resolve, check, act, and if something doesn't match, START OVER.

        ⛔ `once` IS FOR A CLIENT WHOSE ORIGINAL DOES NOT START OVER. Selenium
        (Marionette) and pyppeteer try an action once and raise what they
        found; only Playwright waits for the element to become actionable. A
        turn that does not act raises at once with its reason, while
        `timeout` keeps bounding what the action itself waits for, such as the
        typing persona's pause before the first key (`_reach_field`): one
        attempt is not no time. A scroll that brings the point into view is
        part of the same attempt, as it is in Marionette's click.

        ⛔ `needs_point=False` IS FOR AN ACTION THAT DOES NOT TOUCH THE SCREEN.
        Setting a file input's files goes through the engine, not the pointer,
        and the input it is aimed at is usually HIDDEN - a styled button in
        front of an `<input type=file>` with `display:none`. Asking that input
        for a quad answered "it isn't visible" on every turn until the
        timeout, so an upload to the commonest upload widget there is could
        not happen through either door, `set_input_files` or a file chooser's
        `set_files`. Such an action gets the element and no point: no scroll,
        no hit test, nothing a hidden element cannot satisfy.

        ⛔ AND IT IS A PROPERTY OF THE ACTION, NOT OF FILE INPUTS: every action
        whose `states` are empty declared that it needs no visibility, and the
        quad put the requirement back. `focus`, `blur` and `dispatch_event` on
        a `display:none` element timed out the same way, 4 s out of 4, where
        Playwright performs all three; they pass `needs_point=False` too.

        ⛔ `gesture` IS A HAND ON THE MOUSE: click, hover, check, the press of a drag. With a hand (`motion`) an element out of view is brought
        in with the wheel before the engine's scroll is asked (`_reach_by_wheel`), which then has nothing left to move; what
        the wheel cannot do, the engine's scroll does. Without a hand, without a gesture or in a trial
        nothing changes. `arm` is an action of the pointer whose events are judged (click, hover, check): `cursor` chooses its point.

        ⛔ `in_view` ONLY BRINGS THE ELEMENT INTO VIEW (a picture of it, `scroll_into_view_if_needed`): the whole of it and not a
        point, with no hand and no page brought to the front. An element the scroll cannot show is not waited to stand still: a
        frame out of view draws ever more rarely. `front` False only waits, and leaves a covered page where it is.

        ⛔ STARTING OVER IS FREE FOR WHAT LEFT WITH ITS DOCUMENT, as in Playwright: whatever was done to an element of a document
        that is gone is gone with it, so a selector starts over in the next one, before `run` and inside it. What `run` does to the
        page and not to the element (a press, a key) raises none of the errors that start over, and `check` says so itself.

        ⛔ `position` travels HERE and not through each action, because the
        point is recomputed on every turn of this loop: an offset applied by
        the caller once would be stale the moment the page moved, which is
        precisely the case this loop exists to absorb.

        ⛔ `element_id` IS THE ElementHandle CASE, and it changes exactly three
        things. The node is not looked up again - a handle names one node, and
        re-querying the selector would be a different element with the same
        description, which is not what `handle.click()` means. The node is NOT
        disposed at the end, because it belongs to the caller and disposing it
        would destroy the handle they still hold. And what says the node is GONE
        ends the loop at once, `once` or not (`error:notconnected`, its world
        destroyed, the engine's "detached"): a selector finds the node that took
        its place, a handle names that one, and stock Playwright raises there.

        Everything else is deliberately shared: states, the point, the scroll,
        the hit-target check. A second loop for handles would be a second
        definition of "actionable" and a second click path, and two click paths
        are two fingerprints.
        """
        f = frame_id or self.lifecycle.main_frame
        if f is None:
            raise RuntimeError("no main frame: the page isn't ready")
        states = ACTION_STATES if states is None else states
        deadline = running()
        reason = "haven't tried yet"
        turns = 0
        misses = 0

        def end_in_time(now: bool = False):
            if now or deadline.passed():
                raise ElementNotActionable(
                    "%r not actionable in %.0fs after %d attempts. Last "
                    "reason: %s" % (selector, timeout, turns, reason))

        reach = None
        if gesture and self.motion is not None and not trial and (self.cursor is not None or self.engine_approach):
            hand = (_reach_by_wheel.Hand(self.glide_to, self.hand_plan, self.motion_budget_s) if self.cursor is None
                    else self.cursor.wheel_hand())
            reach = _reach_by_wheel.Reach(self, hand, f, position, deadline)

        while True:
            # Here too, and not only at the end of a turn: a turn that starts over from its middle (`continue`) never gets there.
            if turns:
                end_in_time()
            turns += 1
            element = None
            ours = False
            # The hand found its point free before it moved: a "no" that comes later is the page that moved, not a miss to scroll for.
            free = False
            # An element of a frame is asked whether it stands still only once it is in view: a frame of another site that its
            # parent has scrolled out of view draws from the throttled refresh driver (`PresShell::ComputeActiveness`), whose
            # interval doubles each round, and the two frames `stable` waits for do not come within the action's time.
            later = bool(states) and "stable" in states and not force and needs_point and f != self.lifecycle.main_frame
            now = [state for state in states if state != "stable"] if later else states
            try:
                if element_id is not None:
                    # The caller's node, fixed. Not re-queried and not ours.
                    element = element_id
                else:
                    # ⛔ FROM SCRATCH on every turn. A handle from the previous
                    # turn could point to a node the DOM has since replaced.
                    # ⛔ `strict` REACHES HERE OR IT MEANS NOTHING. The
                    # injected script has always known how to raise on it and
                    # the chain accepts it, but no caller ever passed it: the
                    # default stayed false, so a selector matching MORE THAN
                    # ONE element acted on the FIRST instead of refusing. That
                    # is not only correctness - the automation was touching an
                    # element nobody had chosen.
                    # A world born late is waited for here, with what is left of the action's time.
                    self.inj.context_id(f, timeout=deadline.left())
                    element = self.inj.query_selector(f, selector, strict=strict)
                    ours = True
                if not element:
                    reason = "the selector finds nothing"
                elif states and not force:
                    # A page covered by a tab opened after it is hidden, and `stable` waits for two animation frames that a hidden page
                    # draws from the inactive refresh driver: one driver a tick, one second doubling at each full round
                    # (`nsRefreshDriver.cpp`), so with many covered pages that animate the wait outlasted the whole timeout, while the
                    # engine only brought the tab forward with the first input event, after this wait. So the tab is chosen first, as a
                    # user chooses it before moving the mouse, and only when the page says it is hidden: a page in front gets no command,
                    # and another page driven at the same time keeps its focus. A page that stays hidden waits as before.
                    result = self._states(f, element, now, element if arm and not trial else None, in_view, front)
                    if element_id is not None:
                        _heard("elementStates", result.get("missing"))
                    if not result.get("ok"):
                        reason = "missing %s" % result.get("missing",
                                                            "a state")
                        element_ok = False
                    else:
                        element_ok = True
                else:
                    element_ok = True

                if element and element_ok and not needs_point:
                    if trial:
                        return None
                    return run(f, element, None)
                if element and element_ok:
                    # ⛔ SCROLL FIRST, AND THE ENGINE DECIDES WHETHER TO. "Visible" is true of an element three thousand pixels down,
                    # or hidden by a container that scrolls (overflow auto, scroll or hidden), or in a frame its parent has
                    # scrolled out of view; in all three the point still has coordinates, often inside the viewport. Only the
                    # engine knows every box that clips the node, so it is asked on every turn, with the point as a rect of size
                    # 0 of the element's box. It moves nothing that is in full view. Then the quad is read again: if the point
                    # moved, the checks run again on the new geometry (not with `force`, which skips them: it takes the new point).
                    # ⛔ The quad is in the MAIN frame's pixels and the engine reads the rect in the element's frame: under a
                    # transform on an iframe (scale) they differ. In a child frame, with no `position`, the whole element is
                    # asked for instead.
                    # Another attempt after a point that was not the element's: the whole element is taken to the end, the centre or
                    # the start, whether or not the point is in view, in place of the engine's scroll, as Playwright's server does.
                    align = _RETRY_ALIGNMENTS[misses % len(_RETRY_ALIGNMENTS)]
                    if reach is not None:
                        if reach.turn(element, misses):
                            reason = "turned the wheel toward the element"
                            continue
                        if reach.answered == misses:
                            align = None
                    if align is not None:
                        self.inj.scroll_element(f, element, align)
                    point, offset = self._aim(f, element, position)
                    if point is not None and align is None:
                        rect = None
                        # A point the wheel already showed is asked for as a point, so a child frame's element is not moved.
                        if not in_view and (position is not None or f == self.lifecycle.main_frame
                                            or (reach is not None and reach.point_in_view)):
                            rect = {"x": offset[0], "y": offset[1], "width": 0, "height": 0}
                        self.inj.scroll_into_view(f, element, rect)
                        moved = self._center_point(f, element, position)
                        # Only an action that waits for the element to stand still starts over: `select_text` does not, and an
                        # element that never stops moving would have it start over for ever.
                        if moved != point and not force and "stable" in states:
                            reason = ("the element was not in full view; "
                                      "scrolled it in and starting over")
                            continue
                        point = moved
                    if later and point is not None and not (in_view and not self._in_view(point)):
                        result = self._states(f, element, ["stable"], None, in_view)
                        if element_id is not None:
                            _heard("elementStates", result.get("missing"))
                        if not result.get("ok"):
                            reason = "missing %s" % result.get("missing", "a state")
                            continue
                        point = self._center_point(f, element, position)
                    if point is None:
                        reason = _NO_QUAD
                        # `force` asked for no check that would say the handle's node is gone, and a node that is gone has no quad:
                        # the engine's scroll refuses it as detached. Of a node with no layout it says that, and the wait goes on.
                        if force and element_id is not None and not once:
                            self.inj.scroll_into_view(f, element)
                    elif trial:
                        # ⛔ TRIAL STOPS HERE, AND HERE IS THE ONLY PLACE IT CAN.
                        #
                        # It used to stop nowhere. The public API accepts it on
                        # 31 signatures and `_juggler/` never mentioned it, so
                        # `click(trial=True)` performed a real click. The only
                        # reader was the cursor wrapper, which took it as a
                        # reason to skip the approach and then ran the action
                        # anyway: the worst of the three possible behaviours,
                        # because the click went out in the most recognisable
                        # form there is, with no pointer movement before it.
                        #
                        # This loop is where it belongs. `trial` is a statement
                        # ABOUT ACTIONABILITY - run the checks, skip the act -
                        # and this loop is the only thing that knows what
                        # actionable means. Honouring it inside each action
                        # would be the same sentence written six times, and the
                        # seventh action would be written without it.
                        #
                        # The hit target is checked too: a trial that answers
                        # yes, followed by a click that lands elsewhere, has
                        # told the caller nothing. It costs one pure read.
                        #
                        # ⛔ Unless `force`, which skips that check on the real
                        # path: a trial has to answer the question the caller
                        # would actually ask, and `trial=True, force=True` asks
                        # whether a FORCED action would go through.
                        if not force:
                            verdict = self.hit_target(f, element, point)
                            if verdict != "done":
                                raise WrongHitTarget(verdict)
                        return None
                    else:
                        # ⛔ THE HAND COMES BEFORE THE FOCUS AND BEFORE THE FIRST MOVE, and never while the element is waited for. When it
                        # was elsewhere, or the page was behind, what was read of the element is old: it is looked at again, with the hand
                        # here. A field is then given the focus in a page that has it, and its caret stays where it was (F643).
                        reason = "" if in_view else self.hand.take(self)
                        if reason:
                            continue
                        chosen = None
                        if callable(position):
                            chosen = position(f, element)
                        elif arm and self.cursor is not None:
                            chosen, free = self.cursor.choose(f, element, position, force), True
                        if chosen is not None:
                            point = self._center_point(f, element, chosen)
                        if point is None:
                            reason = "the element lost its quad while the point was chosen"
                            continue
                        return run(f, element, point)
            except WorldNotBorn as e:
                # The frame's world did not come in what was left of the action's time: the action's own timeout,
                # reported as one.
                reason = str(e)
            except ContextDestroyed:
                # ⛔ THE FRAME NAVIGATED: the element belonged to a world that
                # is gone, so starting over on the new document is the same
                # as "notconnected" below.
                if element_id is not None:
                    raise
                reason = "the frame navigated while the element was used"
            except EvaluationError as e:
                # ⛔ "notconnected" means the node disappeared BETWEEN the
                # resolution and the use: it's the case the loop exists to
                # absorb, not a failure. Everything else propagates.
                if "notconnected" not in str(e) or element_id is not None:
                    raise
                reason = "the node detached while I was using it"
            except ReplyTimeout as e:
                # The page did not answer within the action's time: the
                # action's own timeout, reported as one. Nothing is asked twice.
                reason = "the page did not answer in time (%s)" % e
                end_in_time(True)
            except ProtocolError as e:
                # ⛔ THE PAGE TOOK THE NODE AWAY BETWEEN ITS QUAD AND THE SCROLL, and the engine refuses the scroll with one of two
                # sentences (`_NODE_GONE`). It is "notconnected" and "no quad" again, said by the engine: a page that draws its
                # list again and again does it at any moment, and the scroll is asked on every turn. Playwright's server reads the
                # same two sentences as `error:notconnected` and `error:notvisible`. Any other refusal is the caller's, and so are
                # these for a client that tries once: Selenium's stale element is the engine's sentence.
                gone = next((said for text, said in _NODE_GONE if text in str(e)), None)
                if once or gone is None or (element_id is not None and gone != _NO_QUAD):
                    raise
                reason = gone
            except WrongHitTarget as e:
                # ⛔ This too is a condition of the WORLD, not a failure: the
                # point stopped belonging to the element before we committed,
                # so nothing was done and starting over is free. The point gets
                # recalculated on the new geometry.
                #
                # ⛔ AND THAT SENTENCE IS THE INVARIANT THIS LOOP RESTS ON:
                # STARTING OVER IS SOUND ONLY WHILE NOTHING HAS HAPPENED. It
                # was broken for four versions. `_act_on_target` used to read
                # the DOM again AFTER the event and raise this same exception
                # on what it found, so "the click missed" and "the click worked
                # and the control moved out from under the pointer" arrived
                # here as the same word - and this line repeated the action.
                # Measured on 0.22.0: thirty-nine clicks delivered for one
                # call, and a toggle flipped twice and reported success.
                #
                # Nothing may raise this after committing. An action that needs
                # to report something about what it did afterwards must say so
                # in its RESULT: a retry loop cannot un-press a button, so it
                # must never be handed a reason to press one twice.
                misses += not free
                reason = "the event would have landed elsewhere (%s)" % e
            except _PressAgain as e:
                # ⛔ THE ONE START OVER AFTER A PRESS. The engine says the element left its document while the button was
                # down and that the page had no click of any element since, or that no press reached the page: nothing was
                # clicked, and a person presses again. Anything else that went out stays `ActionMissed`.
                reason = "no click was born, nothing was clicked (%s)" % e
                self._pause_before_pressing_again()
            finally:
                # Only what this loop resolved. Disposing the caller's handle
                # here would make `handle.click()` destroy the handle, and the
                # NEXT call on it would fail with the node not existing - an
                # error naming neither the cause nor the previous call.
                if element and ours:
                    self.inj.dispose(f, element)

            if once:
                raise ElementNotActionable(
                    "%r not actionable: %s" % (selector, reason))
            end_in_time()
            # The element is not ready: the other pages work meanwhile, unless this hand holds a button or a key down.
            if not (self._pointer_buttons or self.keyboard.modifiers):
                self.hand.let_go()
            waiting.about_to_wait(False)
            time.sleep(0.05)

    # ── the hit target ──────────────────────────────────────────────────────
    def hit_target(self, f, element, point) -> str:
        """Does a MAIN-FRAME point land on `element`? `"done"`, or what is there.

        ⛔ ONE QUESTION, ONE ANSWER, THREE ASKERS: the trial, the check before
        a commit, and the humanised cursor choosing an off-centre landing
        (`ElementHandle.checkHitTarget`). The cursor used to answer it on its
        own with `document.elementFromPoint` at main-frame coordinates, which
        is wrong twice: inside a nested frame the number means another place,
        and inside a shadow root the hit is the host, never the control. Both
        made every landing fail its check and fall back to the exact geometric
        centre - one number for every click. Asking here means the cursor
        accepts exactly the points the action itself would accept.
        """
        return self.inj.check_hit_target(f, element, self._hit_point(f, point))

    def _hit_point(self, f, point, here: Optional[dict] = None):
        """The caller's point, expressed in `f`'s own coordinate space.

        ⛔ A POINT IS ALWAYS IN THE MAIN FRAME'S SPACE when it gets here:
        `Page.getContentQuads` answers there and `dispatchMouseEvent` wants it
        there. Handing that number to a hit test running INSIDE a nested frame
        asks the child about a coordinate that means something else, and it
        answers `<html>` - which is how a covered element used to be reported
        for something sitting right under the pointer.

        The shift is where the frame's viewport starts in the main frame's,
        read from the engine rather than recomputed here: the page's own
        `mozInnerScreen*` is the same in every process of the window, so a
        frame of another process cannot be placed with it.
        """
        if f == self.lifecycle.main_frame:
            return point
        here = here or self.inj.frame_origin(f)
        dx, dy = point[0] - here["x"], point[1] - here["y"]
        # ⛔ A SHIFT IS ENOUGH ONLY WHILE NOTHING TRANSFORMS THE FRAME. Under a CSS
        # scale or skew on the `<iframe>` (or on something above it) the main
        # frame's pixel is not the frame's pixel plus an offset, and the shift
        # alone asked the frame about another place: `<button r1c0>` or `<html>`
        # for a click that was aimed, and landed, on the right element. The
        # engine says where one pixel along the frame's x and y goes in the main
        # frame (`ex`, `ey`), and the point is taken back through that 2x2.
        # An engine that does not send them is one that only knows the shift.
        ex, ey = here.get("ex"), here.get("ey")
        if not ex or not ey:
            return (dx, dy)
        det = ex["x"] * ey["y"] - ey["x"] * ex["y"]
        if abs(det) < 1e-9:           # a frame flattened to a line shows no point of its own
            return (dx, dy)
        return ((dx * ey["y"] - dy * ey["x"]) / det,
                (ex["x"] * dy - ex["y"] * dx) / det)

    def _act_on_target(self, f, element, point, *, approach, commit,
                       force: bool = False, hover: bool = False,
                       selector: Optional[str] = None, strict: bool = False,
                       again: bool = False, modifiers: Optional[Sequence[str]] = None):
        """Approach, check that the point still belongs to the element, and
        only then do the thing that cannot be taken back.

        ⛔ WITH A HAND THE PATH, THE PAUSE AND THE PRESS ARE ONE STROKE, and the
        page is waited for only once it is over (F602): what the hand still
        wants to know on the way it asks without waiting (`_looks_at`). Without
        one the question is waited for between the approach and the commit.

        `modifiers` are keys (`Keyboard.modifiers_held`), up after the commit
        and up again if anything raises. A hand presses them once it is there:
        held for the whole path they would have to repeat, as a key does
        (F619). Without a hand they go down before the one move, as in
        Playwright, and the target is looked at once before that, so a target
        that is somebody else's raises with nothing pressed.

        ⛔ `force` SKIPS THE CHECK, AND THAT IS NOT AN EXEMPTION - IT IS WHAT
        THE OPTION MEANS. "Receives events" is one of the actionability checks
        `force` is documented to bypass, and an overlay intercepting the
        pointer is the ordinary reason somebody passes it. Honouring `force`
        on the state checks alone would leave it half wired, which is the
        defect this was: an option accepted on every public signature that
        changed nothing a caller could observe.

        ⛔ IT USED TO BE AN INTERCEPTOR, and that history is why the shape here
        matters. An interceptor watched each event WHILE it arrived and BLOCKED
        the ones whose point had stopped belonging to the element. It needed
        capture listeners for the duration of every action, and the block
        itself was a tell: a real `mousedown` that vanishes under
        `preventDefault` is not something any input stack produces.

        It was replaced by two pure DOM reads, one before the action and one
        after, and the one AFTER is what this corrects.

        ⛔ A CHECK AFTER THE EVENT CANNOT ANSWER THE QUESTION IT IS ASKED, AND
        IT DROVE A RETRY. Once the event has gone out, these two are the SAME
        observation:

            the point stopped belonging to the element BEFORE the event, so the
            click landed on something else;

            the point stopped belonging to the element BECAUSE of the event, so
            the click landed exactly where it was aimed and the control did
            what it exists to do.

        The second is not an edge case, it is most controls. Measured on the
        published 0.22.0, one `browser_click` per call: a button that hides
        itself on click received THIRTY-NINE clicks and the call then reported
        failure; a panel toggle was opened and closed by a single call, which
        reported success; a button that only moves, and one that does nothing,
        were correct thirty times out of thirty. The discriminant is not
        movement - it is the target ceasing to be hittable BY ITS OWN EFFECT.

        A check whose negative result carries no information cannot gate
        anything, so it is gone rather than narrowed. What it leaves behind is
        the invariant `_retry` depends on: starting over is sound only while
        nothing has happened, and every raise here is now before `commit`.

        ⛔ AND THE READ MOVED AFTER `approach`, WHICH IS WHERE THE RACE IS. It
        used to run before the pointer moved, so a page that rearranges itself
        on hover - a menu opening under the cursor is the ordinary case - was
        judged in the layout that existed before the thing that changed it.
        What is left is one round trip between this read and the press. Closing
        that one belongs to the engine, the only place that can verify and
        dispatch without a gap; it is not closed by reading the DOM again
        afterwards, which is what this function just stopped doing.

        Measured by `tests/gates/injected_page_surface.js`: the bundle touches
        the page's window zero times, in every phase.

        ⛔ AND WHAT CLOSES THE GAP IS NOT A THIRD READ OF THE GEOMETRY. It is
        the engine telling us where each event LANDED, recorded at dispatch by
        a privileged listener the page cannot see (`Page.pointerLanded`). That
        answer distinguishes what a read after the fact cannot: an event that
        hit the element and then saw it move away by its own effect landed ON
        the element, and says so. The press and the release of a click
        must both have landed on the element or inside it, which
        is also the condition under which the DOM composes a `click`. A miss
        raises `ActionMissed`, which `_retry` does not catch: something has
        happened, and the invariant this loop rests on is that it starts over
        only while nothing has. A `hover` is judged by its moves
        (`_came_onto`), and one that missed has done nothing: it starts over.

        `force` skips this as it skips the check before: the caller has said
        the event is to go wherever the pointer is, and an overlay receiving it
        is then not a miss but the request. Only a press that never reached
        the page is one. [B217]

        ⛔ A PRESS WHOSE RELEASE MISSED IS NOT ALWAYS A MISS, because a page
        changes under a held button (a menu that opens over its trigger, a
        button drawn again). `_after_a_press_without_a_click` says which is
        which, from what the engine adds to each verdict (`kept`, `clicked`,
        `clickBase`, `covered`). `selector` is what names the element, None for
        a caller's handle; `again` says the caller can press once more.
        """
        hand = self.pointer_persona is not None
        if not hand and modifiers is not None and not force:
            self._require_hit_target(f, element, point)
        # ⛔ WHERE EACH EVENT LANDED COMES BACK WITH ITS DISPATCH: every mouse
        # event of the commit, and of the path of a hover, names this element (`landsOn`), which the engine
        # holds since the question of its states, and is judged when the page
        # handled it, in the same turn. A question asked afterwards
        # (`Page.pointerLanded`, until firefox-39) met whatever the page had
        # become by then - a submit that navigated had already taken the
        # element away. [B230]
        self._landing_target, self._landings = (f, element) if hover else None, {}
        try:
            with self._stroking() if hand else self._holding_keys(modifiers):
                if hand and not hover:
                    self._look = self._looks_at(f, element, point, force)
                approach()
                if not hand and not force:
                    self._require_hit_target(f, element, point)
                with self._holding_keys(modifiers) if hand else nullcontext():
                    self._landing_target = (f, element)
                    result = commit()
        finally:
            self._landing_target = self._look = None
        if hover:
            if not force:
                self._came_onto(self._landings.get("mousemove", [None]))
            return result
        # Of the two presses of a double click, what the element's own document heard: the next one's, which the first
        # click opened, takes back nothing of it.
        landings = {kind: next((v for v in reversed(heard) if "kept" in (v or {})), heard[0])
                    for kind, heard in self._landings.items()}
        down = landings.get("mousedown")
        # The engine let no press reach a document that takes no input of a user yet, or that is under a dialog: nothing was
        # clicked, and whoever asked for it can press again. Asked before the dialog's branch below, which would call done a
        # click that never had its press.
        if down and down.get("refused"):
            raise _PressAgain("the action went out but did not reach the element: mousedown landed on %s" % down["on"])
        if force:
            return result
        # ⛔ A DIALOG THE ACTION OPENED ENDS THE ENGINE'S WAIT with no verdict:
        # the page's process is inside the dialog, and the dialog is the proof
        # that the action landed.
        kinds = ("mousedown", "mouseup")
        if any(landings.get(kind, False) is None for kind in kinds):
            return result
        missed = ["%s was never sent" % kind if kind not in landings
                  else "%s landed on %s" % (kind, landings[kind]["on"])
                  for kind in kinds
                  if kind not in landings or not landings[kind]["landed"]]
        if missed:
            message = "the action went out but did not reach the element: " + "; ".join(missed)
            if not down:
                raise ActionMissed(message)
            up = landings.get("mouseup") or {}
            # Pressed in another document than the element's: a click the next one had may be this press's.
            if "kept" not in down:
                if "kept" not in up and self._clicked_in_the_next_document(f, element, selector, strict):
                    return result
                raise ActionMissed(message)
            self._after_a_press_without_a_click(f, down, up, message,
                                                selector=selector, strict=strict, again=again)
        return result

    @staticmethod
    def _came_onto(moves: list) -> None:
        """Is the pointer on the element after these moves of a hover? One that landed there, on an element which then left, alone or
        with its frame, says so: it is what the pointer did. And so does a dialog open at the end (None). Otherwise `WrongHitTarget`:
        a move takes nothing away, and the hand can come again."""
        last = moves[-1]
        if last and not last["landed"] and (last.get("kept") or not any(move and move["landed"] for move in moves)):
            raise WrongHitTarget(last["on"])

    def _require_hit_target(self, f, element, point) -> None:
        """Raise `WrongHitTarget` when the point is not the element's."""
        verdict = self.hit_target(f, element, point)
        if verdict != "done":
            raise WrongHitTarget(verdict)

    def _holding_keys(self, modifiers: Optional[Sequence[str]]):
        """The keys of an action's `modifiers=` down for the block; with none asked, the keyboard is not touched."""
        return nullcontext() if modifiers is None else self.keyboard.modifiers_held(modifiers, self._stroke)

    def _after_a_press_without_a_click(self, f, down, up, message: str, *,
                                       selector: Optional[str], strict: bool, again: bool) -> None:
        """A press went out and its release was not heard by the element. Returns when the action is done all the same.

        Done: the press landed and had its effect, taking the element from its document or putting something over it,
        as it does for a person. Done: the press landed and the element's document heard no release (it left, as when a
        `mousedown` navigates), which stock Playwright reports as done too. Done: the page had a click and it reached the element the selector names now (a page
        that draws its button again gives the click to the new one). Otherwise a page that had a click is not clicked a
        second time: `ActionMissed`. With no click and the element gone, `_PressAgain` where the caller can.
        """
        if down["landed"] and (not down["kept"] or up.get("covered") or "kept" not in up):
            return
        if up.get("clicked"):
            if selector is not None and self._click_reached(f, selector, strict, up.get("clickBase", 0)):
                return
        elif again and not up.get("kept", True):
            raise _PressAgain(message)
        raise ActionMissed(message)

    def _clicked_in_the_next_document(self, f, element, selector: Optional[str], strict: bool) -> bool:
        """Is the document of `element` gone, and did the element `selector` names now have the click? Asking about
        `element` fails once its document is gone; while it answers, the clicks a document had may be earlier ones and
        what took the press is something else. A caller's handle names nothing in the next document."""
        if selector is None:
            return False
        try:
            self.c.send("Page.clickLandedOn", {"frameId": f, "objectId": element, "since": 0}, session=self.session)
        except ReplyTimeout:
            return False
        except (EvaluationError, ContextDestroyed, ProtocolError):
            return self._click_reached(f, selector, strict, 0)
        return False

    def _click_reached(self, f, selector: str, strict: bool, since: int) -> bool:
        """Did a click the page had after the `since`th reach the element `selector` names now? Whatever goes wrong on
        the way (a navigation, a selector that names two elements now) is a no: the press is already out, so there is
        nothing to do but report the miss."""
        try:
            element = self.inj.query_selector(f, selector, strict=strict)
            if not element:
                return False
            try:
                answer = self.c.send("Page.clickLandedOn", {"frameId": f, "objectId": element, "since": since},
                                     session=self.session)
            finally:
                self.inj.dispose(f, element)
        except (EvaluationError, ContextDestroyed, ProtocolError, ReplyTimeout, WorldNotBorn):
            return False
        return bool((answer or {}).get("landed"))

    def _pause_before_pressing_again(self) -> None:
        """The wait before a click that was not born is pressed again (`_behaviour.plan_press_again`: longer than the
        double-click time), never past the action's time. When what is left does not hold it, all of it passes and the action
        ends at its timeout with no second press."""
        from ._behaviour import plan_press_again
        nonce = 0 if self.typing_persona is None else self.acts.next("press-again")
        pause = plan_press_again(self.typing_persona, nonce) / 1000.0
        waiting.about_to_wait(False)
        time.sleep(running().slice(pause))

    # ── waiting ─────────────────────────────────────────────────────────────
    def wait_for_selector(self, selector: str, *, state: str = "visible",
                          timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
                          strict: bool = False, root: Optional[str] = None):
        """Waits for a selector to reach a state, and returns its handle.

        `root` is the objectId of an element in this frame's utility world: the
        selector is then looked for INSIDE it, as Playwright's
        `ElementHandle.waitForSelector` does (`Frame.waitForSelector` with a
        `scope`). A root that is not connected fails at once, in every state,
        with Playwright's `Element is not attached to the DOM`
        (`EvaluationError`). Without it the wait is the one it always was,
        against the document.

        ⛔ THE HANDLE IS NOT DISPOSED HERE, and that is deliberate: the caller
        is about to use it. `_retry` disposes what it resolves on every turn
        precisely because it re-resolves, so this cannot go through it - it
        would hand back an objectId it has just released, and a released handle
        does not raise, it answers wrong.

        ⛔ AND `state="attached"` AND `"detached"` ARE NOT ELEMENT STATES. The
        injected script knows visible / hidden / enabled / disabled / editable
        / checked; presence in the DOM is answered by the selector resolving at
        all, so those two are handled here rather than asked of a function that
        would reject them.

        ⛔ A SELECTOR THAT MATCHES NOTHING IS ALREADY `hidden` (and `detached`),
        and `hidden` NEVER HANDS BACK A HANDLE. Stock Playwright's
        `Frame.waitForSelector` returns null in the first turn when the
        selector resolves to no element and the state is `hidden` or
        `detached`; and for `hidden` on a present element that is not visible
        it returns null too, the element it waited for being the one that went
        away. Polling "the selector matches nothing" until the timeout made a
        wait for a spinner that was already gone stall for its whole timeout.
        """
        frame = frame_id or self.lifecycle.main_frame
        if frame is None:
            raise RuntimeError("no main frame: the page is not ready")
        deadline = running()
        reason = "not tried yet"

        def ran_out(why):
            return ElementNotActionable("%r did not become %s in %.0fs. Last reason: %s"
                                        % (selector, state, timeout, why))

        while True:
            try:
                # A world born late is waited for here, with what is left of the wait's time.
                self.inj.context_id(frame, timeout=deadline.left())
                if root is None:
                    element = self.inj.query_selector(frame, selector, strict=strict)
                else:
                    element = self.inj.query_selector(frame, selector, strict=strict,
                                                      root=root)
            except WorldNotBorn as late:
                # No world, so nothing was read: never an element that is not there, which `hidden` would succeed on.
                raise ran_out(late) from late
            if state == "detached":
                if not element:
                    return None
                self.inj.dispose(frame, element)
                reason = "the element is still attached"
            elif not element and state == "hidden":
                return None
            elif element:
                if state == "attached":
                    return element
                try:
                    if self.inj.element_state(frame, element, state):
                        if state == "hidden":
                            self.inj.dispose(frame, element)
                            return None
                        return element
                    reason = "the element is not %s" % state
                except (EvaluationError, ContextDestroyed, WorldNotBorn) as failure:
                    # A world that went is a document that went: the next
                    # turn asks the new one.
                    reason = str(failure)
                self.inj.dispose(frame, element)
            else:
                reason = "the selector matches nothing"
            if deadline.passed():
                raise ran_out(reason)
            waiting.about_to_wait(False)
            time.sleep(0.05)

    # ── the actions ─────────────────────────────────────────────────────────
    def hover(self, selector: str, *, timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
              position=None, modifiers: Optional[Sequence[str]] = None, element_id: Optional[str] = None, **opts):
        """`modifiers` are the names of the keys held for the hover (`Keyboard.modifiers_held`)."""
        def run(f, element, point):
            # The move IS the action here: the path stops short of it.
            def approach():
                if not self._approach(point, stop_short=True):
                    self._step_aside(f, element, point, force=bool(opts.get("force")))

            return self._act_on_target(
                f, element, point,
                approach=approach,
                commit=lambda: self._mouse_event("mousemove", point) or point,
                force=bool(opts.get("force")), modifiers=modifiers, hover=True)
        result = self._retry(selector, run, timeout=timeout, element_id=element_id,
                             frame_id=frame_id, position=position, gesture=True, arm=True, **opts)
        if opts.get("trial"):
            # Playwright presses them for a trial too (dom.ts): only the action of the mouse is left out.
            with self._holding_keys(modifiers):
                pass
        return result

    def click(self, selector: str, *, timeout: Optional[float] = 30.0, frame_id: Optional[str] = None, button: int = 0,
              delay_ms: Optional[float] = None,
              clicks: int = 1, position=None, modifiers: Optional[Sequence[str]] = None,
              element_id: Optional[str] = None, steps: Optional[int] = None, **opts):
        """`modifiers` are the names of the keys held for the click (`Keyboard.modifiers_held`): pressed once the pointer is
        there, so the press reads them from the keyboard, and released after the last release of the button.

        `steps` above 1 is Playwright's: the pointer goes to the point in that many events on a straight line, and no path is drawn (`_approach`)."""
        def run(f, element, point):
            def act():
                self._click_at_point(point, button=button, clicks=clicks, delay_ms=delay_ms)
                return point
            # The order is that of a user: approach, press, release. Skipping
            # the mousemove leaves the page without the hover, and there are
            # sites that open the menu right there - which is also why the
            # target is checked BETWEEN the two rather than before both.
            # One click of a selector is what can be looked up again and pressed again: the second press of a double
            # click and a caller's handle are neither.
            named = clicks == 1 and element_id is None
            return self._act_on_target(
                f, element, point,
                approach=lambda: self._approach_to_press(point, steps=steps),
                commit=act,
                force=bool(opts.get("force")),
                selector=selector if named else None, strict=bool(opts.get("strict")),
                again=named and not opts.get("once"), modifiers=modifiers)
        result = self._retry(selector, run, timeout=timeout, frame_id=frame_id,
                             position=position, element_id=element_id, gesture=True, arm=True, **opts)
        if opts.get("trial"):
            with self._holding_keys(modifiers):  # pressed for a trial too, as in `hover`
                pass
        return result

    def dblclick(self, selector: str, *, timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
                 delay_ms: Optional[float] = None,
                 button: int = 0, position=None, modifiers: Optional[Sequence[str]] = None,
                 steps: Optional[int] = None, **opts):
        """⛔ These are NOT two `click`s in a row: the second one must carry
        `clickCount: 2`, and it's that field - not the interval between the
        two - that gives birth to the `dblclick` event. Two clicks with
        `clickCount: 1` produce two `click` events and no `dblclick`, which
        is a silent failure: the action succeeds and the site's handler
        never fires.

        ⛔ AND IT FORWARDS `frame_id`, which it used to accept and drop. A
        double click on an element inside an iframe resolved the selector in
        the MAIN frame instead, so it either found nothing or found a
        same-named element in the wrong document. The signature said the
        argument was honoured; nothing else did."""
        return self.click(selector, timeout=timeout, button=button,
                          clicks=2, frame_id=frame_id, position=position,
                          modifiers=modifiers, delay_ms=delay_ms, steps=steps, **opts)

    def check(self, selector: str, *, timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
              position=None, element_id: Optional[str] = None, **opts):
        return self._set_checked(selector, True, timeout=timeout, element_id=element_id,
                                 frame_id=frame_id, position=position, **opts)

    def uncheck(self, selector: str, *, timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
                position=None, element_id: Optional[str] = None, **opts):
        return self._set_checked(selector, False, timeout=timeout, element_id=element_id,
                                 frame_id=frame_id, position=position, **opts)

    def _set_checked(self, selector: str, wanted: bool, *, timeout: Optional[float],
                     frame_id: Optional[str] = None, position=None,
                     element_id: Optional[str] = None, **opts):
        """`check` / `uncheck`.

        ⛔ It CHECKS FIRST, and rechecks after. Clicking without looking
        flips a box that was already right - that's the obvious defect -
        but the second check is the one that matters: a `<label>` that
        intercepts the click, or a handler that puts the value back, make
        the action succeed while leaving the wrong state. Without the
        recheck the failure surfaces much later, elsewhere.
        """
        def run(f, element, point):
            state = "checked" if wanted else "unchecked"
            if self.inj.element_state(f, element, state):
                return "already there"

            # ⛔ GOES THROUGH THE SAME PATH AS `click`, and it isn't a
            # finishing touch: the first draft called `_click_at_point`
            # directly and failed on the very page that shifts its layout
            # at 1200 ms. One single place knows how to click; two know it
            # only until one of them learns something the other doesn't.
            self._act_on_target(
                f, element, point,
                approach=lambda: self._approach_to_press(point),
                commit=lambda: self._click_at_point(point),
                force=bool(opts.get("force")),
                selector=selector if element_id is None else None, strict=bool(opts.get("strict")),
                again=element_id is None and not opts.get("once"))
            try:
                held = self.inj.element_state(f, element, state)
            except (ContextDestroyed, ProtocolError) as gone:
                # ⛔ THE CLICK TOOK THE DOCUMENT AWAY, and starting over would click on the next page. Playwright's words.
                if isinstance(gone, ReplyTimeout):
                    raise
                raise EvaluationError(NOT_ATTACHED) from gone
            if not held:
                raise EvaluationError(
                    "clicked but the box stayed %s: someone intercepted "
                    "the click or put the value back"
                    % ("unchecked" if wanted else "checked"))
            return state
        return self._retry(selector, run, timeout=timeout, element_id=element_id,
                           frame_id=frame_id, position=position, gesture=True, arm=True, **opts)

    def focus(self, selector: str, *, timeout: Optional[float] = 30.0,
              frame_id: Optional[str] = None,
              element_id: Optional[str] = None, **opts):
        """⛔ Does NOT require `visible`: `focus()` works on an off-screen
        element, and imposing the pointer states would time out an action
        that would have succeeded. Playwright does the same."""
        def run(f, element, point):
            self.hand.take(self)        # in a page behind, `focusNode` puts the caret of a field at its start (F643)
            return _heard("focus", self.inj.call(
                f, "(injected, el) => injected.focusNode(el)",
                {"objectId": element}, own_task=True))
        return self._retry(selector, run, states=[], timeout=timeout, frame_id=frame_id,
                           element_id=element_id, needs_point=False, **opts)

    def blur(self, selector: str, *, timeout: Optional[float] = 30.0,
             frame_id: Optional[str] = None, **opts):
        def run(f, element, point):
            answer = self.inj.call(
                f, "(injected, el) => injected.blurNode(el)",
                {"objectId": element}, own_task=True)
            # A caller's handle is Selenium's `clear`, blurred after its text is gone: it keeps the answer it had.
            return answer if opts.get("element_id") else _heard("blur", answer)
        return self._retry(selector, run, states=[], timeout=timeout, frame_id=frame_id,
                           needs_point=False, **opts)

    def into_view(self, selector: str, *, states: Sequence[str] = ("stable",), timeout: Optional[float] = 30.0,
                  frame_id: Optional[str] = None, element_id: Optional[str] = None):
        """Bring the whole element into view once it is in `states`, and return its box: `scroll_into_view_if_needed`, and the way
        of a picture to its element, which wants it "visible" too. Nothing of a hand, and the page stays where it is (`_retry`)."""
        return self._retry(selector, lambda f, element, point: self.inj.bounding_box(f, element), states=list(states),
                           timeout=timeout, frame_id=frame_id, element_id=element_id, in_view=True)

    def wait_for_state(self, selector: str, state: str, *, timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
                       element_id: Optional[str] = None) -> None:
        """Wait until the element is in `state`: Playwright's `waitForElementState`. Nothing is done to it, nor to the page."""
        self._retry(selector, lambda f, element, point: None, states=[state], timeout=timeout, frame_id=frame_id,
                    element_id=element_id, needs_point=False, front=False)

    def select_text(self, selector: str, *, timeout: Optional[float] = 30.0,
                    frame_id: Optional[str] = None, **opts):
        def run(f, element, point):
            # `selectText` does not look: the same call asks whether the node is still in its document.
            return _heard("selectText", self.inj.call(
                f, "(injected, el) => el.isConnected ? injected.selectText(el) : 'error:notconnected'",
                {"objectId": element}, own_task=True))
        return self._retry(selector, run, states=["visible"],
                           timeout=timeout, frame_id=frame_id, **opts)

    def _on_control(self, act):
        """`act` on the control a label stands for, or on the element itself, found ONCE for all that the action does ([B343]):
        found again by each half, a label got the focus of its field, and the engine was handed the label."""
        def run(f, element, point):
            target = self.inj.call(f, "(injected, el) => injected.retarget(el, 'follow-label')",
                                   {"objectId": element}, by_value=False)
            if not target:
                raise EvaluationError("control: error:notconnected")
            try:
                return act(f, target, point)
            finally:
                self.inj.dispose(f, target)
        return run

    def select_option(self, selector: str, options, *, timeout: Optional[float] = 30.0,
                      frame_id: Optional[str] = None,
                      element_id: Optional[str] = None,
                      elements: Optional[list] = None, **opts):
        """`select_option`. Options are given by value, label or index, or by
        their own nodes: `elements` are objectIds of `<option>` elements in the
        utility world, compared by identity, and they go before `options`.

        ⛔ The injected script only RESOLVES which options are meant; the
        engine selects them through the dropdown's own path
        (`Page.selectOptions`), so Firefox fires `input`/`change` itself, and
        fires nothing when the selection did not change. Selected from the
        page they came out with `isTrusted: false`, which is [B175].
        """
        wanted = _normalize_options(options)
        # Each node is an argument of its own: an objectId inside a list is not
        # turned into a node, and an object with no criterion matches every option.
        nodes = [{"objectId": e} for e in elements or ()]

        def run(f, element, point):
            # ⛔ THE SELECT IS FOUND ONCE, AND BOTH HALVES USE IT ([B343]). An
            # element reached through its label (`text=Pick a color` on the
            # `<label for>`) is retargeted to its control, as Playwright's
            # `selectOptions` does with `follow-label`. Until [B343] the
            # injected script retargeted for its own read and the engine was
            # then handed the LABEL, which it refused: the options were
            # resolved on one element and selected on another.
            # `selectOptions` does not look: the same call asks whether the node is still in its document.
            r = _heard("selectOptions", self.inj.call(
                f, "(injected, el, o, ...nodes) => el.isConnected ? injected.selectOptions(el, [...nodes, ...o]) "
                   ": 'error:notconnected'",
                {"objectId": element}, wanted, *nodes))
            self.c.send("Page.selectOptions",
                        {"frameId": f, "objectId": element,
                         "indices": r["indices"]},
                        session=self.session, timeout=None)
            return r["values"]
        return self._retry(selector, self._on_control(run),
                           states=["visible", "stable", "enabled"],
                           timeout=timeout, frame_id=frame_id,
                           element_id=element_id, **opts)

    def dispatch_event(self, selector: str, event_type: str, detail=None, *,
                       timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
                       **opts):
        """`dispatch_event`.

        ⛔ This is the ONLY spot in the file where an event comes out NOT
        trusted, and it should be stated rather than discovered: the
        injected script builds it, so `isTrusted` is false. This is
        exactly what Playwright's API promises - it exists precisely to
        fabricate an arbitrary event - but it isn't a way to simulate a
        user: for that there is `click` and `type_text`, which go through
        the browser's own commands.
        """
        def run(f, element, point):
            return self.inj.call(
                f, "(injected, el, t, d) => injected.dispatchEvent(el, t, d)",
                {"objectId": element}, event_type, detail or {})
        return self._retry(selector, run, states=[], timeout=timeout, frame_id=frame_id,
                           needs_point=False, **opts)

    def press(self, selector: str, key: str, *, timeout: Optional[float] = 30.0,
              frame_id: Optional[str] = None,
              element_id: Optional[str] = None,
              dwell_ms: Optional[float] = None, **opts):
        """`press`: focuses and presses, with the modifiers from the name.

        No typist's pause before the key, unlike `fill` and `type`: a press is
        one key, most often sent to a field that already holds the focus
        (Enter after typing), where there is no focus for a page to answer
        and the wait between the two calls is the caller's.

        `dwell_ms` is the caller's `delay`, how long the key stays down; None
        leaves it to the session's hand, as `keyboard.press` does.
        """
        def run(f, element, point):
            _heard("focus", self.inj.call(f, "(injected, el) => injected.focusNode(el)",
                                               {"objectId": element}, own_task=True))
            self.keyboard.press(key, dwell_ms=dwell_ms)
            return key
        return self._retry(selector, run,
                           states=["visible", "stable", "enabled"],
                           timeout=timeout, frame_id=frame_id,
                           element_id=element_id, **opts)

    def type_text(self, selector: str, text: str, *, timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
                  delay: float = 0.0, element_id: Optional[str] = None,
                  **opts):
        """`type`: one key per character, WITHOUT clearing first.

        ⛔ It isn't `fill`: that one replaces the content, this one
        appends to it. Swapping them is the easiest way to end up with
        `foobar` in a field that was meant to hold `bar`.

        The typist's pause between the focus and the first key is the same
        as `fill`'s, see `_reach_field`.
        """
        def run(f, element, point):
            self._reach_field(f, element)
            self.keyboard.type(text, delay_ms=delay)
            return text
        return self._retry(selector, run,
                           states=["visible", "stable", "enabled"],
                           timeout=timeout, frame_id=frame_id,
                           element_id=element_id, **opts)

    def set_input_files(self, selector: str, files, *, timeout: Optional[float] = 30.0,
                        frame_id: Optional[str] = None,
                        element_id: Optional[str] = None, **opts):
        """`set_input_files`. The paths are ABSOLUTE and the browser
        resolves them.

        ⛔ Goes through `Page.setFileInputFiles` and not the injected
        script: a page can't construct a `FileList`, and trying would
        leave the input empty with no error.

        ⛔ `element_id` WAS MISSING, AND THAT IS WHY A FILE CHOOSER COULD NOT
        UPLOAD ANYTHING. `FileChooser.set_files()` does not go through a
        selector - it holds the input element already - so it asks the
        ElementHandle for `setInputFiles`, and without this parameter there was
        nothing for that dispatcher to call. Every other action here takes the
        handle; this one was the exception nobody had needed yet.

        ⛔ A PERSON TAKES A MOMENT TO PICK A FILE. Between the chooser opening
        and the files arriving, a hand finds the file and confirms it; files
        that land a few milliseconds after the click are a timing no person
        produces. So the files go in after two hesitations of the session's
        typing persona (act ``"file"``, one nonce per upload of the session),
        bounded by the action's deadline. It lives here, inside the standard
        `set_input_files` and so inside `FileChooser.set_files`, because the
        product adds nothing to Playwright's contract (decision D82): a caller
        that used to draw this pause through a public helper no longer needs
        one. No persona, no pause.
        """
        paused = []

        def run(f, element, point):
            # Once per upload, not once per attempt of the retry loop: a second
            # attempt is the same hand still holding the same file.
            if self.typing_persona is not None and not paused:
                from ._behaviour import plan_hesitation
                pause = plan_hesitation(self.typing_persona, "file",
                                        self.acts.next("file"), times=2) / 1000.0
                pause = running().slice(pause)
                running().give(pause)
                waiting.about_to_wait(False)
                time.sleep(pause)
                paused.append(pause)
            self.c.send("Page.setFileInputFiles",
                        {"frameId": f, "objectId": element,
                         "files": [str(p) for p in files]},
                        session=self.session, timeout=None)
            return list(files)
        return self._retry(selector, run, states=[], timeout=timeout,
                           frame_id=frame_id, element_id=element_id,
                           needs_point=False, **opts)

    def tap(self, selector: str, *, timeout: Optional[float] = 30.0, frame_id: Optional[str] = None,
            position=None, **opts):
        """`tap`. ⛔ Requires the context to have touch TURNED ON: without
        it, the event fires and the page has no `ontouchstart`, so it
        doesn't listen for it - it succeeds and does nothing. Touch is
        turned on with `Browser.setTouchOverride`, which is a
        context-level operation."""
        def run(f, element, point):
            self.c.send("Page.dispatchTapEvent",
                        {"x": point[0], "y": point[1],
                         "modifiers": self.keyboard.modifier_mask()},
                        session=self.session, timeout=None)
            return point
        return self._retry(selector, run, timeout=timeout,
                           frame_id=frame_id, position=position, **opts)

    def _approach(self, point, *, buttons: Optional[int] = None,
                  stop_short: bool = False, steps: Optional[int] = None) -> int:
        """Bring the pointer to *point* before an action.

        With `engine_approach` False the path is the client's `cursor`'s, and
        the approach ends with the one event that puts the pointer exactly
        there. (One that stays on its pixel the engine drops, as Windows does
        for a mouse that stands still.) With it True there is no client cursor, and
        without a drawn path every click would arrive as a single jump from
        wherever the pointer was - the teleport the whole motion stack exists
        to remove - so the path is drawn here.

        `stop_short` leaves the LAST event to the caller: a hover's commit is
        the move onto the point, and emitting it here as well would put two
        identical events back to back, a pair no device produces.

        `steps` above 1 is the caller's own path: that many events on a straight line, whoever draws the paths of the session (`move`).
        """
        if steps is not None and steps > 1:
            return self._line(point, steps, buttons=buttons)
        if self.engine_approach:
            return self._glide(point, buttons=buttons, stop_short=stop_short)
        sent = self.cursor.walk(point) if self.cursor is not None else 0
        if not stop_short:
            self._mouse_event("mousemove", point, buttons=buttons)
        return sent

    def _step_aside(self, f, element, point, *, force: bool = False) -> None:
        """Before a hover: when the move onto `point` would stay on the pixel of the screen of the last one, move beside it first.

        `hover()` promises that the pointer is on the element now. The engine drops a move that stays on its pixel, as Windows does for
        a mouse that stands still, so after a navigation a hover on the same point would reach no element. A person whose hand is
        already there moves it. Only hover does this: `mouse.move` onto the same point stays silent, as with a real mouse.

        With a persona (humanize) the move beside is walked, and the move back, the caller's, leaves one report of that hand later:
        no hand produces two movements at one instant. Without one the pointer jumps, as every move does then.
        """
        if self._pointer_at is None:
            return
        dx, dy = abs(self.position[0] - point[0]), abs(self.position[1] - point[1])
        # No scale times zoom is under a quarter: farther apart than this the pixels differ, and the page is not asked.
        if dx >= 4 or dy >= 4:
            return
        ratio = self.inj.evaluate(self.lifecycle.main_frame, "window.devicePixelRatio")
        # Under one device pixel apart the two may round to the same one (the offset of the window on the screen is not known here).
        if dx * ratio >= 1 or dy * ratio >= 1:
            return
        step = 2 / ratio  # two device pixels: another pixel than both the last move's and the point's
        x, y = point
        beside = ((x + step, y), (x - step, y), (x, y + step), (x, y - step))
        onto = None if force else next((p for p in beside if self.hit_target(f, element, p) == "done"), None)
        if onto is None:
            # None of them is on the element (one or two pixels of it, or nearly all covered), or `force` asked for no look: a
            # hand comes from outside, so the first one inside the viewport will do.
            onto = next(filter(self._in_view, beside), None)
        if onto is None:
            return
        if self.motion is None:
            self._mouse_event("mousemove", onto)
            return
        # The second instant is the caller's: `walk` waits for it and leaves the move back to the commit.
        self.walk([_pacing.Ev(0.0, *onto), _pacing.Ev(float(REPORT_PERIOD_MS), *point)], emit_last=False)

    def pointer_rest_ms(self) -> Optional[float]:
        """Milliseconds since the last pointer event, None before the first one or while a button is held (`presses_where_it_is`)."""
        if self._pointer_at is None or self._pointer_buttons:
            return None
        return (time.monotonic() - self._pointer_at) * 1000.0

    def glide_to(self, x: float, y: float, *, buttons: Optional[int] = None) -> int:
        """Move the pointer to (x, y) along a drawn path. For callers that
        drive the pointer directly, such as Selenium's ActionChains."""
        return self._glide((x, y), buttons=buttons)

    def _glide(self, to_point, *, buttons: Optional[int] = None,
               stop_short: bool = False) -> int:
        """Move the pointer to *to_point* along a path a hand could have drawn.

        ⛔ WHY THIS EXISTS ON THIS SIDE AT ALL. With a client cursor, every
        other pointer action is approached by it BEFORE the action is called.
        A drag cannot be served that way: the travel happens with the button
        already down, and its far end is only known after the press. Without a
        client cursor (`engine_approach`) every approach comes here too. The
        movement comes from the same generator (`_motion.CursorMotion`) and is
        delivered under the same discipline (`_pacing`) as every movement the
        client makes. Neither is reimplemented here; a second copy of either
        is the defect this replaced.

        Returns the number of events actually delivered. Falls back to a single
        event when there is no generator (`humanize=False`, or a broken
        install), which is what "no humanising" has always meant here.
        """
        def emit(x, y):
            self._mouse_event("mousemove", (x, y), buttons=buttons)

        if self.motion is None:
            if stop_short:
                return 0
            emit(to_point[0], to_point[1])
            return 1
        x0, y0 = self.position
        # ⛔ ALREADY THERE IS NOT A PATH. A path from a point to itself is the
        # start alone, `path[1:]` below is then empty, and `path[-1]` raised
        # IndexError: a drag released where it was pressed killed the action.
        # Nothing moves, so nothing is sent.
        if (x0, y0) == (to_point[0], to_point[1]):
            return 0
        # ⛔ `path[1:]`: a path INCLUDES where it starts, and the pointer is
        # already there. Sending it would report a move to the point the last
        # event already reported - two identical events in a row, which is the
        # very pair this replaced.
        # ⛔ `index=`: the generator's own count lives on this page's
        # instance and restarts with it, so the first drag of every tab drew
        # the same curve. The page's act nonce numbers it across the session.
        from ._behaviour import path_index
        # A hand that holds a button down is steadier; None is what the mouse
        # holds, as in `_mouse_event`.
        held = self.holding if buttons is None else bool(buttons)
        path = self.motion.path(x0, y0, to_point[0], to_point[1],
                                index=path_index("drag", self.acts.next("drag")),
                                held=held)[1:]
        if not path:
            if stop_short:
                return 0
            emit(to_point[0], to_point[1])
            return 1
        # ⛔ A curved path near an edge leaves the viewport on its own, and a
        # pointer event outside it is not ignored - the browser parks the cursor
        # at the origin, mid-movement. The destination is emitted unclamped: it
        # is where the movement has to end.
        # The path is drawn in as a whole; the clamp is what holds when an end of
        # it is outside, or when the size is not known.
        w, h = self._viewport()
        points = [(wp.x, wp.y) for wp in path]
        if w and h:
            from ._behaviour import keep_in_page
            points = keep_in_page([(x0, y0), *points], (w - 1.0, h - 1.0))[1:]
        # A point the clamps leave on the pixel before it is not a report: the mouse did not move.
        evs, at = [], (round(x0), round(y0))
        for wp, (x, y) in zip(path[:-1], points):
            x, y = _pacing.clamp_to_viewport(x, y, w, h)
            if (round(x), round(y)) != at:
                evs.append(_pacing.Ev(wp.t_ms, x, y))
                at = (round(x), round(y))
        if evs and (round(to_point[0]), round(to_point[1])) == at:
            evs.pop()
        evs.append(_pacing.Ev(path[-1].t_ms, to_point[0], to_point[1]))
        if self.motion_budget_s:
            evs = _pacing.fit_timeline(evs, self.motion_budget_s)
        # The arrival is the last event. A walk that leaves it to its caller waits for its instant and sends nothing there,
        # so a hover's move, which is the arrival, comes as long after the report before it as the plan says.
        return self.walk(evs, origin=(x0, y0), buttons=buttons, emit_last=not stop_short)

    def walk(self, events, *, origin: Optional[tuple] = None, buttons: Optional[int] = None,
             emit_last: bool = True, now=None, sleep=None) -> int:
        """Walk a timeline of the pointer as ONE stroke. Returns the number of events delivered.

        ⛔ A PATH IS A STROKE, WHOEVER DREW IT. `events` are the `_pacing.Ev` of a plan (a move, or a wheel notch with its
        direction, -1, 0 or 1, in `dx` and `dy`),
        each with its planned instant `t_ms` from the start of the walk. The `Pacer` holds the clock and decides which events go and
        which are dropped; each event that goes leaves at its instant carrying `stroke` and `at`, and no reply is waited for between two
        of them: a slow reply of the engine is never a pause in the path. The replies are collected when the walk ends, and the first
        failure, in order, is the call's; of a walk that is part of a gesture, what the gesture came to do says whether it failed. The
        client that draws its own cursor (the Playwright wrapper) and the approach this side draws (`_glide`) both come here; a second
        copy of this loop is the defect it replaced.

        `origin` is where the pointer is before the first event (the pacer's reach is measured from it; the position by default).
        `emit_last` False leaves the last event to the caller, as `Pacer` defines it. `buttons` rides on every move
        like on a single one. `now` and `sleep` are the pacer's clock (a test's); the real one by default."""
        evs = list(events)
        if not evs:
            return 0
        self.hand.take(self)        # before the clock of the walk starts
        # A walk inside a stroke that already runs (a gesture made of gestures) is measured from that stroke's start.
        base = self._stroke_ms()
        if self.motion is not None and not getattr(self._stroke, "_sent", None) and not any(ev.is_wheel for ev in evs):
            # ⛔ A HAND DOES NOT START ON THE ANSWER (F584): what comes before a path is a question of ours, and a move born as the
            # page answers falls in the turn the page has just ended.
            from ._behaviour import plan_start
            start = plan_start(self.session_seed, self.acts.next("start"))
            evs = [_pacing.Ev(ev.t_ms + start, ev.x, ev.y) for ev in evs]
        alone = self._stroke is None
        late = evs[-1].t_ms - _LOOK_MS
        with self._stroking() as stroke:
            def move(x, y, t_ms):
                nonlocal late
                if self._look is not None:
                    self._look(t_ms >= late)
                    late = late if t_ms < late else float("inf")
                self._mouse_event("mousemove", (x, y), buttons=buttons, at_ms=base + t_ms, paced=True, needed=alone)

            def wheel(dx, dy, t_ms):
                stroke.send("Page.dispatchWheelEvent", self._notch_params(dx, dy), base + t_ms, paced=True)
            return _pacing.drive(evs, move, emit_wheel=wheel, emit_last=emit_last, now=now, sleep=sleep,
                                 origin=self.position if origin is None else origin, timed=True)

    def drag_and_drop(self, source: str, target: str, *,
                      timeout: Optional[float] = 30.0,
                      frame_id: Optional[str] = None,
                      source_position=None, target_position=None,
                      steps: Optional[int] = None,
                      **opts):
        """`drag_and_drop`, in four beats.

        ⛔ `source_position` AND `target_position` ARE OFFSETS FROM THE TOP-LEFT of
        each end, the `position` every pointer action takes. They are read when
        each end is resolved, so a target that moved after the press is dropped on
        at the same offset in its new box. Without them both ends are the exact
        centre of the element. Either may be a callable `(frame_id, element) ->
        offset or None`, asked once the end is actionable and in view: that is how
        a client lands each end where a hand would (None is the centre).

        ⛔ THE FIRST `mousemove` AFTER THE `mousedown` IS NOT SKIPPED.
        Gecko gives birth to a drag from a movement with the button held
        down: press and release on the target, and you've made two
        clicks. And the two ends are resolved SEPARATELY, each with its
        own retry loop, because taking the second point before pressing
        the first would measure it on a page that is about to change.

        ⛔ AND THE TRAVEL IS A PATH, NOT A JUMP - which is a correctness fix as
        well as a stealth one. Measured 2026-09-16 on a page whose source was
        `draggable`: this used to emit five events in all, of which the two
        carrying the whole 480-pixel journey were IDENTICAL and 7 ms apart - a
        pair no device can produce, since a move event is born from moving. The
        second was there because one jump alone did not reliably start the drag.
        With a real path it is not needed: the drag is born at the first point
        that clears Gecko's threshold, the way it is for a hand.
        """
        if opts.get("trial"):
            # ⛔ BOTH ENDS, AND NOT ONE EVENT. A drag that only checked the
            # source would answer half the question, and the half it skipped is
            # the one that fails: a target covered by an overlay is the ordinary
            # reason a drag does not land. Resolved in order, because resolving
            # the target first would measure it on a page the press is about to
            # change - the same reason the real path resolves them separately.
            self._retry(source, lambda f, el, p: p, timeout=timeout,
                        frame_id=frame_id, position=source_position, **opts)
            self._retry(target, lambda f, el, p: p, timeout=timeout,
                        frame_id=frame_id, position=target_position, **opts)
            return None
        # Until the button goes down a drag is a click: what is out of view is brought in with the wheel. With the button held the
        # target is scrolled to as before.
        start = self._retry(source, lambda f, el, p: p, timeout=timeout,
                            frame_id=frame_id, position=source_position, gesture=True, **opts)
        # The approach is a path too: the cursor was somewhere before this call,
        # and arriving at the source in one event is the same tell as crossing
        # the page in one.
        self._glide(start)
        self._settle_before_press()
        self._mouse_event("mousedown", start, buttons=BUTTON_MASK[0],
                          click_count=1)

        def run(f, element, point):
            # `steps` above 1 is Playwright's, on the travel to the target only, as there
            if steps is not None and steps > 1:
                self._line(point, steps, buttons=BUTTON_MASK[0])
            else:
                self._glide(point, buttons=BUTTON_MASK[0])
            self._mouse_event("mouseup", point, buttons=0, click_count=1)
            return point
        try:
            return self._retry(target, run, timeout=timeout, frame_id=frame_id,
                               position=target_position, **opts)
        except BaseException:
            # ⛔ A button left down poisons EVERY subsequent action: the
            # `buttons` field of every event after would say "pressed". It is
            # written, and not waited for past the time of the drag.
            with suppress(ReplyTimeout):
                self._mouse_event("mouseup", start, buttons=0, click_count=1)
            raise

    # ── the pointer, by coordinates ─────────────────────────────────────────
    def move(self, x: float, y: float, *, steps: int = 1) -> None:
        """`mouse.move`. With `steps > 1` it interpolates, like Playwright
        does: the caller's explicit call with stock Playwright's meaning, single commands in a row, each waiting for its reply. It is
        not a human path: the humanised cursor's path goes through `walk`."""
        self._line((x, y), max(1, steps), buttons=self._pressed)

    def _line(self, to_point, steps: int, *, buttons: Optional[int] = None) -> int:
        """`steps` events evenly spaced on the straight line from the pointer to `to_point`: what Playwright's `steps` asks for."""
        x0, y0 = self.position
        x, y = to_point
        for i in range(1, steps + 1):
            self._mouse_event("mousemove", (x0 + (x - x0) * i / steps, y0 + (y - y0) * i / steps),
                              buttons=buttons)
        return steps

    @property
    def holding(self) -> bool:
        """Is a button of the mouse down? For whoever draws a stroke: a hand that holds one is steadier."""
        return bool(self._pressed)

    def mouse_down(self, *, button: int = 0, clicks: int = 1) -> None:
        pressed = self._pressed | BUTTON_MASK[button]
        self._mouse_event("mousedown", self.position, button=button,
                          buttons=pressed, click_count=clicks)
        self._pressed = pressed

    def mouse_up(self, *, button: int = 0, clicks: int = 1) -> None:
        # The release's `buttons` is what stays pressed AFTERWARD: with the
        # left and the right down, letting go of one leaves the other.
        pressed = self._pressed & ~BUTTON_MASK[button]
        self._mouse_event("mouseup", self.position, button=button,
                          buttons=pressed, click_count=clicks)
        self._pressed = pressed

    def click_at(self, x: float, y: float, *, button: int = 0,
                clicks: int = 1, delay_ms: Optional[float] = None):
        with self._stroking() if self.pointer_persona is not None else nullcontext():
            self._approach_to_press((x, y))
            self._click_at_point((x, y), button=button, clicks=clicks,
                                 delay_ms=delay_ms)

    def hand_plan(self):
        """The `plan` of `wheel` drawn with this session's own hand, for a client with no stroke generator of its own.

        None without a hand (`motion`) or when the viewport cannot be read: the notches then wait for each other. The pointer
        creeps along the curves of `motion`; the same call draws the same curves whatever the number of notches.
        """
        if self.motion is None or self.pointer_persona is None:
            return None
        bounds = self._viewport()
        if None in bounds:
            return None
        from ._behaviour import plan_scroll, steps_from_waypoints
        origin = self.position
        turn = self.acts.next("scroll")

        def plan(ticks: int, series: int):
            nonce = 2 * turn + series
            drawn = [0]

            def render(start, end, *, kind, lead_ms, bounds=bounds, target_w=None):
                drawn[0] += 1
                raw = self.motion.path(start[0], start[1], end[0], end[1], index=1_000_000 + 100 * nonce + drawn[0])
                return steps_from_waypoints(raw, kind=kind, lead_ms=lead_ms, bounds=bounds)

            return plan_scroll(self.session_seed, self.pointer_persona, origin, bounds, ticks=ticks, nonce=nonce,
                               render=render)

        return plan

    def wheel(self, dx: float, dy: float, *, plan=None, budget_s: float = 0.0,
              now=None, sleep=None, notch_floor=None) -> int:
        """`mouse.wheel`: the notches of a mouse wheel that cover (dx, dy) CSS px, from where the pointer IS. Returns how many.

        ⛔ THE ENGINE'S EVENT IS ONE NOTCH. A wheel turns in notches, one axis at a time, and what a notch is worth in pixels
        is the page's: the line of the box under the pointer. So the first notch goes out, its reply says what it is worth, and
        the rest are max(1, round(|d| / worth)) - 1. Two axes are two series, the vertical one first; (0, 0) sends nothing.

        `plan(ticks, series)` draws the hand on the mouse: the `_behaviour.Step`s of a burst of `ticks` notches (`plan_scroll`),
        the same prefix whatever `ticks` is, `series` numbering the axis. The series then keeps the plan's rhythm and its
        creeping pointer, and is pressed into `budget_s` seconds when longer (`_pacing.fit_notches`): never fewer notches.
        Without a plan (no hand) each notch waits for the reply of the one before. `now` and `sleep` are a test's clock.
        `notch_floor(i)` is the floor in ms of the wait between notch `i` and the next, for a series with its own rhythm.

        ⛔ EVERY CLIENT SCROLLS THROUGH HERE (the Playwright wrapper, the Selenium and puppeteer ones): a second copy of the
        series is the defect this replaced."""
        clock = now if now is not None else time.perf_counter
        wait = sleep if sleep is not None else time.sleep
        start = clock()
        left = abs(dx) + abs(dy)
        sent = 0
        series = [(d, turn) for d, turn in ((dy, (0, 1)), (dx, (1, 0))) if d]
        for number, (d, (x_axis, y_axis)) in enumerate(series):
            sign = 1 if d > 0 else -1
            notch = (x_axis * sign, y_axis * sign)
            if plan is None:
                count = _notches(d, self._notch(*notch))
                for _ in range(count - 1):
                    self._notch(*notch)
                sent += count
                continue
            # This axis's share of what is left of the budget; 0 means no budget.
            share = max(0.001, (budget_s - (clock() - start)) * abs(d) / left) if budget_s else 0.0
            left -= abs(d)
            began = clock()
            # The wait before the first notch is pressed as the rest will be: by the length of the burst a retail page's
            # notch would make of it, the only count there is before the reply.
            guess = plan(_notches(d, NOTCH_PX), number)
            total = _floats.exact_sum(max(0.0, s.delay_ms) for s in guess) / 1000.0
            squeeze = share / total if share and total > share else 1.0
            waiting.about_to_wait(False)
            wait(next(s for s in guess if s.kind == "wheel").delay_ms / 1000.0 * squeeze)
            count = _notches(d, self._notch(*notch))
            steps = plan(count, number)
            first = next(i for i, s in enumerate(steps) if s.kind == "wheel")
            evs, at = [], 0.0
            for s in steps[first + 1:]:
                at += max(0.0, s.delay_ms)
                if s.kind == "wheel":
                    evs.append(_pacing.Ev(at, s.x, s.y, "wheel", *notch))
                elif s.kind != "wait":
                    evs.append(_pacing.Ev(at, s.x, s.y))
            if share:
                share = max(0.001, share - (clock() - began))
            floors = None if notch_floor is None else [notch_floor(i) for i in range(count - 1)]
            self.walk(_pacing.fit_notches(evs, share, floors), now=now, sleep=sleep)
            sent += count
        return sent

    def _notch_params(self, notch_x: int, notch_y: int) -> dict:
        """One notch of the wheel where the pointer is, born a few ms before the page sees it, as the mouse is ([B301])."""
        from ._behaviour import born
        self.hand.take(self)
        return born({"x": self.position[0], "y": self.position[1],
                     "notchX": int(notch_x), "notchY": int(notch_y),
                     "modifiers": self.keyboard.modifier_mask()},
                    self.input_latency, self.acts)

    def _notch(self, notch_x: int, notch_y: int) -> int:
        """Send one notch and return what it is worth in CSS px where the pointer is (0: the page did not say)."""
        reply = self.c.send("Page.dispatchWheelEvent", self._notch_params(notch_x, notch_y),
                            session=self.session, timeout=None)
        return (reply or {}).get("pixels", 0)

    def _click_at_point(self, point, *, button: int = 0,
                        clicks: int = 1,
                        delay_ms: Optional[float] = None) -> None:
        """⛔ `clickCount` GROWS between hits: 1, then 2. It's that field
        that gives birth to `dblclick`, not the interval. And the
        release's `buttons` is zero, because it describes what stays
        pressed AFTERWARD."""
        plan = self._click_plan(clicks, delay_ms)
        # ⛔ ONE STROKE FOR THE CLICK: each press and release carries its planned instant (`at`) and none waits for the reply of the one
        # before it. The release is the press plus its dwell, the next press that plus the gap. They are written at once (or EARLY_MS
        # before the instant when it is further): the ENGINE holds each for its instant, so a client thread that wakes late cannot delay a
        # release past the press's transient user activation. Only the call itself runs to the end of the last gap.
        at = self._stroke_ms()
        with self._stroking() as stroke:
            for n in range(1, clicks + 1):
                dwell_ms, gap_ms = plan[n - 1]
                self._mouse_event("mousedown", point, button=button,
                                  buttons=self._pressed | BUTTON_MASK[button],
                                  click_count=n, at_ms=at)
                at += max(dwell_ms, 0.0)
                self._mouse_event("mouseup", point, button=button,
                                  buttons=self._pressed & ~BUTTON_MASK[button],
                                  click_count=n, at_ms=at)
                at += max(gap_ms, 0.0)
            stroke.hold_until(at)
            self.hand.ends_at(time.monotonic(), self.keyboard.modifiers)

    def _approach_to_press(self, point, *, steps: Optional[int] = None) -> int:
        """`_approach`, then the hand's pause before it presses (B271).

        ⛔ THE PAUSE BELONGS TO THE APPROACH, NOT TO THE PRESS: `_act_on_target`
        checks the target between the two, and a pause after that check would
        be a window in which the element can move under a press already
        decided ([B217])."""
        sent = self._approach(point, steps=steps)
        self._settle_before_press()
        return sent

    def _settle_before_press(self) -> None:
        """The pause between the pointer arriving and the button going down.

        ⛔ IT WAS ONE PROTOCOL ROUND TRIP (B271): measured against a person on
        Firefox 151 on Windows, the press came 8-16 ms after the last mousemove
        where a hand waits 46-1063 ms, median about 180, while the eye confirms
        the target. Every client gets here - the wrapper after its own cursor
        has walked onto the element, selenium and puppeteer after `_glide` - so
        it is drawn once, here, from the session's hand. Nothing without a
        persona, which is what turning humanising off means. `mouse.down()`
        does not come here: there the caller scripts the timing.
        """
        if self.pointer_persona is None:
            return
        from ._behaviour import plan_press_settle
        pause_ms = plan_press_settle(self.pointer_persona,
                                     nonce=self.acts.next("press-settle"))
        look = self._look or (lambda new: None)
        # ⛔ NO LOOK IS WAITED FOR: a hand presses at its instant, and a page late to answer says afterwards where the press
        # landed (`ActionMissed`). One goes as the pause starts and one 10 ms before it ends; a "no" that is in by then stops the
        # finger, and the turn starts over.
        with self._stroking() as pause:
            start = pause.elapsed_ms()
            look(True)
            pause.hold_until(start + pause_ms - 10.0)
            look(True)
            pause.hold_until(start + pause_ms)
            look(False)

    def _looks_at(self, f: str, element: str, point, force: bool):
        """The looks of the hand at its target, made before the walk so that nothing is waited for once it moves: a function that
        reads the looks whose reply is in, a "no" stops the hand, and with `new` writes one more. For an element of a frame the
        point is converted here, and each look asks again where the frame starts: a frame the page moved meanwhile is a no.
        `force` asks for no check of what is at the point, so its look is whether the element is still there: a person who
        insists still presses on it. None when the caller's point was outside it from the start: there is nothing to look at."""
        main = f == self.lifecycle.main_frame
        here = None if main else self.inj.frame_origin(f)
        x, y = point if main else self._hit_point(f, point, here)
        context, script = self.inj._script(f, timeout=None)      # the element is in hand, so its world is there already
        args = [{"objectId": script}, {"objectId": element}, {"value": float(x)}, {"value": float(y)}]
        heeds = []
        if force and self.inj.call(f, CHECK_BOX_JS, {"objectId": element}, float(x), float(y)) != "done":
            return None

        def ask():
            seen = self.inj.call_raw_async(context, CHECK_BOX_JS if force else CHECK_HIT_TARGET_JS, args, by_value=True)
            start = None if main else self.c.send_async("Page.getFrameOrigin", {"frameId": f}, session=self.session)

            def heed():
                waiting.about_to_wait(False)        # said for every wait of the core; a reply that is in is not waited for
                # The page's document has left and nothing was pressed: the loop starts over, as for a node that went. A frame's
                # document loads again under the finger and a person presses all the same: where that lands is said afterwards.
                if start is not None and start.done():
                    try:
                        at = start.wait(0)[0]
                    except ProtocolError as gone:
                        raise EvaluationError("notconnected: the frame has left (%s)" % gone) from gone
                    if at != here:
                        raise WrongHitTarget("the frame moved under the pointer")
                if not seen.done():
                    return
                try:
                    said = seen.result().get("value")
                except ContextDestroyed as gone:
                    if not main:
                        return
                    raise EvaluationError("notconnected: the document asked has left (%s)" % gone) from gone
                except ProtocolError as refused:
                    if NODE_UNKNOWN not in str(refused):
                        raise
                    raise EvaluationError("notconnected: the element has left (%s)" % refused) from refused
                if said != "done":
                    raise WrongHitTarget(said)
            return heed

        def look(new: bool) -> None:
            for heed in heeds:
                heed()
            if new:
                heeds.append(ask())
        return look

    def _click_plan(self, clicks: int, delay_ms: Optional[float] = None,
                    held_ms: Optional[float] = None):
        """How long each press lasts and how long until the next one.

        ⛔ A PRESS WITH NO DURATION IS A PRESS NO HAND MADE. `mousedown` and
        `mouseup` used to leave together, so what a page measured as the hold
        was one protocol round trip, and the two presses of a double click had
        nothing between them either - delivered as a `dblclick` regardless,
        because that event is born from `clickCount` and not from the interval,
        so a page saw a double click no operating system would have accepted.

        ⛔ `delay_ms` IS THE CALLER'S OVERRIDE and Playwright documents it in
        milliseconds - the wait between `mousedown` and `mouseup`. It used to
        be dropped here, so the only rhythm available was none.
        Between two clicks it is the wait from the release to the next press
        too, as in Playwright's `mouse.click` (input.ts): down, wait, up, wait,
        down, wait, up, with nothing after the last release.

        `held_ms` is how long the first press was already held (`plan_click`).
        """
        if delay_ms:
            held = float(delay_ms)
            return [(held, held)] * (clicks - 1) + [(held, 0.0)]
        if self.pointer_persona is None:
            return [(0.0, 0.0)] * clicks
        from ._behaviour import plan_click
        return plan_click(self.pointer_persona, clicks,
                          nonce=self.acts.next("click"), held_ms=held_ms)

    def fill(self, selector: str, text: str, *, timeout: Optional[float] = 30.0,
             frame_id: Optional[str] = None,
             element_id: Optional[str] = None, **opts):
        """Writes into a field.

        ⛔ It doesn't just write `element.value = ...`: a site listening
        for `input`/`change` would see nothing. The injected script says
        what's needed - `needsinput` if the text has to be typed, or
        `{"setUserInput": value}` for a control a user sets by picking
        (date, color, range...). That value is committed by the ENGINE
        through Firefox's own user path (`Page.setUserInput`), so Firefox
        fires the events with the shape a user's pick gets; built here or in
        the page they came out untrusted ([B175]) or with the wrong shape.

        ⛔ AND THE FIRST KEY DOES NOT FOLLOW THE FOCUS IN THE SAME BREATH:
        `_reach_field` stands between them, before the injected script
        selects what the field holds, so what gets selected and replaced is
        what the page left there once it had answered the focus. A picked
        value waits the same: the person who focuses a date field does not
        commit a date in the same millisecond either.
        """
        def run(f, element, point):
            self._reach_field(f, element)
            result = _heard("fill", self.inj.call(
                f, "(injected, el, v) => injected.fill(el, v)",
                {"objectId": element}, text, own_task=True))
            if isinstance(result, dict) and "setUserInput" in result:
                self.c.send("Page.setUserInput",
                            {"frameId": f, "objectId": element,
                             "value": result["setUserInput"]},
                            session=self.session, timeout=None)
            elif result == "needsinput":
                if text:
                    self._type(text)
                else:
                    # ⛔ Clearing is a keystroke, as in Playwright: the
                    # injected script only SELECTED the text, so `Delete`
                    # is what empties it, and the page gets the `InputEvent`
                    # a user's Delete gives (`deleteContentForward`). This
                    # used to request bare `input`/`change` instead: the
                    # text stayed in the field, a contenteditable heard a
                    # `change` no user can produce, and inside a shadow root
                    # firefox-34 refused the request (NS_ERROR_UNEXPECTED).
                    self.keyboard.press("Delete")
            return result
        return self._retry(selector, self._on_control(run), element_id=element_id,
                           states=["visible", "stable", "enabled",
                                   "editable"],
                           timeout=timeout, frame_id=frame_id, **opts)

    #: What a field holds, for telling whether the page is still changing it.
    #: `textContent` rather than `innerText` for editable content: the question
    #: is only "did it change", and `innerText` would make the page lay itself
    #: out for an answer `textContent` gives without.
    _FIELD_TEXT_JS = (
        "(injected, el) => {"
        "  if (!el.isConnected) return 'error:notconnected';"
        "  const e = injected.retarget(el, 'follow-label') || el;"
        "  const n = e.nodeName.toLowerCase();"
        "  return (n === 'input' || n === 'textarea') ? e.value : e.textContent; }")

    def _reach_field(self, f, element) -> None:
        """Focus a field, then wait the time a person takes before the first
        key, and longer while the field visibly changes.

        ⛔ A PERSON DOES NOT TYPE THE INSTANT A FIELD HAS THE FOCUS, AND PAGES
        COUNT ON IT. `fill` and `type` focused and pressed the first key in
        the same breath, a few milliseconds apart, which no hand does - and a
        page that answers the focus a moment later (a store writing its stored
        answer back, a formatter, a field loading its suggestions) then wrote
        over what was already arriving. Measured by the MCP server on a real
        form: "30" gone a second after it was typed, an email keeping only its
        last letters. The server inserted a pause of its own in front of
        `fill`, importing private names of this package to draw it; the pause
        belongs to the action that types, and to every caller of it.

        The pause is one hesitation of the session's typing persona
        (`_behaviour.plan_hesitation`, act ``"field"``, one nonce per field
        of the session, from `self.acts`),
        and it starts again from every change the field shows, so a page still
        answering the focus finishes before the first key. Bounded by the
        action's time: a field that never stops changing is typed into
        when the time the caller gave the action is up, not waited on forever.
        The pause is the hand's and takes none of it (`Deadline.give`): what
        types the text still has its answers to hear.

        ⛔ NOTHING THE PAGE CAN SEE IS ADDED, ONLY TIME. The field is read in
        the utility world, through the engine's own accessors, so a page that
        wrapped `value` in its own world is not called, and a read fires no
        event. What the page does not SHOW - a timer about to fire - cannot be
        waited for by anybody.

        A field the page takes the focus from DURING the pause is given it back,
        once, as by a person who sees it is no longer active. One that had
        already lost it at the first reading, in its own `focus`, is not.

        No persona, no pause: humanising off keeps meaning no rhythm. And a
        caller who passed `delay=` chose the interval between keys, not this.
        """
        def text():
            got = self.inj.call(f, self._FIELD_TEXT_JS, {"objectId": element})
            if got == "error:notconnected":
                # Nothing has been typed yet, so starting over is free: the
                # retry loop finds the field the page put in its place.
                raise EvaluationError("field: error:notconnected")
            return got

        _heard("focus", self.inj.call(f, "(injected, el) => injected.focusNode(el)",
                                           {"objectId": element}, own_task=True))
        if self.typing_persona is None:
            return
        from ._behaviour import plan_hesitation
        pause = plan_hesitation(self.typing_persona, "field",
                                self.acts.next("field")) / 1000.0
        deadline = Deadline(running().left())
        running().give(pause)
        held = text()
        had = self.inj.call(f, "(injected, el) => el.getRootNode().activeElement === el", {"objectId": element})
        still_since = time.monotonic()
        while True:
            left = deadline.until(still_since + pause)
            if left <= 0:
                break
            # Read eight times per pause, so a change is seen within an eighth
            # of it and the restarted pause is never late by more than that.
            waiting.about_to_wait(False)
            time.sleep(min(left, pause / 8))
            seen = text()
            if seen != held:
                held, still_since = seen, time.monotonic()
        if had:
            _heard("focus", self.inj.call(f, "(injected, el) => el.getRootNode().activeElement === el || injected.focusNode(el)",
                                          {"objectId": element}, own_task=True))

    # ── the tools ───────────────────────────────────────────────────────────
    def _stroke_ms(self) -> float:
        """Where the stroke that runs is now, for a gesture that joins it; 0 when none runs and the gesture starts its own."""
        return 0.0 if self._stroke is None else self._stroke.elapsed_ms()

    def _stroking(self):
        """The stroke the next events go out in: the one running, or a new one that ends with the block."""
        return Stroke.within(self, self.c, self.session, now=lambda: time.monotonic(), wait=lambda s: time.sleep(s))

    def _mouse_event(self, event_type: str, point, *, button: int = 0,
                     buttons: Optional[int] = None, click_count: Optional[int] = None,
                     at_ms: Optional[float] = None, paced: bool = False, needed: bool = True):
        self.hand.take(self, release=event_type == "mouseup")
        if buttons is None:
            buttons = self._pressed
        p = {"type": event_type, "x": point[0], "y": point[1],
             "button": button, "buttons": buttons,
             # The modifiers come from the KEYBOARD, the one record of
             # which keys are down: an action that asks for some presses
             # them (`_holding_keys`).
             "modifiers": self.keyboard.modifier_mask()}
        if click_count is not None:
            p["clickCount"] = click_count
        # ⛔ When this returns, the page has HANDLED the event - its listeners
        # ran, its hit test used the layout of that moment - so whatever this
        # client sends next is behind it. The engine guarantees it since
        # firefox-39; before, a press could be hit-tested after a scroll sent
        # later on another channel, and a drag never started. [B230]
        if self._landing_target is not None:
            frame_id, element = self._landing_target
            p["landsOn"] = {"frameId": frame_id, "objectId": element}
        # Born a few ms before the page sees it, as a system's event is
        # (`InputLatency`, [B299]); the engine keeps the births in order.
        from ._behaviour import born
        born(p, self.input_latency, self.acts)
        if self._stroke is not None and at_ms is None:
            at_ms = self._stroke.elapsed_ms()
        # When it reaches the page: an event of a stroke is written before its instant.
        self._pointer_at = time.monotonic() if self._stroke is None else self._stroke.t0 + at_ms / 1000.0
        self._pointer_buttons = buttons
        if self._stroke is not None:
            # In a stroke the event carries `at_ms` (its planned instant, from the start of the stroke; now when none is given), which
            # the engine holds it for, and its reply is read when the stroke ends: the landing is kept then, before the commit that sent
            # it returns. A `paced` event (a walk's) was already waited for by the pacer.
            # The engine drops a move that stays on the pixel of the one before, and says nothing of it: nothing was heard there.
            still = event_type == "mousemove" and all(abs(new - old) < 1 for new, old in zip(point, self.position))

            def kept(answer, landings=self._landings if self._landing_target is not None else {}):
                verdict = _verdict(answer or {})
                if verdict or not still:
                    landings.setdefault(event_type, []).append(verdict)
            self._stroke.send("Page.dispatchMouseEvent", p, at_ms, paced=paced, on_result=kept, needed=needed)
            self.position = (point[0], point[1])
            return
        # No bound of its own: the engine answers once the page has handled
        # the event, and bounds that wait itself (`_awaitInputHandled`, 5 s).
        answer = self.c.send("Page.dispatchMouseEvent", p,
                             session=self.session, timeout=None) or {}
        if self._landing_target is not None:
            # None when a dialog the event opened ended the engine's wait.
            self._landings.setdefault(event_type, []).append(_verdict(answer))
        self.position = (point[0], point[1])

    def _type(self, text: str, delay_ms: Optional[float] = None):
        """Character-by-character typing, with the session's rhythm, or
        `delay_ms` between keys when the caller gives one.

        ⛔ It's a handoff to the keyboard, and the reason it isn't written
        here anymore is a measured defect: this function used to send
        `code: ""` and `keyCode: 0` for EVERY character. The event still
        fires, the text shows up in the field, the action succeeds and
        the tests pass - while the page reads an empty `event.code` on a
        key that every real Firefox names. The real layout lives in
        `keylayout.py`, generated from the bundle.

        ⛔ And a character the US layout doesn't have (an ideogram, an emoji)
        is not TYPED: `Keyboard.type` inserts it in its place and presses the
        keys around it. Until 44.39.0 the keyboard refused the whole text and
        this function inserted ALL of it, so "café" went in without a single
        key event.
        """
        if delay_ms is None:
            self.keyboard.type(text)
        else:
            self.keyboard.type(text, delay_ms=delay_ms)


#: Every public call that acts on the page or waits for it. One inside another is the outer gesture.
for _name in ("wait_for_selector", "hover", "click", "dblclick", "check", "uncheck", "focus", "blur", "select_text",
              "select_option", "dispatch_event", "press", "type_text", "set_input_files", "tap", "fill", "drag_and_drop", "into_view", "wait_for_state", "_retry",
              "glide_to", "walk", "move", "mouse_down", "mouse_up", "click_at", "wheel", "_approach_to_press", "_click_at_point"):
    setattr(Actions, _name, _as_one_gesture(getattr(Actions, _name)))
