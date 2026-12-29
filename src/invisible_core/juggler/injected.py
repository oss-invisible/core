"""The injected script, called from Python.

⛔ THIS MODULE REIMPLEMENTS NOTHING, and the reason is that it could not:
selector engines and actionability work on the DOM, and Python is not in
the page. JavaScript stays JavaScript; this file only handles loading it
into the right world and calling it.

THE THREE WORLDS, which are the reason for this entire file.

- The UTILITY world sees the DOM **through an Xray**: inside it
  `addEventListener`, `textContent` and `querySelector` are the NATIVE ones,
  not the ones the site may have replaced, and nothing the site added exists.
  Everything this package does on its own account runs there: selectors,
  actionability, reads. On 2026-08-27 two spots that used the wrong world
  produced 13 listeners plus one `textContent` read for every
  `bounding_box()`: see `31-client-fork.md` §3.9 and §3.10.
- The CALLER's world is where the caller's own code runs (`page.evaluate`,
  `execute_script`, `waitForFunction`, `set_content`) [B322]. It has the
  page's principal and sees the page through HYBRID Xrays: a name the
  standard defines is the native one, every other name is the page's. So
  `window.__NEXT_DATA__`, `el.__vue__` and the page's functions answer as
  the page defined them, while `document.querySelector` is the native method
  even when the page wrapped it to count who calls it. Until firefox-49 this
  code ran in the page's own realm, and a Cloudflare challenge that wraps
  `querySelector` refused the clearance of a session whose evaluate had
  looked up its token field, 11 pairs out of 11.
- The MAIN world is the page's own realm. Nothing of this package runs there:
  only what the page must see, the callers' init scripts and bindings.

**Rule: this file works in the utility world, and in the caller's world only
for the caller's code.**

HOW THEY ARE CREATED. A world is made when it is first needed:
`Runtime.ensureExecutionContext` names the frame, the world and its kind
('caller' for the caller's, the utility one by default), and Juggler answers
with the context it has or makes one, announced with
`Runtime.executionContextCreated`, whose `auxData.name` carries the name
(`_world`). A document where nothing was asked has neither.
⛔ The names are not the upstream ones: our fork renamed the utility world's
because it used to travel on the page's window (`31-client-fork.md` §3.5).
Changing one here without changing it there breaks the hookup silently.
"""
from __future__ import annotations

import contextlib
import json
import pathlib
import threading
from collections import OrderedDict
from typing import Any, Callable, Optional

from . import waiting
from .connection import TARGET_GONE, PendingReply, ProtocolError, ReplyTimeout, TargetClosedError
from .deadline import Deadline
from .protocol import COMMANDS

# The parameters the engine of this package's mirror declares for a call. An engine refuses a
# parameter it does not declare, so `inATaskOfItsOwn` is sent only when it is one of these.
_CALL_FIELDS = COMMANDS["Runtime.callFunction"]["params"]["fields"]

#: ⛔ Must stay equal to the driver's `UTILITY_WORLD_NAME` and to the name
#: that `31-client-fork.md` §3.5 declares. This is not a cosmetic detail:
#: it is the key that identifies the right context in
#: `executionContextCreated`.
UTILITY_WORLD = "__ctx_aux__"

#: The caller's world [B322], asked for with `worldKind: 'caller'` (Juggler's
#: `content/FrameTree.js`, `_createGlobal`). Needs firefox-49.
CALLER_WORLD = "__ctx_caller__"

#: The refusals of an ask for a world that say the frame is between two documents (Juggler's `ContentMux.js` and
#: `PageAgent.js`): what ends the wait is then the frame's detach or the announcement of its next document.
_FRAME_BETWEEN_DOCUMENTS = ("Failed to find frame with id", "unknown, retry")


def init_script_list(sources) -> list:
    """The whole list `Browser.setInitScripts` and `Page.setInitScripts` take, which the command replaces: the caller's
    scripts in the order they were added."""
    return [{"script": source} for source in sources]

_SOURCE = pathlib.Path(__file__).with_name("injected.js")


class EvaluationError(RuntimeError):
    """The JavaScript raised. Carries the PAGE's text and stack."""


class FrameDetached(RuntimeError):
    """The frame a command was aimed at left the page: its iframe element was removed, or its process ended.

    The text is Playwright's own, "Frame was detached", and so is the way it ends a call: at once. A frame that
    left has no next world, so a wait for one can only run out its bound; this ends it at the detach instead.

    ⛔ NOT A `ContextDestroyed`, AND THAT IS THE POINT. `ContextDestroyed` says the frame's world went and the
    frame's NEXT world is worth waiting for (`in_current_world` asks again); a detached frame has none, so this one
    is final and nothing asks again."""


#: How many detached frame ids are remembered. A frame id is unique for the life of the page, so the set only
#: has to hold the ids a call can still be aimed at; the oldest go first.
_GONE_LIMIT = 4096


class WorldNotBorn(TimeoutError):
    """The frame's world was not born in the time the command had for it. An action and a wait report it as their own
    timeout, naming the selector; a caller of anything else is given it as it is."""


class ContextDestroyed(RuntimeError):
    """The execution context a command was aimed at went away before the
    command answered: the frame navigated, or its document was replaced.

    ⛔ NOT AN `EvaluationError`, which says the page's JavaScript raised, and
    the clients translate the two differently: a selector query that raised is
    an invalid selector to Selenium and Puppeteer, a vanished world is a stale
    element or a navigation.

    ⛔ AND IT DOES NOT SAY WHETHER THE COMMAND RAN. The engine answers it in
    two shapes. `Failed to find execution context with id` is its check before
    running anything (`Runtime.js`, `findExecutionContext`), but that is ALSO
    the answer to a command that ran: Juggler's channel sends every message
    still waiting for its answer again to the document that replaces the one it
    went to (`SimpleChannel._markAsReady`), and the new document refuses an id
    it does not have. Measured on firefox-41: a call waiting on a promise when
    its page navigated came back that way after 1.03 s. `Execution context was
    destroyed!` is the other shape, a call waiting on a promise whose context
    the engine destroyed under it (`Runtime.destroyExecutionContext`). Until
    41.38.0 this docstring said a refused command never ran, and the clients
    sent the caller's own code again on that word: a script that awaited across
    a navigation ran twice ([B285]). Every original answers both shapes the
    same way and none sends the code again: Playwright raises "Execution context
    was destroyed, most likely because of a navigation", pyppeteer raises
    `NetworkError`, Marionette returns null for `executeScript`.

    The text is Playwright's, and so is the reason for a type: until 41.36.0
    this arrived as the engine's raw text, which nothing above recognised, and a
    read right after a `goto` on a page that replaces itself failed with it (5
    in 5 on a local page that calls `location.replace` from its `<head>`).
    """


#: The engine's two answers for a context that went away under a command: the
#: refusal of an id it does not have, and the rejection of a call that was
#: waiting on a promise when its context was destroyed.
_CONTEXT_GONE = ("Failed to find execution context with id",
                 "Execution context was destroyed!")

#: The check of a point against an element, and the same check in a frame below the top: there the point is still the
#: MAIN frame's and `origin` is the answer of `Page.getFrameOrigin`, added by the engine (`originOf`). The arithmetic is
#: `Actions._hit_point`'s.
_HIT_TARGET = "(injected, el, x, y) => injected.checkHitTarget(el, {x, y})"
_HIT_TARGET_IN_FRAME = (
    "(injected, el, x, y, origin) => {"
    " let dx = x - origin.x, dy = y - origin.y;"
    " const {ex, ey} = origin;"
    " if (ex && ey) {"
    "   const det = ex.x * ey.y - ey.x * ex.y;"
    "   if (Math.abs(det) >= 1e-9)"
    "     [dx, dy] = [(dx * ey.y - dy * ey.x) / det, (ex.x * dy - ex.y * dx) / det];"
    " }"
    " return injected.checkHitTarget(el, {x: dx, y: dy}); }")

#: Playwright's text for a scope that left the document (`throwElementIsNotAttached`
#: and `waitForSelector`'s own check in the driver bundle).
NOT_ATTACHED = "Element is not attached to the DOM"

#: What every call that looks inside a root runs first: the root is judged
#: before anything is resolved against it, on every turn, in the same command
#: as the read, so no navigation or removal can fall between the two.
_ROOT_CHECK = (" if (!root.isConnected) throw new Error(%s);" % json.dumps(NOT_ATTACHED))


@contextlib.contextmanager
def _root_not_attached():
    """The page's throw for a root that is not connected, as the bare
    Playwright text: the engine's `exceptionDetails` carries the page's own
    prefix and stack, and nothing of that is the caller's to read."""
    try:
        yield
    except EvaluationError as failure:
        if NOT_ATTACHED in str(failure):
            raise EvaluationError(NOT_ATTACHED) from None
        raise


def js_truthy(remote: dict) -> bool:
    """JavaScript's ToBoolean of a value the engine returned BY REFERENCE.

    A poll asks whether the caller's predicate is truthy, and the answer has to
    be the page's: `wait_for_function(() => document.querySelector('#x'))`
    ends when the element exists. Judged on the value serialized to Python it
    never ended, because a node does not serialize to anything truthy ([B323]),
    and NaN came back as a float Python calls true. The engine's RemoteObject
    (`juggler/content/Runtime.js` `_createRemoteObject`) is a finite shape:

      - an object or a symbol carries `objectId`, and every object is truthy
        except `document.all`, whose `typeof` (the `type` field) is
        'undefined';
      - NaN, -0, Infinity and -Infinity travel as `unserializableValue`, and
        only the two infinities are truthy;
      - everything else is `value` (absent for undefined), where booleans,
        finite numbers and strings are truthy exactly as in Python.
    """
    if "objectId" in remote:
        return remote.get("type") != "undefined"
    if "unserializableValue" in remote:
        return remote["unserializableValue"] in ("Infinity", "-Infinity")
    return bool(remote.get("value"))


#: The element reads, each a function of `(injected, el, ...args)`, in ONE
#: table: a read on a handle (`read`) and a read on a selector (`read_match`)
#: run the same text, so the two cannot drift.
#:
#: ⛔ Every read goes through the UTILITY world, hence through the Xray. The
#: same lines run in the page's own world would be accountable to a site that
#: wrapped the accessor, the defect measured in §3.9 and §3.10 of
#: `31-client-fork.md`.
_READS = {
    "textContent": "(injected, el) => el.textContent || ''",
    # ⛔ `innerText` is a property of HTMLElement only: on an SVG or MathML
    # element it is `undefined`, which reached the caller as a silent nothing.
    # Refused as the server of Playwright refuses it (`server/frames.ts`).
    "innerText": (
        "(injected, el) => {"
        "  if (el.namespaceURI !== 'http://www.w3.org/1999/xhtml')"
        "    throw injected.createStacklessError('Node is not an HTMLElement');"
        "  return el.innerText; }"),
    "innerHTML": "(injected, el) => el.innerHTML",
    # ⛔ Only valid on input, textarea and select: on a div it would silently
    # return `undefined`, so it REFUSES instead.
    "inputValue": (
        "(injected, el) => {"
        "  const e = injected.retarget(el, 'follow-label');"
        "  const n = e && e.nodeName.toLowerCase();"
        "  if (n !== 'input' && n !== 'textarea' && n !== 'select')"
        "    throw new Error('Node is not an <input>, <textarea> or <select> element');"
        "  return e.value; }"),
    # ⛔ An ABSENT attribute must come back as `None`, not as the empty string:
    # an empty value and an absence are two different things.
    "attribute": "(injected, el, n) => el.getAttribute(n)",
    "state": "(injected, el, s) => injected.elementState(el, s)",
    # ⛔ In the utility world like every other read, which matters more here
    # than anywhere: it walks the whole subtree and reads a role, a name and
    # a description off every node.
    "ariaSnapshot": "(injected, el, o) => injected.ariaSnapshot(el, o)",
}

#: The same reads on EVERY match (`read_all`), where they differ from the read
#: of one: `allInnerTexts` of Playwright is `e.innerText` mapped over the
#: matches by its client, so a match that has none answers None and is not an
#: error.
_READS_OF_EVERY_MATCH = {**_READS, "innerText": "(injected, el) => el.innerText"}


class PendingRemote:
    """A command aimed at one execution context, written and not yet answered."""

    __slots__ = ("_injected", "_reply", "_context")

    def __init__(self, injected: "InjectedScript", reply: Any, context: str) -> None:
        self._injected = injected
        self._reply = reply
        self._context = context

    def add_done_callback(self, fn, timeout: Optional[float] = None) -> None:
        """`PendingReply.add_done_callback`, with ``fn(self)``: on the reader thread, never blocking."""
        self._reply.add_done_callback(lambda _: fn(self), timeout)

    def closed(self) -> bool:
        """`PendingReply.closed`."""
        return self._reply.closed()

    def result(self) -> dict:
        """The RemoteObject, raising what `call_raw` raises. Only once the callback has been called: it does not wait."""
        if not self._reply.done():
            raise RuntimeError("%s: no reply yet" % self._reply.method)
        try:
            response = self._reply.wait(0)[0]
        except ReplyTimeout:
            raise
        except ProtocolError as exc:
            gone = self._injected._context_gone(exc, self._reply.method, self._context)
            if gone is None:
                raise
            raise gone from exc
        return self._injected._result(response)


class _Ask:
    """One `Runtime.ensureExecutionContext` this sent: how many documents of the frame had been announced then, and the
    reply once it is in. Both under `_contexts_changed`."""

    __slots__ = ("documents", "reply")

    def __init__(self, documents: int) -> None:
        self.documents: Optional[int] = documents       # None once it could not be sent
        self.reply: Optional[PendingReply] = None

    def covers(self, documents: int) -> bool:
        """Whether it still stands for a wait that sees `documents`. An ask sent before the first document was announced
        stands for that first one too while it has no reply."""
        return self.documents == documents or (self.documents == 0 and self.reply is None)


class InjectedScript:
    """One `InjectedScript` per frame, in the utility world."""

    #: The page is gone (`detach`, or the engine's `Browser.detachedFromTarget`): no world is coming, in any frame,
    #: and every wait for one ends. Set once, under `_contexts_changed`.
    _page_gone = False

    def __init__(self, connection, session: str):
        self.c = connection
        self.session = session
        #: (frameId, worldName) -> executionContextId
        self.contexts: dict = {}
        #: ⛔ THE ONE GUARD of `contexts`, `_handle` and `_gone`: the reader
        #: thread writes them as the engine speaks while the threads that run
        #: commands read them and drop what died. Every write and every walk is
        #: made under it, and nothing that waits on the engine is: the reader
        #: would stop behind it, and the reply would never be read.
        #:
        #: Notified when a context is born: a wait for a frame's world sleeps
        #: on it until the event that makes the world, not in turns.
        self._contexts_changed = threading.Condition()
        #: The frames the engine said are detached (`Page.frameDetached`), oldest first, until announced again.
        #: Guarded by `_contexts_changed`, which a detach notifies: a wait for a world of a frame that left ends
        #: on it (`_world`).
        self._gone: "OrderedDict[str, None]" = OrderedDict()
        #: frameId -> how many documents of the frame the engine has announced (the creation of its main world). A wait
        #: for a world asks again when it changes: a world made on request is not made in the next document. Under
        #: `_contexts_changed`.
        self._documents: dict = {}
        #: (frameId, worldName) -> the ask of that world that stands (`_Ask`): one for a document of the frame, however
        #: many waits there are for it. It goes when the world is born, when the frame leaves, and when its reply is
        #: nothing to give a later wait (`_stands`). Under `_contexts_changed`.
        self._asked: dict = {}
        #: frameId -> (executionContextId it was built in, objectId)
        #:
        #: ⛔ THE CONTEXT IS PART OF THE KEY, AND IT IS NOT BOOKKEEPING: it is
        #: what makes a stale handle impossible to use instead of merely
        #: unlikely. An objectId means nothing on its own - the engine looks it
        #: up in the worlds the frame has NOW - so a handle is only the handle
        #: for as long as the world it was minted in is still the frame's
        #: utility world. Storing the pair lets `handle()` ask that question
        #: directly; storing the objectId alone left it to be inferred from the
        #: destruction events arriving complete and in order, and they do not.
        #:
        #: Measured 2026-09-16 on a back forward cache restore: the engine
        #: destroyed contexts id-16 and id-17, which this client had never been
        #: told about - it believed the frame's worlds were id-14 and id-15 -
        #: so no entry matched, nothing was dropped, and the next locator sent
        #: an objectId minted in id-15 to a frame whose worlds were now id-20
        #: and id-21. `Cannot find object with id`, while `evaluate()` kept
        #: working because it resolves the context afresh every time.
        #:
        #: ⛔ THE QUESTION IS ONLY AS GOOD AS THE IDS, and they have to name
        #: one world for the whole session. Until firefox-53 the engine counted
        #: them per content process, so a page that moved to another process
        #: got its worlds named as the old ones, in the same order: the cached
        #: id-8 matched the new id-8 and the old script (id-10) was sent to it
        #: for good (measured 2026-10-24 on a page served with
        #: Cross-Origin-Opener-Policy and Cross-Origin-Embedder-Policy). The
        #: engine now draws them unique per session (juggler Runtime.js
        #: `generateId`), which is what makes this comparison an answer.
        self._handle: dict = {}
        #: The attribute `get_by_test_id` reads, which the InjectedScript names in
        #: the selectors it prints (`set_test_id_attribute`). Under `_contexts_changed`.
        self._test_id_attribute = "data-testid"
        #: The caller's own init scripts, in the order they were added. Kept
        #: here because this object is the one that owns the engine's init
        #: script list - see `_push_scripts`.
        self._init_scripts: list = []
        #: Held while the list changes AND while it is sent: the command
        #: replaces the engine's list, so two changes sent in the other order
        #: would leave the engine with the first one's list.
        self._scripts_lock = threading.Lock()
        # ⛔ Registered on the connection's list, never chained onto whoever
        # was there before: see the note in `Connection._listeners`.
        connection.add_listener(self._route)

    def _route(self, method: str, params: dict,
               event_session: Optional[str]) -> None:
        if event_session == self.session:
            self._on_event(method, params)
        elif method == "Browser.detachedFromTarget" and params.get("sessionId") == self.session:
            self._on_page_gone()

    def detach(self) -> None:
        """Stop listening. Called when the page this belongs to goes away: nothing will wake a wait after this."""
        self.c.remove_listener(self._route)
        self._on_page_gone()

    def _on_page_gone(self) -> None:
        with self._contexts_changed:
            self._page_gone = True
            self._contexts_changed.notify_all()

    def _on_frame_detached(self, frame_id: Optional[str]) -> None:
        """The frame left: what this holds of it goes, and every wait for one of its worlds ends."""
        if frame_id is None:
            return
        with self._contexts_changed:
            self._gone[frame_id] = None
            self._gone.move_to_end(frame_id)
            while len(self._gone) > _GONE_LIMIT:
                self._gone.popitem(last=False)
            for key in [k for k in self.contexts if k[0] == frame_id]:
                self.contexts.pop(key, None)
            for key in [k for k in self._asked if k[0] == frame_id]:
                self._asked.pop(key, None)
            self._handle.pop(frame_id, None)
            self._documents.pop(frame_id, None)
            self._contexts_changed.notify_all()

    def _on_event(self, method: str, p: dict) -> None:
        if method == "Runtime.executionContextCreated":
            aux = p.get("auxData") or {}
            frame_id, name = aux.get("frameId"), aux.get("name") or ""
            with self._contexts_changed:
                if not name:
                    self._documents[frame_id] = self._documents.get(frame_id, 0) + 1
                    # ⛔ The main world is the first of a document (`_onGlobalObjectCleared` in Juggler's FrameTree.js),
                    # so what is held of the frame by now is of a document it left. Nothing else says so in time: a
                    # frame that changes process has the end of the old worlds said by another process than the new
                    # ones, later or never, and a world made on request is not announced again to replace its entry.
                    # The caller's code is sent once, so a dead id here is the caller's error.
                    for key in [k for k in self.contexts if k[0] == frame_id]:
                        self.contexts.pop(key, None)
                self.contexts[(frame_id, name)] = p["executionContextId"]
                self._asked.pop((frame_id, name), None)
                self._contexts_changed.notify_all()
        elif method == "Page.frameAttached":
            # The same id announced again (the iframe of a crashed process navigates anew) is a frame again.
            with self._contexts_changed:
                self._gone.pop(p.get("frameId"), None)
        elif method == "Page.frameDetached":
            self._on_frame_detached(p.get("frameId"))
        elif method == "Runtime.executionContextDestroyed":
            dead = p["executionContextId"]
            with self._contexts_changed:
                for k in [k for k, v in self.contexts.items() if v == dead]:
                    self.contexts.pop(k, None)
            # ⛔ NOTHING IS DISCARDED HERE ANY MORE, and that is the fix rather
            # than an omission. This used to drop a frame's handle when the
            # frame's utility world had just left `contexts`, which is right
            # only while every destruction is announced with an id this client
            # already knows. On a back forward cache restore it is not: the
            # engine destroys the worlds of the document it is leaving, and
            # those can be worlds this client was never told were created, so
            # no entry matched and the handle survived its world.
            #
            # `handle()` now asks the question directly instead, which cannot
            # be wrong: a handle is usable exactly while the context it was
            # minted in is still the frame's utility context. Whether an event
            # arrived stops mattering.
        elif method == "Runtime.executionContextsCleared":
            # Every world of the page is gone; the ones it still has are
            # announced again right after (`_reportExecutionContexts` in
            # PageAgent.js: "after the client drops the ones it held"). Sent
            # when the page moves to another content process and when a
            # document comes back from the back forward cache. Not handled
            # until firefox-53, so the dead ids stayed here until a creation
            # overwrote them and the worlds of frames that did not come back
            # stayed for good.
            with self._contexts_changed:
                self.contexts.clear()

    # ── the world ───────────────────────────────────────────────────────────
    def _push_scripts(self) -> PendingReply:
        """Write the WHOLE list, because the command replaces it; the caller waits for the reply with `_scripts_lock` free.

        ⛔ ONE PLACE OWNS THIS LIST. `Page.setInitScripts` takes the complete
        set and replaces whatever was there, so a second caller that sends only
        its own script deletes the others.

        Called under `_scripts_lock`: the writes leave in the order of the changes of the list.
        """
        return self.c.send_async("Page.setInitScripts", {"scripts": init_script_list(self._init_scripts)},
                                 session=self.session)

    def add_init_script(self, source: str) -> None:
        """A script the caller wants run before anything on every document.

        ⛔ APPENDED, never replacing. Playwright's `add_init_script` is
        cumulative by contract - callers add a stub, then another - and the
        engine's command is not, so the accumulation has to live here.

        ⛔ IN THE MAIN WORLD, with no `worldName`. The point of a caller's
        init script is to be seen BY THE PAGE; putting it in the utility world
        would run it behind the Xray, where the page cannot see anything it
        defines, and the call would succeed while doing nothing observable.
        """
        with self._scripts_lock:
            self._init_scripts.append(source)
            pushed = self._push_scripts()
        pushed.wait(30.0)

    def remove_init_script(self, source: str) -> None:
        """Undo one. Removes ONE occurrence, not every copy.

        ⛔ The same source added twice is two scripts by Playwright's
        contract, and disposing one handle must leave the other alive.
        """
        with self._scripts_lock:
            if source not in self._init_scripts:
                return
            self._init_scripts.remove(source)
            pushed = self._push_scripts()
        pushed.wait(30.0)

    def set_test_id_attribute(self, name: str) -> None:
        """The client's `selectors.set_test_id_attribute`: scripts built from now on carry `name`.

        The built ones are forgotten, so the next call builds its own again. Nothing is sent and nothing
        of it is in the page: the script lives in the utility world."""
        with self._contexts_changed:
            if name == self._test_id_attribute:
                return
            self._test_id_attribute = name
            self._handle = {}

    def _send_in(self, method: str, params: dict, *,
                 timeout: Optional[float], on_done: Optional[Callable] = None) -> Any:
        """Every command aimed at ONE execution context goes through here.

        ⛔ ONE PLACE KNOWS WHAT A VANISHED CONTEXT LOOKS LIKE. The id was read
        a moment ago and the frame may have navigated since; the engine then
        answers in one of the two shapes of `_CONTEXT_GONE`. Either becomes
        `ContextDestroyed`, and the dead id leaves the registry at once: its
        `executionContextDestroyed` can arrive after this answer, and until it
        does the registry would hand the same dead id to the next caller.
        Whether the command ran is NOT known here (see `ContextDestroyed`).
        """
        try:
            if on_done is None:
                return self.c.send(method, params, session=self.session,
                                   timeout=timeout)
            return self.c.send_placed(method, params, session=self.session,
                                      timeout=timeout, on_done=on_done)[0]
        except ReplyTimeout:
            raise
        except ProtocolError as exc:
            gone = self._context_gone(exc, method, params.get("executionContextId"))
            if gone is None:
                raise
            raise gone from exc

    def _context_gone(self, exc: Exception, method: str, context: Any) -> Optional[ContextDestroyed]:
        """`ContextDestroyed` when `exc` is the engine's answer for a context that has gone, which leaves the registry here;
        None for any other refusal."""
        if not any(shape in str(exc) for shape in _CONTEXT_GONE):
            return None
        self._forget_context(context)
        return ContextDestroyed(
            "Execution context was destroyed, most likely because of a "
            "navigation (%s, context %s)" % (method, context))

    def _forget_context(self, context: Any) -> None:
        # The walk and the pops in one hold: a world announced under the same
        # key in between would be popped in place of the dead one, and a wait
        # for it would never end.
        with self._contexts_changed:
            for k in [k for k, v in self.contexts.items() if v == context]:
                self.contexts.pop(k, None)
            for f in [f for f, (c, _) in self._handle.items() if c == context]:
                self._handle.pop(f, None)

    def _worlds_seen(self, frame_id: str) -> list:
        with self._contexts_changed:
            return sorted(n for f, n in self.contexts if f == frame_id)

    def in_current_world(self, attempt, *, timeout: Optional[float]) -> Any:
        """Run `attempt(deadline)`, and again in the frame's CURRENT world if
        the one it was aimed at has gone, until it answers or the caller's
        time is up.

        ⛔ THE ONE COPY OF THIS RULE. Until 41.37.0 each client carried its own
        loop (`_bridge.across_navigation` in invisible_selenium and in
        invisible_puppeteer, the same twenty lines); a client's `attempt`
        reads the world itself (`caller_context`, `context_id`), so a turn after
        a refusal waits for the frame's next world, and decides what is final
        by raising anything but `ContextDestroyed`.

        ⛔ ONLY FOR A COMMAND THAT IS HARMLESS TO MAKE TWICE: this package's own
        reads, which carry nothing but values. `ContextDestroyed` does not say
        whether the command ran (a command waiting on a promise when its page
        navigated is refused by the new document in the same words as one that
        never ran), so what is made again here must be a command for which
        running twice is the same as running once. NEVER THE CALLER'S CODE: a
        script with an effect ran twice that way until 41.38.0 ([B285]), and no
        original sends it again. A command carrying an element's objectId is
        not made again either: the element belonged to the world that is gone,
        and `ContextDestroyed` is the true answer for it. Each turn waits for
        the frame's next world, which `_send_in` made necessary by forgetting
        the dead one.
        """
        deadline = Deadline(timeout)
        while True:
            try:
                return attempt(deadline)
            except ContextDestroyed:
                if deadline.passed():
                    raise

    def context_id(self, frame_id: str, *, timeout: Optional[float] = 30.0) -> str:
        """The context of the frame's utility world, waited for as long as the caller says, None for as long as it takes.

        The stock driver has no limit of its own on this wait (`Frame.context` in `frames.ts`): the command's time ends
        it, so a command passes what is left of its own. A limit of 10 s here, until 80, failed commands of 30 s and of
        no limit on a host whose CPU was full."""
        context = self._world(frame_id, UTILITY_WORLD, Deadline(timeout))
        if context is None:
            worlds = self._worlds_seen(frame_id)
            raise WorldNotBorn(
                "the utility world (%s) has not been born for frame "
                "%s in %.0fs. Worlds seen for that frame: %s"
                % (UTILITY_WORLD, frame_id, timeout, worlds or "none"))
        return context

    def _world(self, frame_id: str, world: str, deadline: Deadline) -> Any:
        """The context of `world` in `frame_id`; None when the deadline passes
        first. Woken by the events, not polled.

        ⛔ A WORLD IS MADE WHEN IT IS FIRST ASKED FOR, not at the birth of
        every document. With none to use, `Runtime.ensureExecutionContext` goes
        out, once for a document of the frame and a world, however many waits
        there are for it: they sleep behind the same ask (`_asked`), and one
        that comes after a true refusal is given that refusal with nothing
        sent. Once more for each document of the frame announced while this
        waits. The context is then taken from its creation event, as any other;
        the reply is read only for a refusal.

        ⛔ A FRAME THAT LEFT HAS NO WORLD COMING, so the wait ends with
        `FrameDetached` at the detach, whether the detach came before the wait
        began or while it slept. It used to run out its whole bound (10 s) and
        answer "has not been born ... Worlds seen for that frame: none": a click
        aimed at an iframe that its page removed a moment later read the world,
        found it destroyed and waited for the next one of a frame that was gone.

        ⛔ NOR HAS A PAGE THAT CLOSED, and its main frame is told by no `Page.frameDetached`: the wait ends with
        `TargetClosedError` when the page goes. An ask the engine had already answered, refusing the closing frame
        as one between two documents, left the wait to run out (puppeteer's `test_fail_page_closed`)."""
        key = (frame_id, world)
        sleeping = waiting.Sleeps(self._contexts_changed)
        mine: Optional[_Ask] = None     # the ask this wait is behind
        heard = None                    # its reply, once read on this thread
        while True:
            send = False
            with self._contexts_changed:
                while True:
                    if self._page_gone:
                        break           # raised below: only the registry is read under the guard
                    if frame_id in self._gone:
                        raise FrameDetached("Frame was detached: %s is not attached "
                                            "to the page" % frame_id)
                    if key in self.contexts:
                        return self.contexts[key]
                    if deadline.passed():
                        return None
                    documents = self._documents.get(frame_id, 0)
                    if mine is None or not mine.covers(documents):
                        mine = self._asked.get(key)
                        if mine is None or not mine.covers(documents):
                            mine = self._asked[key] = _Ask(documents)
                            send = True
                            break
                    if mine.reply is not None and mine.reply is not heard:
                        break
                    sleeping.sleep(deadline.left())
            if self._page_gone:
                raise TargetClosedError(TARGET_GONE)
            if send:
                self._ask_for_world(key, mine)
            else:
                heard = mine.reply
                self._hear_a_refusal(heard)

    def _ask_for_world(self, key: tuple, ask: _Ask) -> None:
        """`Runtime.ensureExecutionContext` for `key`, its reply put in `ask` for every wait behind it."""
        frame_id, world = key
        params = {"frameId": frame_id, "worldName": world}
        if world == CALLER_WORLD:
            params["worldKind"] = "caller"

        def heard(reply: PendingReply) -> None:
            stands = self._stands(reply)            # before the lock: it reads the reply
            with self._contexts_changed:
                ask.reply = reply
                if not stands and self._asked.get(key) is ask:
                    del self._asked[key]
                self._contexts_changed.notify_all()

        try:
            self.c.post("Runtime.ensureExecutionContext", params, session=self.session, on_done=heard)
        except BaseException:
            # nothing left: the waits behind it send their own
            with self._contexts_changed:
                ask.documents = None
                if self._asked.get(key) is ask:
                    del self._asked[key]
                self._contexts_changed.notify_all()
            raise

    def _stands(self, reply: PendingReply) -> bool:
        """Whether an ask keeps its place with this reply, so that a wait which comes later is given it: only a true
        refusal does. A success does not (its world is in the registry), nor a frame between two documents, nor what
        only ends a wait (an interruption, a page that left, a closed pipe). Read on the reader: the error of a closed
        pipe may wait for the process, so it is not built here."""
        if reply.closed():
            return False
        try:
            self._hear_a_refusal(reply)
        except ProtocolError:
            return True
        except Exception:           # noqa: BLE001 - it ends the waits behind the ask, which read it themselves
            return False
        return False

    def _hear_a_refusal(self, reply: PendingReply) -> None:
        """Raise what an ask for a world was refused with; a frame between two documents refuses it too, and its wait goes on."""
        try:
            reply.outcome()
        except ProtocolError as exc:
            if not any(shape in str(exc) for shape in _FRAME_BETWEEN_DOCUMENTS):
                raise

    # ── evaluation ──────────────────────────────────────────────────────────
    def _result(self, response: dict) -> dict:
        """⛔ An exception from the page does NOT arrive as a protocol
        error: it arrives as an `exceptionDetails` field inside a
        SUCCESSFUL response. Whoever only looks at the return code reads
        `None` and moves on.

        ⛔ AND THE FIELD CAN BE EMPTY: IT IS ITS PRESENCE THAT SAYS SO (B291).
        Juggler answers `{exceptionDetails}` only for an exception, and for a
        promise rejected with a value that is not an Error - an Event from an
        `onerror`, a plain object - it fills `text` and `stack` from
        `e.message` and `e.stack`, both undefined, so the field arrives as
        `{}`. Until 41.39.0 that empty dict was falsy here and the rejection
        was read as a result of None, in all three clients: a script tag
        that failed to load "loaded"."""
        response = response or {}
        if "exceptionDetails" in response:
            exc = response["exceptionDetails"] or {}
            raise EvaluationError(
                "%s%s" % (exc.get("text") or exc.get("value")
                          or "the page threw or rejected with a value that is not an Error",
                          ("\n" + exc["stack"]) if exc.get("stack") else ""))
        return (response or {}).get("result") or {}

    def evaluate(self, frame_id: str, expression: str, *,
                by_value: bool = True, timeout: Optional[float] = 30.0) -> Any:
        """An expression in the frame's utility world, made again in the
        frame's current world if the one it was aimed at has gone."""
        def attempt(deadline):
            return self._evaluate_in(
                self.context_id(frame_id, timeout=deadline.left()),
                expression, by_value=by_value, timeout=deadline.left())
        return self.in_current_world(attempt, timeout=timeout)

    def _evaluate_in(self, context: str, expression: str, *, by_value: bool,
                     timeout: Optional[float], on_done: Optional[Callable] = None) -> Any:
        r = self._remote_in(context, expression, by_value=by_value, timeout=timeout, on_done=on_done)
        return r.get("value") if by_value else r.get("objectId")

    def _remote_in(self, context: str, expression: str, *, by_value: bool,
                   timeout: Optional[float], on_done: Optional[Callable] = None) -> dict:
        """The engine's whole RemoteObject for `expression` in `context`."""
        return self._result(self._send_in(
            "Runtime.evaluate",
            {"executionContextId": context,
             "expression": expression, "returnByValue": by_value},
            timeout=timeout, on_done=on_done))

    def call(self, frame_id: str, declaration: str, *arguments,
             by_value: bool = True, timeout: Optional[float] = 30.0,
             repeatable: bool = True, own_task: bool = False) -> Any:
        """`declaration` is a JS declaration; the FIRST argument passed
        is always the InjectedScript, the way the driver does it.

        Made again in the frame's current world when the one it was aimed at
        has gone, unless an argument is an element's objectId: see
        `in_current_world`. The InjectedScript itself is not such an
        argument - each world has its own, and `handle()` gives the one of the
        world the call is sent to.

        ⛔ `repeatable=False` WHEN THE DECLARATION CARRIES THE CALLER'S CODE
        (`$$eval`): it is sent once, and a world that went under it is
        `ContextDestroyed`. Only the caller knows which kind of declaration it
        passes; this package's own reads are the default. [B285]

        `own_task=True` is for the calls that focus, blur or select: the
        engine makes them in a task of their own, not inside the message
        that carries them, so the page's listeners run as they do after a
        user's gesture, with a microtask checkpoint between one and the
        next. Asked only of an engine whose protocol declares it, and the
        answer must be awaited: the call runs after whatever is queued at
        that moment."""
        values = [a if isinstance(a, dict) and ("objectId" in a or "value" in a)
                  else {"value": a} for a in arguments]

        def attempt(deadline):
            # The context the script was built in, not one read again: the
            # objectId means something only there.
            context, script = self._script(frame_id, timeout=deadline.left())
            params = {"executionContextId": context,
                      "functionDeclaration": declaration,
                      "args": [{"objectId": script}] + values,
                      "returnByValue": by_value}
            if own_task and "inATaskOfItsOwn" in _CALL_FIELDS:
                params["inATaskOfItsOwn"] = True
            return self._result(self._send_in(
                "Runtime.callFunction", params, timeout=deadline.left()))

        if not repeatable or any("objectId" in a for a in values):
            r = attempt(Deadline(timeout))
        else:
            r = self.in_current_world(attempt, timeout=timeout)
        return r.get("value") if by_value else r.get("objectId")

    def handle(self, frame_id: str, *, timeout: Optional[float] = 30.0) -> str:
        """The objectId of the frame's InjectedScript (`_script`)."""
        return self._script(frame_id, timeout=timeout)[1]

    def _script(self, frame_id: str, *, timeout: Optional[float] = 30.0) -> tuple:
        """`(context, objectId)` of the frame's InjectedScript, built once per
        world it lives in. The two come together: read apart, the other thread
        can drop the entry in between.

        ⛔ "Built only once" was the old sentence and it was the bug. Once per
        FRAME is wrong: the script is an object inside one execution context,
        and the frame outlives its contexts - every navigation replaces them,
        and so does a restore from the back forward cache. What this returns
        has to be the script of the world the frame has NOW.

        Asking `contexts` is the whole of the check, and it is decidable at any
        moment from state this client already keeps. The alternative, which is
        what stood here, was to keep the objectId and trust that some earlier
        event had removed it when it went stale; a restore is exactly where
        that trust is misplaced.
        """
        with self._contexts_changed:
            current = self.contexts.get((frame_id, UTILITY_WORLD))
            cached = self._handle.get(frame_id)
            test_id_attribute = self._test_id_attribute
        if cached is not None and current is not None and cached[0] == current:
            return cached
        options = {
            # ⛔ `isUnderTest` FALSE, always. If true, the InjectedScript
            # plants `window.builtins` and `window.__injectedScript` on
            # the page's window, ENUMERABLE: it is the tell that
            # `31-client-fork.md` §3.3 declares turned off, and turning
            # it back on from here would restore it.
            "isUnderTest": False,
            "sdkLanguage": "python",
            "testIdAttributeName": test_id_attribute,
            "stableRafCount": 1,
            "browserName": "firefox",
            "shouldPrependErrorPrefix": False,
            # ⛔ TRUE, and this is the line that keeps the 13 listeners
            # out: with false the constructor installs them on the
            # PAGE's addEventListener.
            "isUtilityWorld": True,
            "customEngines": [],
        }
        source = _SOURCE.read_text(encoding="utf-8")
        expression = ("(() => { const module = {};\n%s\n"
                      "return new (module.exports.InjectedScript())"
                      "(globalThis, %s); })();"
                      % (source, json.dumps(options)))
        # ⛔ THE CONTEXT IT IS STORED WITH IS THE ONE IT WAS BUILT IN. Until
        # 41.36.0 the context was read again after the build, and a frame that
        # navigated in between paired the objectId with a world it did not
        # exist in. Pairing it with the context the build was sent to is exact;
        # if that context is gone, the build raises `ContextDestroyed` and the
        # caller's `in_current_world` asks again.
        context = self.context_id(frame_id, timeout=timeout)
        oid = self._evaluate_in(context, expression, by_value=False,
                                timeout=None)
        if not oid:
            raise EvaluationError(
                "the InjectedScript did not return an object: "
                "is the source the right one?")
        with self._contexts_changed:
            # A name set while this one was built: the next call builds again.
            if test_id_attribute == self._test_id_attribute:
                self._handle[frame_id] = (context, oid)
        return context, oid

    # ── the little needed on top ────────────────────────────────────────────
    def query_selector(self, frame_id: str, selector: str,
                       *, strict: bool = False,
                       root: Optional[str] = None) -> Optional[str]:
        """The objectId of the first matching element, or None.

        `root` is the objectId of an element of this frame's utility world: the
        selector is then looked for INSIDE it, as Playwright's `scope` does
        (`ElementHandle.waitForSelector`), and a root that is not connected
        fails with Playwright's own text, `Element is not attached to the DOM`
        (`EvaluationError`), before anything is resolved."""
        if root is None:
            return self.call(
                frame_id,
                "(injected, sel, strict) => {"
                "  const p = injected.parseSelector(sel);"
                "  return injected.querySelector(p, document, strict) || null; }",
                selector, strict, by_value=False)
        with _root_not_attached():
            return self.call(
                frame_id,
                "(injected, sel, strict, root) => {"
                + _ROOT_CHECK +
                "  const p = injected.parseSelector(sel);"
                "  return injected.querySelector(p, root, strict) || null; }",
                selector, strict, {"objectId": root}, by_value=False)

    def count(self, frame_id: str, selector: str, *,
              root: Optional[str] = None) -> int:
        if root is None:
            return self.call(
                frame_id,
                "(injected, sel) => injected.querySelectorAll("
                "injected.parseSelector(sel), document).length",
                selector)
        with _root_not_attached():
            return self.call(
                frame_id,
                "(injected, sel, root) => {"
                + _ROOT_CHECK +
                "  return injected.querySelectorAll("
                "injected.parseSelector(sel), root).length; }",
                selector, {"objectId": root})

    def evaluate_in_caller(self, frame_id: str, expression: str, *,
                           by_value: bool = True, timeout: Optional[float] = 30.0,
                           repeatable: bool = False, on_done: Optional[Callable] = None):
        """Evaluate the CALLER's code, in the caller's world [B322].

        ⛔ THE CALLER'S CODE NEVER RUNS IN THE UTILITY WORLD. Two reasons. The
        caller expects the page's own additions (`window.__APP_STATE__`, a
        node's expandos, the page's functions), which the utility world's Xray
        hides. And `set_content` needs it: the utility world has an EXTENDED
        principal (its own view of the DOM, where closed shadow roots are
        reachable), and Gecko requires `document.open()` to run under a
        principal EQUAL to the document's; from the utility world it answers
        `The operation is insecure` every time (measured on 2026-08-27). The
        caller's world has the page's principal, so both hold, and its hybrid
        Xrays keep the page's replacements of standard APIs out of the caller's
        way.

        ⛔ SENT ONCE BY DEFAULT. What runs here is the caller's code
        (`page.evaluate`, `evaluate_handle`, `set_content`, a script tag): a
        world that went under it is `ContextDestroyed`, as Playwright raises
        "Execution context was destroyed, most likely because of a navigation".
        From 41.36.0 to 41.37.0 it was made again in the new world, and a script
        waiting on a promise when its page navigated ran twice ([B285]).
        `repeatable=True` is for a library's fixed read that has no effect (the
        MCP's snapshot), which the caller declares: made again in the frame's
        current world, as `call` makes this package's own reads.

        `on_done`: the `send_placed` one of the command that runs the code, for
        a wait that follows it (`Lifecycle.state_wait`).
        """
        def attempt(deadline):
            return self._evaluate_in(
                self.caller_context(frame_id, timeout=deadline.left()),
                expression, by_value=by_value, timeout=deadline.left(),
                on_done=on_done)
        if repeatable:
            return self.in_current_world(attempt, timeout=timeout)
        return attempt(Deadline(timeout))

    def evaluate_in_caller_remote(self, frame_id: str, expression: str, *,
                                  timeout: Optional[float] = 30.0) -> dict:
        """The caller's expression in the caller's world, answered as the
        engine's WHOLE RemoteObject (`objectId`, `type`, `subtype`, or a value).

        What a client needs to turn the result into a handle of the right kind
        [B324]: a node (`subtype` 'node') is adopted into the utility world,
        where every element read and action of this package runs, and any other
        object stays in the caller's world, where its own reads have to run. An
        objectId alone, which `evaluate_in_caller(by_value=False)` returns,
        cannot tell the two apart. Sent once, as `evaluate_in_caller` ([B285])."""
        deadline = Deadline(timeout)
        return self._remote_in(self.caller_context(frame_id, timeout=deadline.left()),
                               expression, by_value=False, timeout=deadline.left())

    def poll_in_caller(self, frame_id: str, expression: str, *,
                       timeout: Optional[float] = 30.0) -> Optional[dict]:
        """One turn of a wait on the caller's predicate in its world: the
        engine's RemoteObject when the value is truthy as JavaScript judges it
        (`js_truthy`), None when it is not: a turn of `wait_for_function`.
        pyppeteer's `waitForFunction` sends a function with its arguments
        through its own call, and judges what comes back with the same
        `js_truthy`, so the two waits cannot disagree on what truthy is.

        The caller's code runs once per turn, by reference, so a truthy value
        is already the handle the wait returns and nothing runs it a second
        time to get one. A falsy OBJECT (only `document.all` is) is released
        here, in the context it lives in, so a turn leaves nothing behind.
        Sent once, as `evaluate_in_caller`: a world that went under it is
        `ContextDestroyed` ([B285])."""
        deadline = Deadline(timeout)
        context = self.caller_context(frame_id, timeout=deadline.left())
        remote = self._remote_in(context, expression, by_value=False,
                                 timeout=deadline.left())
        if js_truthy(remote):
            return remote
        if "objectId" in remote:
            self.release(context, remote["objectId"])
        return None

    def query_selector_all(self, frame_id: str, selector: str, *,
                           root: Optional[str] = None) -> list:
        """Every match, as a list of objectIds the caller must dispose.

        ⛔ IT RETURNS HANDLES, AND EACH ONE HOLDS A DOM NODE ALIVE. A page with
        a thousand matches leaves a thousand nodes uncollectable until they are
        disposed, which is a leak that grows with the page and not with the
        code. The caller owns them; there is no scope here that could.

        `root` is as in `query_selector`: the matches inside that element.
        """
        count = self.count(frame_id, selector, root=root)
        ids = []
        for index in range(count):
            if root is None:
                object_id = self.call(
                    frame_id,
                    "(injected, sel, i) => injected.querySelectorAll("
                    "injected.parseSelector(sel), document)[i]",
                    selector, index, by_value=False)
            else:
                with _root_not_attached():
                    object_id = self.call(
                        frame_id,
                        "(injected, sel, i, root) => {"
                        + _ROOT_CHECK +
                        "  return injected.querySelectorAll("
                        "injected.parseSelector(sel), root)[i]; }",
                        selector, index, {"objectId": root}, by_value=False)
            if object_id:
                ids.append(object_id)
        return ids

    def scroll_into_view(self, frame_id: str, element: str,
                         rect: Optional[dict] = None) -> None:
        """Bring the element into the viewport, or `rect` of it ({x, y,
        width, height} in the element's own box: a point is a rect of size 0).

        The engine's `Page.scrollIntoViewIfNeeded` (firefox-58): the page's
        own `scrollIntoView`, reached through the Xray so a site that replaced
        it changes nothing, only when the element or the rect is not in full
        view in its frame and every frame above, and centred, so a sticky
        header does not cover the point. A click on an element already in view
        moves nothing, as in a real browser. Until firefox-58 the command
        failed on every node and this was a script injected into the page;
        that script, and the dropped `rect`, are gone.
        """
        params = {"frameId": frame_id, "objectId": element}
        if rect is not None:
            params["rect"] = rect
        self.c.send("Page.scrollIntoViewIfNeeded", params,
                    session=self.session)

    def scroll_element(self, frame_id: str, element: str, align: str) -> None:
        """Scroll the whole element to `align` ("end", "center" or "start") on both axes, instantly, whether or not it is in view:
        what Playwright's server does from its second attempt at a pointer action on. It is the element's own `scrollIntoView` called
        from the utility world, whose Xray reaches Gecko's method, so a page that replaced it is not called.
        """
        self.call(frame_id,
                  "(injected, el, at) => { if (el.nodeType === 1) el.scrollIntoView({block: at, inline: at, behavior: 'instant'}); }",
                  {"objectId": element}, align)

    def frame_origin(self, frame_id: str) -> dict:
        """Where this frame's viewport starts, in the css pixels of the MAIN
        frame's viewport: `{"x": ..., "y": ...}`.

        ⛔ IT COMES FROM THE ENGINE, and from its boxes, not from the page.
        The hit point a caller has is in the MAIN frame's space, because that
        is what `Page.getContentQuads` answers and what `dispatchMouseEvent`
        wants. To check it inside a nested frame it has to be expressed in THAT
        frame's space, and the shift is where the frame starts.

        It used to be the difference of `window.mozInnerScreenX/Y` of the main
        frame and of the frame. That is only true inside one process. A frame
        in another process (Fission) has a widget of its own, at the origin of
        the window like the top's, so both read the same, the difference was
        zero and the child was asked about the main frame's coordinate: it
        answered `<html>`, for every click on an element of such a frame. The
        engine carries the origin up one `<iframe>` at a time, the way it
        carries the quads of a node, so the shift is right at any depth and
        across any number of processes.
        """
        return self.c.send("Page.getFrameOrigin", {"frameId": frame_id},
                           session=self.session, timeout=None)

    def check_hit_target(self, frame_id: str, element: str, point) -> str:
        """Does `point` still belong to `element`? `"done"`, or what is there.

        ⛔ A PURE READ, and it replaced an interceptor. The bundle used to
        install capture listeners on the page's window and validate each event
        as it ARRIVED, blocking the ones that landed elsewhere. That was the
        last thing this package put on the page, and the blocking was itself a
        tell: a real `mousedown` that disappears under `preventDefault` is not
        something an input stack produces.

        An action does not ask this as a question of its own: the same check
        travels with the command that presses (`hit_target_condition`).
        """
        return self.call(frame_id, _HIT_TARGET,
                         {"objectId": element}, float(point[0]), float(point[1]))

    def hit_target_condition(self, frame_id: str, element: str, point, *, child: bool) -> dict:
        """The `onlyIf` of a `Page.dispatchMouseEvent`: `check_hit_target`, run by the engine in this frame's utility world in
        the turn that sends the event, so the event needs no answer from the page first.

        `point` is in the MAIN frame's pixels. For a `child` frame the engine gives the function the origin and axes of
        that frame as its last argument (`originOf`), and the function takes the point into the frame as
        `Actions._hit_point` does, with no read of the client's in between."""
        context, script = self._script(frame_id)
        condition = {"executionContextId": context,
                     "functionDeclaration": _HIT_TARGET_IN_FRAME if child else _HIT_TARGET,
                     "returnByValue": True,
                     "args": [{"objectId": script}, {"objectId": element},
                              {"value": float(point[0])}, {"value": float(point[1])}]}
        if child:
            condition["originOf"] = frame_id
        return condition

    def element_states(self, frame_id: str, element: str,
                       states: list, unless_hidden: bool = False) -> dict:
        """Asks the injected script whether the element is actionable.

        Returns `{"ok": True}` or `{"ok": False, "missing": "<state>"}`.
        The states are Playwright's: `visible`, `stable`, `enabled`,
        `editable`. ⛔ `stable` is ASYNCHRONOUS (it waits two frames), so
        the function is `async` and the value must be awaited: without
        `await` you would get a Promise and every element would come out
        actionable.

        With `unless_hidden`, a `stable` asked of a hidden document answers
        `{"ok": False, "hidden": True}` at once, without waiting for frames
        that a hidden document draws late.
        """
        return self.call(
            frame_id,
            "async (injected, el, states, unlessHidden) => {"
            "  if (unlessHidden && states.includes('stable')"
            "      && el.ownerDocument.hidden)"
            "    return { ok: false, hidden: true };"
            "  const r = await injected.checkElementStates(el, states);"
            "  if (r === undefined) return { ok: true };"
            "  if (typeof r === 'string') return { ok: false, missing: r };"
            "  return { ok: false, missing: r.missingState }; }",
            {"objectId": element}, states, bool(unless_hidden))

    def read(self, frame_id: str, element: str, what: str, *args) -> Any:
        """One of `_READS` on an element handle."""
        self._check_read(what, args)
        value = self.call(frame_id, _READS[what], {"objectId": element}, *args)
        return self._state_answer(args, value) if what == "state" else value

    def read_match(self, frame_id: str, selector: str, what: str, *args,
                   strict: bool = False,
                   timeout: Optional[float] = 30.0) -> tuple:
        """One of `_READS` on the element `selector` matches NOW:
        `(True, value)`, or `(False, None)` when nothing matches.

        ⛔ FOUND AND READ IN ONE COMMAND, AND THAT IS THE POINT. Resolving to a
        handle and reading through it is two commands with a navigation able
        to fall between them, and then the handle belongs to a world that is
        gone: measured 2026-10-12, a read right after `goto` on a page that
        replaces itself failed that way 5 times in 5. One command carries only
        values, so a world that vanishes under it is not an error at all:
        `call` makes it again in the frame's current world. Waiting for the
        element to appear is the caller's loop, because only the caller knows
        whether it waits (`inner_text`) or answers now (`is_visible`).
        """
        self._check_read(what, args)
        r = self.call(
            frame_id,
            "(injected, sel, strict, ...args) => {"
            "  const el = injected.querySelector("
            "    injected.parseSelector(sel), document, strict);"
            "  if (!el) return { found: false };"
            "  return { found: true, value: (%s)(injected, el, ...args) }; }"
            % _READS[what],
            selector, bool(strict), *args, timeout=timeout)
        if not r or not r.get("found"):
            return False, None
        value = r.get("value")
        return True, (self._state_answer(args, value) if what == "state"
                      else value)

    def read_all(self, frame_id: str, selector: str, what: str, *args,
                 timeout: Optional[float] = 30.0) -> list:
        """One of `_READS_OF_EVERY_MATCH` on every element `selector` matches NOW, in
        document order (`locator.all_inner_texts()`, `all_text_contents()`).

        ⛔ A READ OF THIS PACKAGE, NOT THE CALLER'S CODE, and that is why it
        exists. Playwright's client asks for these two through
        `evalOnSelectorAll` with a fixed function, the same door as the
        caller's `$$eval`, and since 41.38.0 that door sends what it carries
        once ([B285]). Found and read in one command of values, as
        `read_match`, it is made again in the frame's current world when the
        page moves on under it: the MCP's `read_text` reads this way right
        after a navigation, on pages that replace themselves ([B282]).
        """
        self._check_read(what, args)
        return self.call(
            frame_id,
            "(injected, sel, ...args) => injected.querySelectorAll("
            "  injected.parseSelector(sel), document)"
            "  .map(el => (%s)(injected, el, ...args))" % _READS_OF_EVERY_MATCH[what],
            selector, *args, timeout=timeout) or []

    def _check_read(self, what: str, args: tuple) -> None:
        """A state outside the ones `elementState` knows is refused before
        anything is sent: it would answer a value that means nothing."""
        if what == "state" and args[0] not in self.KNOWN_STATES:
            raise ValueError("unknown state: %r (the real ones are %s)"
                             % (args[0], ", ".join(self.KNOWN_STATES)))

    def text_content(self, frame_id: str, element: str) -> str:
        return self.read(frame_id, element, "textContent")

    # ── the "DOM read" group from item 6 (§6.5), on handles; the texts are
    #    `_READS` ──────────────────────────────────────────────────────────

    #: The states that `injected.elementState` actually knows, read from
    #: its code and not assumed. Asking for one outside this set
    #: silently returns a value that means nothing.
    KNOWN_STATES = ("visible", "hidden", "enabled", "disabled", "editable",
                    "checked", "unchecked", "indeterminate")

    def element_state(self, frame_id: str, element: str, state: str) -> bool:
        """`is_visible`, `is_enabled`, `is_checked` and their siblings."""
        return self.read(frame_id, element, "state", state)

    def _state_answer(self, args: tuple, r: Any) -> bool:
        """What `injected.elementState` answered, as a boolean."""
        state = args[0]
        # ⛔ `elementState` does NOT return a boolean: it returns
        # `{matches, received}`, and on a detached node `received` is
        # `error:notconnected`. Reading it as a boolean would give
        # `True` for a non-empty dict, i.e. ALWAYS.
        if isinstance(r, dict):
            if isinstance(r.get("received"), str) and \
                    r["received"].startswith("error:"):
                raise EvaluationError(
                    "elementState(%s): %s" % (state, r["received"]))
            return bool(r.get("matches"))
        return bool(r)

    def inner_text(self, frame_id: str, element: str) -> str:
        return self.read(frame_id, element, "innerText")

    def inner_html(self, frame_id: str, element: str) -> str:
        return self.read(frame_id, element, "innerHTML")

    def input_value(self, frame_id: str, element: str) -> str:
        return self.read(frame_id, element, "inputValue")

    def get_attribute(self, frame_id: str, element: str, name: str):
        return self.read(frame_id, element, "attribute", name)

    def title(self, frame_id: str) -> str:
        return self.evaluate(frame_id, "document.title")

    def content(self, frame_id: str) -> str:
        """`page.content()`, INCLUDING shadow roots - open and closed.

        ⛔ THIS IS A DELIBERATE DIVERGENCE FROM UPSTREAM PLAYWRIGHT, and it is
        the whole point of owning the client. Upstream serialises with
        `documentElement.outerHTML`, which walks the light DOM only: every
        shadow root, open or closed, comes back as an empty host element. A
        `content()` that silently omits half the document is the defect, not
        the contract - and closed roots are exactly where the interesting parts
        of a hostile page live.

        **HOW, and every piece was measured on the shipped engine on
        2026-08-27:**

        - `Element.getHTML({serializableShadowRoots, shadowRoots})` exists here
          and serialises a root as `<template shadowrootmode="closed">`. It only
          serialises roots it is HANDED, or ones the page marked `serializable`,
          so the list has to be collected first.
        - Collecting them is possible because this runs in the UTILITY world,
          which has `closedShadowRoots()`: a Map of host to root of the
          document's closed roots, asked once for the whole walk. Juggler
          gives that world the function when it creates it
          (juggler/content/FrameTree.js); the engine's own `shadowRoot` getter
          is Mozilla's, so the PAGE gets `null` and nothing about this is
          observable from content.
        - The walk is recursive: a shadow root can contain hosts of its own,
          and stopping at depth one would produce a document that looks
          complete and is not.

        On the probe page: 508 characters against 433 for the `outerHTML` path,
        and the closed root's text is present in the first and absent in the
        second.

        `getHTML` serialises only what is INSIDE the element, so the root
        element's own tags come from a shallow copy of it in an inert document,
        which has no custom element registry (a clone in the page's document
        runs the page's constructor, and the page counts it); a document with no
        shadow root is its `outerHTML`, which is upstream's answer byte for
        byte.

        ⛔ NO FALLBACK. If `getHTML` is missing the call raises, and that is
        correct: this package pins its own engine through the seal, so a
        missing `getHTML` means the engine is not the one we pinned, and
        quietly returning a document with holes in it would hide that.
        """
        return self.evaluate(
            frame_id,
            "(() => {"
            "  const closed = closedShadowRoots();"
            "  const roots = [];"
            "  const walk = (root) => {"
            "    for (const el of root.querySelectorAll('*')) {"
            "      const sr = el.shadowRoot || closed.get(el);"
            "      if (sr) { roots.push(sr); walk(sr); }"
            "    }"
            "  };"
            "  walk(document);"
            "  const doctype = document.doctype"
            "    ? new XMLSerializer().serializeToString(document.doctype) : '';"
            "  const top = document.documentElement;"
            "  if (!top) return doctype;"
            "  if (!roots.length) return doctype + top.outerHTML;"
            "  const inert = document.contentType === 'text/html'"
            "    ? document.implementation.createHTMLDocument('')"
            "    : document.implementation.createDocument(null, null, null);"
            "  const shell = inert.importNode(top, false).outerHTML"
            "    .replace(/\\/>$/, '></' + top.nodeName + '>');"
            "  const end = shell.lastIndexOf('</');"
            "  return doctype + shell.slice(0, end) + top.getHTML("
            "    {serializableShadowRoots: true, shadowRoots: roots})"
            "    + shell.slice(end);"
            "})()")

    def border_widths(self, frame_id: str, element: str) -> tuple:
        """The element's left and top border in whole css pixels, `(0, 0)` for a node that has no style.

        What `position` is measured from: Playwright's offsets start at the padding box (`getElementBorderWidth`, the same
        `parseInt` of the computed widths), while the quads are the border box.
        """
        widths = self.call(
            frame_id,
            "(injected, node) => {"
            "  const view = node.nodeType === 1 && node.ownerDocument && node.ownerDocument.defaultView;"
            "  if (!view) return [0, 0];"
            "  const style = view.getComputedStyle(node);"
            "  return [parseInt(style.borderLeftWidth || '', 10) || 0,"
            "          parseInt(style.borderTopWidth || '', 10) || 0]; }",
            {"objectId": element})
        return float(widths[0]), float(widths[1])

    def bounding_box(self, frame_id: str, element: str):
        """`bounding_box`: x, y, width, height from the quads, or None.

        ⛔ Goes through `Page.getContentQuads` and NOT through the
        page's `getBoundingClientRect`: that getter belongs to the
        site, and reading it would be accountable.
        """
        r = self.c.send("Page.getContentQuads",
                        {"frameId": frame_id, "objectId": element},
                        session=self.session, timeout=None) or {}
        quads = r.get("quads") or []
        if not quads:
            return None
        points = [p for q in quads
                  for p in (q["p1"], q["p2"], q["p3"], q["p4"])]
        x1 = min(p["x"] for p in points)
        y1 = min(p["y"] for p in points)
        x2 = max(p["x"] for p in points)
        y2 = max(p["y"] for p in points)
        return {"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1}

    def frame_of_context(self, context_id: str):
        """Which frame owns this execution context, or None.

        ⛔ The registry is keyed the other way round - (frame, world) to
        context - because that is the direction every other caller needs. This
        is the one caller that arrives holding a context id and nothing else:
        `Page.fileChooserOpened` names the context the input lives in and never
        names the frame, so without this inversion the element could only be
        assumed to be in the main frame, which is wrong the moment a form sits
        in an iframe.
        """
        with self._contexts_changed:
            for (frame_id, _world), value in self.contexts.items():
                if value == context_id:
                    return frame_id
        return None

    def json_value_in(self, frame_id: str, world: str, element: str, *, timeout: Optional[float] = 30.0):
        """The value of an objectId, asked in the world it belongs to.

        ⛔ An objectId is resolved inside the context it is given, so a handle
        born in the caller's world cannot be read from the utility one. This
        is the only reader that takes the world as an argument: 'caller' for a
        value the caller's code produced, anything else for the utility world.

        A frame that left answers None. A frame on a new document has a new
        world, which refuses the id of the old one.
        """
        if frame_id in self._gone:
            return None
        context = (self.caller_context if world == "caller" else self.context_id)(frame_id, timeout=timeout)
        r = self._result(self._send_in(
            "Runtime.callFunction",
            {"executionContextId": context,
             "functionDeclaration": "(v) => v",
             "args": [{"objectId": element}],
             "returnByValue": True},
            timeout=None))
        return r.get("value")

    def adopt(self, frame_id: str, element: Optional[str] = None, *,
              into: Optional[str] = None, timeout: Optional[float] = 30.0):
        """Move an objectId from the page's own world into the utility world.

        ⛔ AN objectId IS NOT PORTABLE BETWEEN WORLDS. Every other method here
        talks to the utility world, so a handle that arrived from the MAIN
        world - which is where `Page.fileChooserOpened` hands the input element
        from - cannot simply be passed to them: Juggler resolves an objectId
        inside the context it is given and answers that it does not exist.
        `Page.adoptNode` is the crossing, and it is the same one Playwright's
        own Firefox backend makes for this event.

        With no `element` the engine adopts the frame's OWNER - the `<iframe>`
        that holds `frame_id` - and it has to land in the world of the frame
        that element lives in, the parent, which is what `into` names. That is
        `frame.frame_element()`, and upstream's Firefox backend asks for it the
        same way.
        """
        params = {"frameId": frame_id,
                  "executionContextId": self.context_id(into or frame_id, timeout=timeout)}
        if element is not None:
            params["objectId"] = element
        answer = self._send_in("Page.adoptNode", params, timeout=None) or {}
        return ((answer.get("remoteObject") or {}).get("objectId")) or None

    def dispose(self, frame_id: str, element: str) -> None:
        """A retained objectId keeps a page DOM node alive.

        ⛔ `Runtime.disposeObject` ALSO wants the `executionContextId`:
        an objectId alone identifies nothing, because the same number
        can exist in two contexts.

        A utility world that is gone took the object with it: none is made to
        release it.
        """
        with self._contexts_changed:
            context = self.contexts.get((frame_id, UTILITY_WORLD))
        if context is not None:
            self.release(context, element)

    # ── the caller's world, for execute_script and the like ─────────────────
    #
    # ⛔ Every method below serves the CALLER's code (Selenium's
    # `execute_script`, Puppeteer's `evaluate`), the reason
    # `evaluate_in_caller` exists. What they take care of is that nothing
    # ELSE runs there: the arguments go in as protocol values and adopted
    # nodes, and the result is read back from the privileged side with
    # `Runtime.getObjectProperties`, which walks the object through the
    # Debugger and never calls a getter the page defined. (They lived only in
    # invisible_selenium's and invisible_puppeteer's copies until this module
    # moved into the core.)

    def caller_context(self, frame_id: str, *, timeout: Optional[float] = 30.0) -> str:
        """The id of the caller's world for a frame [B322], made the first time it
        is asked for in a document (`_world`).

        Until firefox-49 the caller's code ran in the page's own context, the one
        with the empty name; nothing here asks for that one any more.
        """
        context = self._world(frame_id, CALLER_WORLD, Deadline(timeout))
        if context is None:
            raise TimeoutError(
                "the caller's world never appeared for frame %s. Worlds seen: %s"
                % (frame_id, self._worlds_seen(frame_id)))
        return context

    def evaluate_raw(self, context_id: str, expression: str, *,
                     by_value: bool = False,
                     timeout: Optional[float] = 30.0) -> dict:
        """`Runtime.evaluate` in a given context, returning the raw
        RemoteObject, as `call_raw` does for a function. Through `_send_in`
        like every command aimed at a context, so a context that has gone is
        `ContextDestroyed` and not the engine's raw text."""
        return self._result(self._send_in(
            "Runtime.evaluate",
            {"executionContextId": context_id, "expression": expression,
             "returnByValue": by_value},
            timeout=timeout))

    def call_raw(self, context_id: str, declaration: str, args: list, *,
                 by_value: bool = False, timeout: Optional[float] = 30.0) -> dict:
        """`Runtime.callFunction` in a given context, returning the raw
        RemoteObject (`value`, or `objectId` plus `type`/`subtype`).

        ⛔ A returned promise is AWAITED by the engine (`_awaitPromise` in
        Juggler's Runtime.js), which is what W3C `execute_script` specifies.
        """
        return self._result(self._send_in(
            "Runtime.callFunction",
            {"executionContextId": context_id,
             "functionDeclaration": declaration, "args": args,
             "returnByValue": by_value},
            timeout=timeout))

    def evaluate_raw_async(self, context_id: str, expression: str, *,
                           by_value: bool = False, on_done=None,
                           timeout: Optional[float] = None) -> "PendingRemote":
        """`evaluate_raw` written now and answered later (`PendingRemote`), for a caller that must learn the replies in the
        order they came (an event loop: ``on_done``, as `Connection.send_async` takes it, called with the `PendingRemote`)."""
        return self._send_in_async(
            "Runtime.evaluate",
            {"executionContextId": context_id, "expression": expression,
             "returnByValue": by_value}, on_done, timeout)

    def call_raw_async(self, context_id: str, declaration: str, args: list, *,
                       by_value: bool = False, on_done=None,
                       timeout: Optional[float] = None) -> "PendingRemote":
        """`call_raw` written now and answered later (`PendingRemote`), as `evaluate_raw_async`."""
        return self._send_in_async(
            "Runtime.callFunction",
            {"executionContextId": context_id,
             "functionDeclaration": declaration, "args": args,
             "returnByValue": by_value}, on_done, timeout)

    def _send_in_async(self, method: str, params: dict, on_done, timeout: Optional[float]) -> "PendingRemote":
        remote = PendingRemote(self, None, params.get("executionContextId"))
        if on_done is None:
            remote._reply = self.c.send_async(method, params, session=self.session)
        else:
            # ⛔ THE REPLY CAN BE IN BEFORE `send_async` RETURNS: the callback is what gives `remote` its reply first
            def answered(reply) -> None:
                remote._reply = reply
                on_done(remote)
            remote._reply = self.c.send_async(method, params, session=self.session, on_done=answered, timeout=timeout)
        return remote

    def properties(self, context_id: str, object_id: str) -> list:
        """The enumerable properties of an object, own and inherited, each as
        `{"name", "value": RemoteObject}`. Read through the Debugger: no getter
        of the page runs, and an accessor comes back without a value."""
        r = self._send_in("Runtime.getObjectProperties",
                          {"executionContextId": context_id,
                           "objectId": object_id},
                          timeout=None) or {}
        return list(r.get("properties") or [])

    def by_value(self, context_id: str, object_id: str):
        """An object's JSON value, serialized by the engine's own sandbox.

        ⛔ `(v) => v` runs in the context the object lives in, but the
        serialization does not: Juggler stringifies in a separate global, so
        the page's `toJSON` overrides on built-ins are not consulted."""
        r = self._result(self._send_in(
            "Runtime.callFunction",
            {"executionContextId": context_id,
             "functionDeclaration": "(v) => v",
             "args": [{"objectId": object_id}], "returnByValue": True},
            timeout=None))
        return r.get("value")

    def node_to_caller(self, frame_id: str, element: str) -> Optional[str]:
        """Carry a node from the utility world into the caller's world."""
        answer = self._send_in(
            "Page.adoptNode",
            {"frameId": frame_id,
             "executionContextId": self.caller_context(frame_id),
             "objectId": element},
            timeout=None) or {}
        return ((answer.get("remoteObject") or {}).get("objectId")) or None

    def release(self, context_id: str, object_id: str) -> None:
        """`Runtime.disposeObject` in an explicit context. Never raises."""
        try:
            self.c.post("Runtime.disposeObject",
                        {"executionContextId": context_id,
                         "objectId": object_id},
                        session=self.session)
        except Exception:
            pass
