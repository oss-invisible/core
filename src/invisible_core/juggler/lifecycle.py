"""The lifecycle: frame tree, navigations, load state.

⛔ THIS IS THE PIECE THAT DECIDES WHETHER THE BREAK FROM PLAYWRIGHT HOLDS UP,
and the reason is how it fails: it does not crash, it "works nineteen times
out of twenty". This is why the comments here say WHY a line is the way it
is, not what it does.

THE CLASSIC DEFECT, and the reason for half of this file: **states must be
kept per NAVIGATION, not per frame.** If kept per frame, a `load` left over
from the PREVIOUS document satisfies the wait for the next one, and
`goto()` returns before the page exists. It is the error that almost never
shows, because it needs the two events to arrive in the wrong order.

THE CORRELATION, which the protocol does NOT hand you. `Page.eventFired`
carries `frameId` and `name` (`load` or `DOMContentLoaded`) and **does not
carry the navigationId**. So membership is established by ORDER: after the
`navigationCommitted` of navigation N, the first `load` of that frame
belongs to N. That is what makes it mandatory to clear the states on
`navigationStarted`.

THE WAITS, and which event closes each:

    commit             Page.navigationCommitted
    domcontentloaded   Page.eventFired name=DOMContentLoaded
    load               Page.eventFired name=load
    networkidle        `load`, then zero inflight requests for IDLE_QUIET
                       seconds (`Lifecycle._settle`, the only place); the
                       browser's favicon request is not one (`favicon.py`)
    networkidle2       `load`, then at most two inflight requests for
                       IDLE_QUIET seconds: pyppeteer's `networkidle2`, which
                       is Chrome's `networkAlmostIdle` (`_settle` too)

⛔ THE ENGINE REPORTS A PAGE'S REQUESTS ONLY WHILE SOMEBODY LISTENS
(`Lifecycle.listen`, `context_listens`): otherwise the documents arrive and
nothing else, and no quiet is judged. A wait on a quiet listens by itself.
What happened while nobody listened is told late (`late`): it may be in
flight, but it breaks no silence.

⛔ networkidle IS A STATE LIKE THE OTHERS, kept in `Frame.states` and
cleared with them, and `announce` hands it to the page so the client hears it
too. It used to be a predicate evaluated inside `wait_for_state`, which only a
waiter in THIS process could see: the client's `wait_for_load_state(
"networkidle")` waits for a `loadstate` event that was never sent.

⛔ `sameDocumentNavigation` does NOT clear anything: it is the same
document, and a history push does not reload the page. Treating it as a
navigation means waiting for a `load` that will never arrive.
"""
from __future__ import annotations

import functools
import threading
import time
from typing import Callable, NamedTuple, Optional

from . import waiting
from .connection import (Interrupted, ProtocolError, ReplyTimeout,
                         TargetClosedError)
from .deadline import Deadline
from .favicon import FaviconRequests
from .injected import FrameDetached

#: How much silence the network needs before it counts as "still". It is
#: Playwright's value: shorter, and a pause between two requests would read
#: as quiet.
IDLE_QUIET = 0.5

STATES = ("commit", "domcontentloaded", "load", "networkidle", "networkidle2")
_QUIETS = ("networkidle", "networkidle2")

#: The states the engine may tell late unless `Page.setEarlySignals` asks for them (`Lifecycle._signal_early`), and the
#: first Firefox whose engine has the command.
_EARLY = ("commit", "domcontentloaded")
EARLY_SIGNALS_FIREFOX = 162

#: The events whose listening makes the engine report a page's requests.
_NETWORK_EVENTS = frozenset(("request", "response", "requestFinished", "requestFailed", "networkIdle", "webSocket"))


class NavigationError(RuntimeError):
    """The navigation was aborted by the browser, with its text. `navigation`
    is the id of the navigation that ended so, when the browser named it: a
    client that waits on through a stop, as Marionette does, waits for the
    first navigation after THAT one, which may have started already."""

    def __init__(self, text: str, navigation: Optional[str] = None) -> None:
        super().__init__(text)
        self.navigation = navigation


#: How many navigations' request URLs `Lifecycle` keeps for `_check_landed`.
_WENT_KEPT = 256


class LandedElsewhere(NavigationError):
    """The engine attributed to the navigation the commit of a document that
    is not where its request went ([B302]): the page is not the one asked
    for, and answering success would let the caller act on the wrong one."""


class NavigationInterrupted(NavigationError):
    """Another document committed in the navigation's place before it did
    (`Frame.outcome`): the browser went elsewhere, and nothing failed to load.
    Its own type so a client words it as what it is, not as an error page."""


class NavigationMark(NamedTuple):
    """Where a frame stood before a command that navigates (`Lifecycle.mark`):
    the navigation then current, and the count of same-document navigations.
    The next navigation of either kind moves one of the two. How many
    events had ended the page's waits (`Connection.end_waits_when`), so one
    that arrives after the mark ends the wait for that navigation. How many
    documents the frame had committed: the next one is the new document. And
    how many `goto`s had been asked of it and events had been delivered: a
    navigation started later is after the mark (`Frame.taken_by_goto`)."""

    navigation: Optional[str]
    same_document: int
    interruptions: int = 0
    commits: int = 0
    asked: int = 0
    heard: int = 0


def _millis(seconds: float):
    """A timeout in the milliseconds the caller gave it in: 5000, not 5000.0."""
    ms = round(seconds * 1000, 6)
    return int(ms) if ms == int(ms) else ms


def _navigating(url: str, until: Optional[str]) -> str:
    """The line of Playwright's call log for a navigation."""
    return '  - navigating to "%s", waiting until "%s"' % (url, until or "commit")


#: How the engine names a document answered with an error status and no body:
#: it shows its own error page in its place (`Lifecycle._answered_empty`).
_EMPTY_ANSWER = ("NS_ERROR_NET_EMPTY_RESPONSE", "NS_ERROR_NET_ERROR_RESPONSE")


class Frame:
    def __init__(self, frame_id: str, parent: Optional[str]):
        self.id = frame_id
        self.parent = parent
        self.url = ""
        self.name = ""
        #: the current navigation, and ONLY its states
        self.navigation: Optional[str] = None
        self.states: set = set()
        #: the aborted navigations, with their text, for whoever was
        #: waiting on them
        self.aborted: dict = {}
        #: navigations whose document request failed before their commit, with
        #: the error (`_apply`): Firefox commits the empty document before it
        #: reports such a stop.
        self.failed_document: dict = {}
        #: the navigation whose server answered an error status and no body,
        #: until the engine's error page has taken its place (`_apply`,
        #: `_answered_empty`, `_finished_empty`), and whether the committed
        #: document is that page.
        self.empty_answer: Optional[dict] = None
        self.error_page = False
        #: HTTPS-First's fall back to http (`Lifecycle._successor`): the count
        #: of `asked` when each navigation started, the successor the engine
        #: named on an abort (Firefox 78), and the successor a wait moved on to.
        self._asked_when: dict = {}
        self._named: dict = {}
        self.fallback: dict = {}
        #: Where in the connection's event stream (`EventListeners.delivered`)
        #: each navigation was first reported started, and every document the
        #: frame has committed, in order, as (place, navigation, url). Kept
        #: across a re-announcement of the frame; read by `outcome`.
        self._started: dict = {}
        self._commits: list = []
        #: `same_document` as it stood at each of those commits, in step with
        #: them: whether a same-document navigation came before a document.
        self._moves_at_commits: list = []
        #: "over with a load above it": where in that stream a document above
        #: this frame loaded after its latest navigation began, and the quiets
        #: reached since by a document that sent no `load`. Kept apart from
        #: `states`, which only say what the frame's own document said; read by
        #: a wait on the frames below (`Lifecycle._children_behind`) alone.
        self.ended_by_load: Optional[int] = None
        self.idle_over: set = set()
        #: how many same-document navigations the browser has reported, so a
        #: `goto` that creates no document can wait for the one it caused.
        self.same_document = 0
        #: how many navigations the CALLER has asked of this frame (`goto`),
        #: and the address of the last: a navigation stopped after a later one
        #: was asked for is interrupted by it, not an error of its own.
        self.asked = 0
        self.asked_url: Optional[str] = None

    def outcome(self, navigation: str, after: Optional[int] = None):
        """The document that decided `navigation`: `(navigation, url)` of its
        own commit, or of the first OTHER document committed after `after`,
        which replaced it; None while neither has arrived. `after` is the place
        of the reply to the command that started `navigation` (`goto`); without
        it, the place where `navigation` was first reported started.

        ⛔ THREE DEFECTS SIT AROUND THIS RULE, and each earlier fix re-opened
        one of the others.

        Before ours: `Page.navigate` answers with the navigationId before
        `navigationStarted` arrives, and in that window the frame still
        carries the states of the PREVIOUS document. Accepting them made
        `goto(until="commit")` return in 0.01s on `about:blank` (2026-08-27).
        Nothing counts until a document has committed after our command.

        After ours: a page that replaces itself from script while it loads -
        `location.replace`, a JavaScript challenge, YouTube's `?themeRefresh=1`
        - starts a NEW navigation after ours committed, and ours never
        reaches `load`: its document is gone. Requiring the frame's current
        navigation to be ours made every such `goto` time out on a page that
        was ready, 45 s on YouTube and Reddit while stock Playwright answered
        in 2 to 4 s on the same Firefox (2026-09-25, [B228]). Once ours has
        committed, the frame's states count, whichever document carries them.

        Instead of ours: a `goto` sent while the previous page's own
        `location.replace` was in flight. Measured 2026-10-12 on firefox-41,
        2 and 3 rounds in 80 of goto, read, goto on a page that redirects
        50 ms after `load`: ours started, the frame was re-announced from a
        new process, the page's redirect - started BEFORE our command - was
        re-announced and committed, and ours was never heard of again: no
        commit, and no abort either, since `FrameTree.onStateChange` drops
        every `NS_BINDING_ABORTED` of the main frame (a process swap fires
        them spuriously). The rule then numbered navigations by when they
        were first seen and followed a later one; the redirect had been seen
        first, so the wait was for a document that would never come, 45 s in
        the MCP server. Upstream Playwright's `goto` decides on the same
        line, the first document committed after the command's reply: ours,
        or "interrupted by another navigation".
        """
        since = after if after is not None else self._started.get(navigation)
        for place, nav, url in self._commits:
            if nav == navigation or (since is not None and place > since):
                return nav, url
        return None

    def committed_after(self, commits: int):
        """The first document committed after the frame's first `commits`, as
        (place, navigation, `same_document` as it stood then), or None. The id
        committed last among those is the same document announced again, not
        a new one."""
        last = self._commits[commits - 1][1] if commits else None
        return next(((place, nav, moves) for (place, nav, _), moves
                     in zip(self._commits[commits:],
                            self._moves_at_commits[commits:])
                     if nav != last), None)

    def taken_by_goto(self, since: "NavigationMark") -> Optional[str]:
        """The navigation of a command marked `since` that a `goto` asked
        later took the place of, or None: the first one started after the
        mark, not committed, when one of that `goto` started after it and
        either has committed or the first is aborted."""
        if self.asked == since.asked:
            return None
        begun = [nav for nav, place in self._started.items()
                 if place > since.heard]
        committed = {nav for _, nav, _ in self._commits}
        if not begun or begun[0] in committed:
            return None
        theirs = {nav for nav in begun[1:]
                  if self._asked_when[nav] > since.asked}
        if theirs and (begun[0] in self.aborted or theirs & committed):
            return begun[0]
        return None

    @property
    def started_loading(self) -> bool:
        """Whether a navigation has ever started in this frame. A
        `loading=lazy` iframe below the fold never starts one."""
        return bool(self._started)

    @property
    def over(self) -> bool:
        """Whether this frame's document will say nothing more: the navigation
        it carries was aborted, or a document above it has loaded since that
        navigation began."""
        return self.ended_by_load is not None or self.navigation in self.aborted

    def _begins(self, navigation: str) -> None:
        """A navigation never reported before takes the frame: whatever was
        over is the old one's."""
        if navigation not in self._started:
            self.ended_by_load = None
            self.idle_over = set()


def _early_replied(reply) -> None:
    """The reply of `Page.setEarlySignals`, on the reader. A frame that left before the engine read the command is no
    failure; any other refusal is kept (`Connection.handler_errors`)."""
    try:
        reply.outcome()
    except ProtocolError as refused:
        if "Failed to find frame" not in str(refused):
            raise
    except (TargetClosedError, Interrupted):
        pass  # the page is gone, or a dialog ended the wait: the engine takes the command all the same


class Wait:
    """One wait of a caller on a page (`Lifecycle.state_wait`, `new_navigation_wait`, `goto`), taken with `result()`.

    WHAT IS WAITED FOR IS READ IN ONE PLACE, the wait's `steps`: a generator resumed under the lifecycle's lock, which returns the
    answer, raises what the wait ends with, yields `(deadline, seconds)` while there is nothing yet, or yields a question for the engine
    (a callable, run with the lock free, whose answer is sent back to it).

    ⛔ WITH `decided`, THE READER ANSWERS IT, once every listener of a message has heard it, and calls `decided()` under the lock, before
    the next message is read (networkidle, which no message brings, is answered by the clock of its silence, and after the listeners
    when that clock fires while the page's message is still being heard; a page that goes away by `detach` or `judge`): what the engine
    said up to the decision is before that call and what it said later is after it. The reader
    has the wait from the reply of the command it follows (`arm`, that command's `on_done`), so an answer already there at that reply is
    placed at the reply. The caller's thread does not read the page then, or it could take the answer from a message the other listeners
    are still hearing; it reads it only for what no message brings: its deadline, a closed pipe, the answer of a question. `decided()` is
    not called for a wait that ends on its deadline or with the connection: nothing the engine said decided it. `ready`, when given,
    holds the reader off until it is true; what turns it true changes the frame in the same message.

    ⛔ THE READER READS A WAIT AGAIN ONLY WHEN SOMETHING IT READS HAS CHANGED (`Lifecycle._change`): the frame it is on, `frame`, and
    with `children` a frame below it. A new write of state a wait reads calls `_change`, or the wait sleeps on to its deadline.
    """

    def __init__(self, lifecycle: "Lifecycle", frame_id: str, *, children: bool = False, timeout: Optional[float] = None,
                 deadline: Optional[Deadline] = None, decided: Optional[Callable[[], None]] = None,
                 ready: Optional[Callable[[], bool]] = None, quiet: bool = False, early: bool = False) -> None:
        self._lifecycle = lifecycle
        self.frame = frame_id
        self.children = children
        self._decided = decided
        self._ready = ready
        self.deadline = deadline or Deadline(timeout)
        self._steps = None
        self._until: Optional[Deadline] = None
        self._seconds: Optional[float] = None
        self._question: Optional[Callable] = None
        self._told = None
        self._over = False
        self._left = False
        self._value = None
        self._error: Optional[BaseException] = None
        #: A wait on a quiet, or on the frames below, needs the page's requests for as long as it lasts (`drop`).
        self._quiet = quiet
        if quiet:
            lifecycle.listen(self, ("networkIdle",))
        #: A wait on a commit or on DOMContentLoaded has the engine say them at once for as long as it lasts (`drop`).
        self._early = frame_id if early else None
        if early:
            lifecycle._signal_early(frame_id, True)

    def follow(self, steps) -> "Wait":
        """What this wait reads, set once: a second call keeps the first."""
        with self._lifecycle._cv:
            if self._steps is None:
                self._steps = steps
        return self

    def arm(self, reply=None) -> None:
        """The `on_done` of the command this wait follows: from that reply on the reader answers it, and reads it now. A command that
        failed arms nothing: its error is raised to whoever sent it."""
        if reply is not None:
            try:
                reply.outcome()
            except Exception:  # noqa: BLE001 - raised to the thread that sent the command
                return
        with self._lifecycle._cv:
            self._hand_to_the_reader()
            self.heard()

    def look(self) -> None:
        """For a wait the reader does not have, nothing sent for it or its command failed, which may be over already: read it once on
        the caller's thread, and leave it to the reader if it is not."""
        with self._lifecycle._cv:
            if not self._over and self._question is None and self not in self._lifecycle._watches:
                self._resume()
                self._hand_to_the_reader()

    def _hand_to_the_reader(self) -> None:
        watches = self._lifecycle._watches
        if self._decided is not None and not (self._over or self._left or self._question) and self not in watches:
            watches.append(self)

    def _resume(self) -> None:
        told, self._told = self._told, None
        try:
            item = self._steps.send(told)
        except StopIteration as end:
            self._over, self._value = True, end.value
        except Exception as failure:  # noqa: BLE001 - it is the wait's answer, and the reader outlives it
            self._over, self._error = True, failure
        else:
            if callable(item):
                self._question = item
            else:
                self._until, self._seconds = item

    def heard(self) -> None:
        """The reader's side, under the lock: answer the wait if what has been heard decides it."""
        lifecycle = self._lifecycle
        if self not in lifecycle._watches or (self._ready is not None and not self._ready()):
            return
        self._resume()
        if self._over or self._question is not None:
            lifecycle._watches.remove(self)
            lifecycle._cv.notify_all()
            if self._over and not lifecycle._gone and not isinstance(self._error, TimeoutError):
                self._decided()

    def result(self):
        """Wait for the answer, on the caller's thread, and give it or raise it."""
        lifecycle = self._lifecycle
        cv = lifecycle._cv
        sleeping = waiting.Sleeps(cv)
        try:
            with cv:
                while not self._over:
                    if self._question is not None:
                        cv.release()
                        try:
                            told = self._question()
                        finally:
                            cv.acquire()
                        self._question, self._told = None, told
                        self._resume()
                        self._hand_to_the_reader()
                        # A new one: the next sleep says the wait again, after the question's reply.
                        sleeping = waiting.Sleeps(cv)
                        continue
                    if self._decided is None or lifecycle._gone or (self._until or self.deadline).passed():
                        self._resume()
                        if self._over or self._question is not None:
                            continue
                    sleeping.sleep(self._seconds if self._decided is None else (self._until or self.deadline).left())
                if self._error is not None:
                    raise self._error
                return self._value
        finally:
            self.drop()

    def drop(self) -> None:
        """The caller leaves the wait: the reader reads it no more, and a reply still to come arms nothing."""
        with self._lifecycle._cv:
            self._left = True
            if self in self._lifecycle._watches:
                self._lifecycle._watches.remove(self)
            quiet, self._quiet = self._quiet, False
            early, self._early = self._early, None
        if quiet:
            self._lifecycle.listen(self, ())
        if early is not None:
            self._lifecycle._signal_early(early, False)

    def __enter__(self) -> "Wait":
        return self

    def __exit__(self, *exc) -> None:
        self.drop()


class Lifecycle:
    """Follows a single page. Hooks into a `Connection`'s events."""

    def __init__(self, connection, session: str):
        self.c = connection
        self.session = session
        #: How many waits on each frame want its signals at once, and the lock that keeps that count and what the engine
        #: was told in one order. Never taken under `_cv`.
        self._early: dict = {}
        self._early_lock = threading.Lock()
        self.frames: dict = {}
        # The frames that left (detached, or dropped at a commit above them): a late event of one makes no frame.
        self._left_frames: set = set()
        self.main_frame: Optional[str] = None
        self.ready = False
        #: The requests in flight, as Playwright keeps them: a map from request id to the frame that owns it and the
        #: navigation it belongs to, not a count. A count has no way to forget a request whose end never comes (a
        #: beacon cancelled with the page, a request closed before the client answered it): one such request kept
        #: `networkidle` away from every later document of a page that is reused. See `_forget_requests`.
        self._open: dict = {}
        #: The handshakes of web sockets: none of them is a request in flight, and the end of one is nothing.
        self._socket_handshakes: set = set()
        #: The session's ONE memory of which requests are its favicon: this
        #: lifecycle feeds it, a page's server asks it (`favicon.py`).
        self.favicons = FaviconRequests()
        # Where each navigation's document request went: the last URL of its
        # chain, redirects included (`Network.requestWillBeSent` carries the
        # navigationId for a main document and its redirects). `goto` checks
        # its commit against it (`_check_landed`). Bounded: the oldest go.
        self._went = {}
        # Every hop of each navigation's document request and how it ended, for `_successor`. Bounded as `_went`.
        self._hops = {}
        self._hop_of: dict = {}
        self._last_activity = time.monotonic()
        #: The last moment more than two requests were in flight, which is
        #: where networkidle2's quiet is measured from.
        self._last_crowded = self._last_activity
        self._cv = threading.Condition()
        #: What each holder listens to on this page (`listen`), what the context listens to (`context_listens`), and the union of
        #: the holders' events the engine was last told.
        self._listeners: dict = {}
        self._context_listens: frozenset = frozenset()
        self._page_told: frozenset = frozenset()
        #: Whether the engine reports this page's requests, so that a quiet can be judged (`_settle`). Raised by the engine's reply
        #: to the command that turns the observation on, or by a context that listens.
        self._observing = False
        #: The commands of `listen`, numbered, and the last that turned the observation off: an older reply turns nothing on.
        self._listen_sent = 0
        self._listen_off = 0
        #: Orders the computing and the writing of `Page.setListenedEvents`. Never taken under `_cv`.
        self._listen_lock = threading.Lock()
        #: How many events have ended this page's waits, and the last one,
        #: for the waits that began before it (`Connection.end_waits_when`,
        #: which keeps the rule; `_check_alive` raises it).
        self._interruptions = 0
        self._interruption: Optional[tuple] = None
        #: The page's planned navigations not yet started: a `Page.linkClicked`
        #: "before" whose "after" has not arrived (`wait_for_action_signals`).
        self._link_clicks = 0
        #: Who hears what only this object can decide: `announce(what,
        #: frame_id, url=None)`, called UNDER the lock and BEFORE any waiter
        #: is woken, so whatever it sends upward is on its way before the
        #: answer of a wait that the same event satisfies. Set by the page
        #: once its channel exists. `what` is one of `frameAttached` (a frame
        #: id seen for the first time), `frameDetached` (a frame gone, its own
        #: detach or its parent's new document), `networkidle`,
        #: `sameDocument` and `commit` (with `name=` and `navigation=`, the
        #: commit's id or None for a document re-announced): the frame tree is
        #: this object's, and a client that keeps frames of its own builds and
        #: retires them from these alone.
        self.announce = None
        #: Whether a silence check is pending on the connection's clock (`DeadlineClock`). See `_settle`.
        self._settle_pending = False
        #: The connection's one thread of deadlines, taken HERE (never on the reader, which only writes a deadline into it).
        self._clock = connection.deadlines()
        #: The connection has ended (`_on_close`): no event will come, and a
        #: wait - with a limit or without one - says so instead of waiting.
        self._gone = False
        #: The page this follows went away (`detach`): no event will come for it, and a wait says so instead of waiting.
        self._detached = False
        #: The waits the reader answers (`Wait` with `decided`).
        self._watches: list = []
        #: What changed that a wait reads since the reader last read them: the frames (`_change`), and the frames above those, which a
        #: wait on the frames below (`children`) reads too.
        self._changed: set = set()
        self._changed_above: set = set()
        #: Raised from the moment a message of the page is applied (`_on_event`) until every listener has heard it
        #: (`_heard_by_all`): in between, the clock of the silence answers no wait (`_settle_later`).
        self._hearing = False
        # ⛔ REGISTERED, NOT CHAINED, and the difference is not style: this
        # used to capture the previous `on_event` and install a closure over
        # it, so every page added a nested call to the delivery of every
        # event. The registry delivers to each subscriber in turn, which is
        # also why nothing here has to remember to pass the event on - the
        # observer that a chain could silence by forgetting one line cannot
        # be silenced by a list.
        connection.add_listener(self._route)
        connection.add_listener(self._heard_by_all, last=True)
        connection.add_close_listener(self._on_close)

    def _route(self, method: str, params: dict,
               event_session: Optional[str]) -> None:
        if event_session == self.session:
            self._on_event(method, params)

    def _heard_by_all(self, method: str, params: dict,
                      event_session: Optional[str]) -> None:
        """After every other listener of a message (`add_listener(last=True)`): the page's own has said upward what the event did,
        so a wait answered here is answered after it."""
        if self._hearing or self._changed:
            # ⛔ LOWERED BEFORE THE WAITS ARE LOOKED FOR, with or without them: what the clock left in `_changed` is for a wait taken
            # before this line, which the look below sees; a wait taken later reads the quiet itself.
            self._hearing = False
            if self._watches:
                with self._cv:
                    self._judge_changed()

    def _judge_changed(self) -> None:
        """Read again the reader's waits on what changed since they were last read. Under the lock."""
        changed, above = self._changed, self._changed_above
        self._changed, self._changed_above = set(), set()
        self._judge(changed, above)

    def _change(self, frame_id: Optional[str]) -> None:
        """Something a wait on `frame_id` reads has changed: the reader reads it again once the message is heard (`_judge`). Under the
        lock, and before a frame that leaves is dropped, the frames above it being read from it."""
        if self._watches:
            self._changed.add(frame_id)
            self._above(frame_id, self._changed_above)

    def _above(self, frame_id: Optional[str], found: set) -> None:
        """Add to `found` the frames above `frame_id`."""
        f = self.frames.get(frame_id)
        while f is not None and f.parent and f.parent not in found:
            found.add(f.parent)
            f = self.frames.get(f.parent)

    def _judge(self, changed: Optional[set] = None, above: set = frozenset()) -> None:
        """Read again the reader's waits on a frame of `changed`, and those on a frame of `above` that wait for the frames below it too
        (`_children_behind`: the only way a frame's state reaches another frame's wait). Every one when `changed` is None, the page
        being gone."""
        for wait in list(self._watches):
            if changed is None or wait.frame in changed or (wait.children and wait.frame in above):
                wait.heard()

    def detach(self, *, judge: bool = True) -> None:
        """Stop listening. Called when the page this follows goes away.

        That ends the waits the reader answers, here. ``judge=False`` leaves them to `judge`, for a caller that has news of its own
        to send before their answers (the page's `close`)."""
        self.c.remove_listener(self._route)
        self.c.remove_listener(self._heard_by_all)
        self.c.remove_close_listener(self._on_close)
        with self._cv:
            self.announce = None
            self._clock.cancel(self)
            self._settle_pending = False
            # A wait on this page, with or without a limit, ends now (a page closed before it was ready, a target that went away).
            self._detached = True
            if judge:
                self._judge()
            self._cv.notify_all()

    def judge(self) -> None:
        """What `detach(judge=False)` left: answer the waits the page's end decides."""
        with self._cv:
            self._judge()

    def _on_close(self) -> None:
        with self._cv:
            self._gone = True
            self._cv.notify_all()

    def _check_alive(self, waiting_for: str,
                     began: Optional[int] = None) -> None:
        """Raise if the connection ended: what is awaited can no longer come.
        Called under the lock, after the wait's own condition, so a wait
        already satisfied answers rather than raising.

        And raise `Interrupted` when an event that ends this page's waits
        arrived after the wait began (`began`, the count it read then): the
        dialog that ends Marionette's navigation wait (`navigate.sys.mjs`,
        `onPromptOpened`), for the client that asked for it."""
        if self._gone:
            raise TargetClosedError(
                "the browser closed while waiting for %s" % waiting_for)
        if self._detached:
            raise TargetClosedError(
                "the page was closed while waiting for %s" % waiting_for)
        if began is not None and self._interruptions != began:
            raise Interrupted(*self._interruption)

    def frame(self, frame_id: str):
        """The frame with this id, or None.

        ⛔ HERE AND NOT AT THE CALLER, because how frames are kept is this
        object's business. Callers used to reach in with
        `self.lifecycle.frames.get(id)` - two of them - and each one of those
        also asserted that `frames` is a dict keyed by id. `_frame()` below
        CREATES one when it is missing, which is right for an event arriving
        for a frame we never saw attach and wrong for a caller that only wants
        to look: the two readings need two names.
        """
        return self.frames.get(frame_id)

    # ── what is listened to ─────────────────────────────────────────────────
    def listen(self, holder, events) -> None:
        """The whole set of events `holder` listens to on this page; empty, it lets go. The engine is told the union of the
        holders when it changes, without waiting for its reply: a command sent after is processed after. Not to be called
        with `_cv` held."""
        with self._listen_lock:
            with self._cv:
                if events:
                    self._listeners[holder] = frozenset(events)
                else:
                    self._listeners.pop(holder, None)
                wanted = frozenset().union(*self._listeners.values())
                if wanted == self._page_told or self._gone or self._detached:
                    return
                was, now = self._watched(self._page_told), self._watched(wanted)
                self._page_told = wanted
                self._listen_sent += 1
                number = self._listen_sent
                if not now:
                    self._observing = False
                    self._listen_off = number
            try:
                self.c.send_async("Page.setListenedEvents", {"events": sorted(wanted)}, session=self.session,
                                  on_done=functools.partial(self._listened, number) if now and not was else None)
            except TargetClosedError:
                pass  # the page or the browser is gone: whoever waits on it hears that

    def _engine_has_early_signals(self) -> bool:
        """Whether the browser of this connection has `Page.setEarlySignals`: the connection says its version, so no
        caller can leave it out. ⛔ A connection that does not say it is an error, never a browser without the command:
        every wait would then ask for nothing, and nothing would say so."""
        version = getattr(self.c, "browser_version", None)
        major = str(version or "").split(".")[0]
        if not major.isdigit() or int(major) == 0:
            raise RuntimeError("the connection does not say the version of its browser (%r), so whether to send "
                               "Page.setEarlySignals cannot be decided" % (version,))
        return int(major) >= EARLY_SIGNALS_FIREFOX

    def _signal_early(self, frame_id: str, wanted: bool) -> None:
        """A wait on a commit or on DOMContentLoaded of `frame_id` began (`wanted`) or ended. The engine is told when the
        first one begins and when the last one ends, and its reply is not waited for."""
        if not self._engine_has_early_signals():
            return
        with self._early_lock:
            held = self._early.get(frame_id, 0)
            left = held + 1 if wanted else held - 1
            if left:
                self._early[frame_id] = left
            else:
                self._early.pop(frame_id, None)
            if held and left:
                return
            try:
                self.c.post("Page.setEarlySignals", {"frameId": frame_id, "enabled": wanted},
                            session=self.session, on_done=_early_replied)
            except TargetClosedError:
                pass  # the page or the browser is gone: whoever waits on it hears that

    def context_listens(self, events) -> None:
        """What the page's context listens to. Nothing is sent: the context has told the engine (`Browser.setListenedEvents`),
        and this page's quiets are judged accordingly."""
        with self._cv:
            self._context_listens = frozenset(events)
            if not self._watched(self._page_told):
                self._observing = False
            elif not self._observing and not _NETWORK_EVENTS.isdisjoint(self._context_listens):
                self._observe(False)
                self._cv.notify_all()

    def _watched(self, page_events: frozenset) -> bool:
        """Whether the engine reports the page's requests with `page_events` listened to on the page."""
        return not _NETWORK_EVENTS.isdisjoint(page_events | self._context_listens)

    def _listened(self, number: int, reply) -> None:
        """The reply of the command `number`, which turned the observation on, on the reader. `quietMs` is the longest quiet the
        page has had since its document arrived."""
        try:
            quiet = (reply.outcome()[0] or {}).get("quietMs") or 0
        except Exception:  # noqa: BLE001 - interrupted by a dialog, the engine takes the command all the same
            quiet = 0
        with self._cv:
            if number < self._listen_off or self._observing or self._gone or self._detached:
                return
            self._observe(quiet >= IDLE_QUIET * 1000)
            self._judge()
            self._cv.notify_all()

    def _observe(self, been_quiet: bool) -> None:
        """The engine reports the page's requests from here on: the quiets are counted from now, and those the page has had while
        nobody listened (`been_quiet`) are given at once. Under the lock."""
        self._observing = True
        self._last_activity = self._last_crowded = time.monotonic()
        if been_quiet:
            for state in _QUIETS:
                for f in list(self.frames.values()):
                    if "load" in f.states and state not in f.states:
                        f.states.add(state)
                        self._tell(state, f.id)
                        self._change(f.id)
                    elif "load" not in f.states and f.over:
                        f.idle_over.add(state)
                        self._change(f.id)
        for given in self._settle():
            self._change(given)

    # ── event intake ────────────────────────────────────────────────────────
    def _on_event(self, method: str, p: dict) -> None:
        with self._cv:
            self._hearing = True
            if self.c.ends_waits(self.session, method, p):
                self._interruptions += 1
                self._interruption = (method, p)
                for wait in self._watches:
                    self._change(wait.frame)
                self._cv.notify_all()
            f = self._apply(method, p)
            for given in self._settle():
                self._change(given)
            if f is not None or method.startswith("Network.") or method == "Page.ready":
                self._cv.notify_all()

    def _settle(self) -> list:
        """Give networkidle to every frame whose document has loaded, once the
        network has been quiet for IDLE_QUIET. Called under the lock.

        ⛔ networkidle IMPLIES `load`, THE WAY `load` IMPLIES
        `domcontentloaded`. The request counter is page-wide and knows nothing
        about documents. With a `beforeunload` listener on the page being
        left, Firefox sends `navigationStarted` BEFORE the new document's
        request: the counter is zero and has been quiet for seconds - the OLD
        page's silence. Measured 2026-10-03 leaving a production single-page
        login app: `goto(..., "networkidle")` returned in 78 ms with no
        Response, still on the old page. `load` is cleared on
        `navigationStarted`, so requiring it measures the quiet on the frame's
        current document.

        ⛔ AND IT IS BORN ON A SILENCE DEADLINE, when NOTHING happens, so no
        event can deliver it: the connection's clock does (`DeadlineClock`: one
        thread for every page of the connection, started before the first
        event; a thread started here would be started ON THE READER, and
        `Thread.start` waits for the new thread to run), one check at a time
        per page. A check that finds activity since it was scheduled schedules
        the remainder.

        Once given it stays until the next document, as in Playwright: a
        request the page makes later does not take it back.

        Nothing is judged while the engine does not report the requests (`_observing`): no request would read as quiet.

        Returns the ids of the frames it gave a quiet to.
        """
        if not self._observing:
            return []
        now = time.monotonic()
        later = None
        given = []
        # The two quiets: networkidle counts from the last request event of
        # any kind with nothing in flight, networkidle2 from the last moment
        # more than two were in flight.
        for state, most, since in (("networkidle", 0, self._last_activity),
                                   ("networkidle2", 2, self._last_crowded)):
            waiting = [f for f in self.frames.values()
                       if "load" in f.states and state not in f.states]
            # A document over without `load` gets the same quiet, apart: it
            # closes a wait on the frames below and is told to nobody.
            ended = [f for f in self.frames.values()
                     if "load" not in f.states and f.over
                     and state not in f.idle_over]
            if not (waiting or ended) or len(self._open) > most:
                continue
            quiet_for = now - since
            if quiet_for < IDLE_QUIET:
                left = IDLE_QUIET - quiet_for
                later = left if later is None else min(later, left)
                continue
            for f in waiting:
                f.states.add(state)
                self._tell(state, f.id)
            for f in ended:
                f.idle_over.add(state)
            given += [f.id for f in waiting + ended]
            self._cv.notify_all()
        if later is not None and not self._settle_pending:
            self._settle_pending = True
            self._clock.set(self, later, self._settle_later)
        return given

    def _settle_later(self) -> None:
        with self._cv:
            self._settle_pending = False
            for given in self._settle():
                self._change(given)
            # With a message of the page in the reader's hands, a wait answered now would be answered before the listeners still to
            # hear it: the reader reads what the quiet gave after them (`_heard_by_all`).
            if not self._hearing:
                self._judge_changed()

    def _apply(self, method: str, p: dict):
        if method == "Page.ready":
            self.ready = True
            return None

        if method == "Page.linkClicked":
            # The engine pairs every "before" with one "after", sent when the
            # planned navigation starts or is cancelled (nsDocShell's
            # NotifyJugglerLinkClick); the floor is for an engine that does not.
            if p.get("phase") == "before":
                self._link_clicks += 1
            elif self._link_clicks:
                self._link_clicks -= 1
            self._cv.notify_all()
            return None

        if method == "Page.frameAttached":
            # ⛔ A FRAME ID ALREADY KNOWN IS THE SAME FRAME, RE-ANNOUNCED, and
            # it keeps everything it knows. A navigation that moves the frame
            # to another content process brings up a new PageAgent there, which
            # announces the frames it holds (`PageAgent`'s constructor) and
            # re-sends the navigation in flight; the old process says nothing.
            # Measured 2026-10-12 on firefox-41: our own `goto` re-announces
            # the main frame before its commit, and a page that replaces itself
            # from script after `load` re-announces it again. Building a new
            # Frame here threw away the history `Frame.outcome` reads, so
            # a `goto` waiting for a state its document never reached (that
            # document was replaced) waited for the timeout: networkidle 12 in
            # 12 on a local page, domcontentloaded on a loaded host where the
            # events arrive together (invisible_dots, 45 s). Playwright keeps
            # the same object for the same reason ("retain frame identity on
            # cross-process navigation").
            fid = p["frameId"]
            parent = p.get("parentFrameId")
            self._left_frames.discard(fid)
            f = self.frames.get(fid)
            if f is None:
                f = self.frames[fid] = Frame(fid, parent)
                self._tell("frameAttached", fid)
            else:
                f.parent = parent
            if parent is None:
                self.main_frame = fid
            return f

        if method == "Page.frameDetached":
            # The whole subtree is removed, not just the one node: an
            # orphaned child would be left answering for a frame that no
            # longer exists.
            self._retire(p["frameId"], itself=True)
            return None

        if method == "Page.navigationStarted":
            f = self._frame(p["frameId"])
            if f is None:
                return None
            nav = p["navigationId"]
            held = f.empty_answer
            if held and nav != held["nav"]:
                if nav == held["page"]:
                    return f
                # The engine's own error page starts a navigation of its own, with no request: it is held until it
                # commits, so whoever waits on the answered navigation is not taken off it.
                if held["page"] is None and nav not in self._hops:
                    held["page"], held["place"] = nav, self.c.delivered
                    return f
                self._release_empty_answer(f)
            self._start_navigation(f, nav, self.c.delivered)
            # ⛔ The states stay: they are the COMMITTED document's, and the
            # commit is what replaces them (Playwright's `_onClearLifecycle`).
            # Cleared here too, a `location.replace` started by `load` erased
            # `domcontentloaded` in the millisecond the engine delivered it,
            # before the goto waiting for it had read it (F295). A wait anchored
            # on a navigation does not read the old document's states:
            # `Frame.outcome` wants its own commit first.
            return f

        if method == "Page.navigationCommitted":
            # ⛔ A NEW DOCUMENT HAS NONE OF THE OLD ONE'S FRAMES. The engine does
            # not say so when the navigation moved the frame to another process
            # (the old process is simply left), nor after a back-forward cache
            # restore: measured 2026-10-12 on firefox-41, an iframe stayed here
            # for the rest of the session after its parent navigated away, and
            # the client's `page.frames` grew by the stale child and a repeated
            # main frame at every such navigation. The children a frame has when
            # it commits belong to the document being replaced; the new
            # document's attach after. Playwright retires them at the same
            # moment (`frameCommittedNewDocumentNavigation`).
            f = self._frame(p["frameId"])
            if f is None:
                return None
            self._change(f.id)
            nav = p.get("navigationId")
            held, error_page = f.empty_answer, False
            if held and nav is not None:
                if nav == held["page"] and p.get("url", "").split("#", 1)[0] == held["url"].split("#", 1)[0]:
                    # Only an empty body is given way to the error page: the page itself says the body was empty,
                    # whatever the length of the request said (a compressed empty body has one), and whether or not
                    # the empty document committed first. The engine drops the body it held, so a client asks
                    # `answered_empty`.
                    hops = self._hops.get(held["nav"])
                    if hops:
                        hops[-1]["answered_empty"] = True
                    if held["committed"]:
                        # The empty document already announced gives way to the error page: the same navigation,
                        # told once. Only its `load` is still to say.
                        f.empty_answer, f.error_page = None, True
                        self._last_activity = self._last_crowded = time.monotonic()
                        return f
                    # The error page of the answered navigation is that navigation's document.
                    nav, error_page, f.empty_answer = held["nav"], True, None
                elif nav == held["nav"]:
                    if held["finished"]:
                        # The request ended well: the empty document commits first and the error page comes after.
                        held["committed"] = True
                    else:
                        f.empty_answer = None
                else:
                    self._release_empty_answer(f)
            # ⛔ Only a NEW document retires them. A commit without an id, or
            # the id this frame committed last, is the same document
            # re-announced (below): its children are still its own, and
            # nothing would attach them again (a goto to the same URL of an
            # a-b-a page ended with 2 frames of 3).
            if nav is not None and (not f._commits or f._commits[-1][1] != nav):
                self._retire(p["frameId"], itself=False)
            if nav is not None:
                self._forget_requests({f.id}, keep_navigation=nav)
            f.url = p.get("url", f.url)
            # The frame's name (the iframe's `name`, or its `id`), which the
            # engine sends with every commit and pyppeteer's `frame.name` reads.
            f.name = p.get("name", f.name)
            # Without an id it is a document already committed, re-announced
            # by a new PageAgent (its constructor), not a new one.
            if nav is not None:
                f.navigation = nav
                f._begins(nav)
                f._commits.append((self.c.delivered, nav, f.url))
                f._moves_at_commits.append(f.same_document)
                # The document request of this navigation failed (below):
                # Firefox commits the empty document before it reports such a
                # stop, so this commit aborts the navigation.
                if nav in f.failed_document:
                    f.aborted.setdefault(nav, f.failed_document.pop(nav))
                # A new document's states start HERE. Cleared at the start
                # only, an event of the document being left that arrived
                # between our start and our commit - its `load`, when our
                # navigation stops its loads - counted for ours, and
                # goto(until="load") could answer before our document loaded
                # (C7 of the event-filter audit, [B302]). Playwright clears
                # the lifecycle at the commit too.
                f.states = set()
                f.idle_over = set()
                f.error_page = error_page
                # Its quiet starts here too, as Playwright's idle timer restarts at the commit (`_onClearLifecycle`):
                # the silence before it (a process swap after the parent ended the request) is not this document's.
                self._last_activity = self._last_crowded = time.monotonic()
            f.states.add("commit")
            # Announced HERE, as `sameDocument` is: the page's `navigated` goes
            # up before a wait this commit ends is answered. ⛔ Sent from the
            # page's own listener, which runs after this one, it raced a
            # click's answer: from Firefox 157 click() waits for the commit
            # of the navigation it planned, and `page.url` read right after
            # it still named the page it had left (2026-10-27).
            self._tell("commit", f.id, f.url, name=f.name, navigation=nav)
            return f

        if method == "Page.navigationAborted":
            f = self._frame(p["frameId"])
            if f is None:
                return None
            self._change(f.id)
            nav, text = p["navigationId"], p.get("errorText", "aborted")
            named = p.get("httpsFirstFallbackNavigationId")
            held = f.empty_answer
            if held and nav == held["nav"]:
                if text in _EMPTY_ANSWER and not named:
                    # The server answered: the navigation is not lost, its document is the error page that follows.
                    held["abort"] = text
                    f.failed_document.pop(nav, None)
                    return f
                f.empty_answer = None
            elif held and nav == held["page"]:
                if text in _EMPTY_ANSWER:
                    # In a frame below, the error page is told as an abort of its own navigation, never as a commit.
                    return self._apply("Page.navigationCommitted",
                                       {"frameId": f.id, "navigationId": nav, "url": held["url"]})
                self._release_empty_answer(f)
            if text in _EMPTY_ANSWER:
                if nav not in self._hops:
                    # A frame below again, with no answer at all: the abort names the error page's navigation, and the
                    # one whose request failed would be left to wait.
                    for failed in list(f.failed_document):
                        f.aborted.setdefault(failed, f.failed_document.pop(failed))
                # No answer: the request knows why better than the abort does (a proxy that refused the tunnel).
                text = self._request_error(nav) or text
            f.aborted[nav] = text
            # The engine's abort decides, with its own fall back.
            f.failed_document.pop(nav, None)
            if named:
                f._named[nav] = named
            return f

        if method == "Page.sameDocumentNavigation":
            f = self._frame(p["frameId"])
            if f is None:
                return None
            self._change(f.id)
            f.url = p.get("url", f.url)
            f.same_document += 1
            # ⛔ No clearing here: it is the same document.
            # Announced HERE, under the lock and before `_on_event` wakes a
            # waiter, so the page's `navigated` is on its way up before the
            # answer of a `goto` waiting for this very event.
            self._tell("sameDocument", f.id, f.url)
            return f

        if method == "Page.eventFired":
            f = self._frame(p["frameId"])
            if f is None:
                return None
            name = p.get("name")
            had = len(f.states)
            if name == "load":
                f.states.add("load")
                if f.empty_answer and f.empty_answer["committed"]:
                    # The document loaded: the engine shows no error page over it.
                    self._release_empty_answer(f)
                # ⛔ A document's `load` waits for the frames below it: what
                # had started loading there is finished, loaded or stopped.
                for c in self.frames.values():
                    if c.started_loading and self._descendants(c.id, f.id):
                        if c.ended_by_load is None:
                            self._change(c.id)
                        c.ended_by_load = self.c.delivered
                # `load` implies `domcontentloaded`: if an unexpected event
                # order meant the second one never arrived, whoever is
                # waiting for it would be stuck in front of a page that is
                # already loaded.
                f.states.add("domcontentloaded")
            elif name == "DOMContentLoaded":
                f.states.add("domcontentloaded")
                # The engine's error page sends no `load`: the answer it stands for is complete.
                if f.error_page:
                    f.states.add("load")
            if len(f.states) != had:
                self._change(f.id)
            return f

        # The browser's own favicon request is not one of the page's requests
        # in flight (`favicon.py`): networkidle does not wait for it.
        if method.startswith("Network.") and self.favicons.see(method, p):
            return None

        if method == "Network.requestWillBeSent" and p.get("method") == "OPTIONS" and not p.get("isIntercepted"):
            # ⛔ AS PLAYWRIGHT'S OWN SERVER (ffNetworkManager `_onRequestWillBeSent`: `if (event.method === "OPTIONS" &&
            # !event.isIntercepted) return;`): an OPTIONS request that no route holds is a CORS preflight the browser makes
            # for the page. The page's frame never learns of it, so `networkidle` does not count it; counting it here made
            # a page with preflighted fetches wait for requests stock Firefox ignores. Its end finds no request and is nothing.
            return None

        if method == "Network.requestWillBeSent" and p.get("cause") == "TYPE_WEBSOCKET":
            # ⛔ AS PLAYWRIGHT'S OWN SERVER (ffNetworkManager `_onRequestWillBeSent`): the handshake of a web socket is not
            # one of the page's requests, so `networkidle` does not count it and its end restarts no quiet. Counted, a
            # server that never answered it kept `networkidle` away for good.
            self._socket_handshakes.add(p.get("requestId"))
            return None

        if method in ("Network.requestFinished", "Network.requestFailed") and p.get("requestId") in self._socket_handshakes:
            self._socket_handshakes.discard(p.get("requestId"))
            return None

        if method == "Network.requestWillBeSent":
            nav = p.get("navigationId")
            frame_id = p.get("frameId")
            replaced = p.get("redirectedFrom")
            if replaced:
                # The hop replaces the request it redirects (the engine may never end the old id), in the same frame.
                old = self._open.pop(replaced, None)
                if old and not frame_id:
                    frame_id = old[0]
            if nav:
                self._record_went(nav, p.get("url"))
                self._record_hop(nav, p, frame_id or self.main_frame)
                self._change(frame_id or self.main_frame)
                holder = self.frames.get(frame_id or self.main_frame)
                # A request of its own: the held navigation was a real one, not the error page.
                if holder and holder.empty_answer and holder.empty_answer["page"] == nav:
                    self._release_empty_answer(holder)
                elif holder and holder.empty_answer and holder.empty_answer["nav"] == nav:
                    # The same navigation asks again (an authentication retry): its answer is still to come.
                    holder.empty_answer = None
            rid = p.get("requestId")
            # Playwright drops a request whose frame it does not have: a beacon sent at `pagehide` is announced after
            # its frame left, no end ever comes for it, and held here it would keep `networkidle` away for good.
            if rid is not None and frame_id not in self._left_frames:
                self._open[rid] = (frame_id, nav)
            # A request told late happened while nobody listened: it breaks no silence now.
            if not p.get("late"):
                self._last_activity = time.monotonic()
                if len(self._open) > 2:
                    self._last_crowded = self._last_activity
        elif method == "Network.responseReceived":
            hop = self._hop_of.get(p.get("requestId"))
            if hop is not None:
                hop["status"] = p.get("status")
                hop["compressed"] = any((h.get("name") or "").lower() == "content-encoding"
                                        for h in p.get("headers") or ())
                self._change(hop["frame"])
        elif method in ("Network.requestFinished", "Network.requestFailed"):
            hop = self._hop_of.get(p.get("requestId"))
            if hop is not None and method == "Network.requestFailed":
                hop["failed"] = True
                hop["error"] = p.get("errorCode")
                self._change(hop["frame"])
            if len(self._open) > 2 and not p.get("late"):
                self._last_crowded = time.monotonic()
            # An end for a request not held is nothing: a response without its request does arrive for real (a load
            # that started before we hooked in), an end can come twice, and a request may already have been forgotten
            # with its document. It can neither close another request nor make the count negative.
            ended = self._open.pop(p.get("requestId"), None)
            if ended is not None:
                owner = self.frames.get(ended[0])
                # A document that is over closes a wait on the frames below once it fetches nothing (`_children_behind`).
                if owner is not None and owner.over:
                    self._change(owner.id)
                if method == "Network.requestFinished":
                    self._finished_empty(*ended, hop, p.get("encodedBodySize"))
                elif not self._answered_empty(*ended, hop):
                    self._remember_failed_document(*ended, p.get("errorCode"))
            if not p.get("late"):
                self._last_activity = time.monotonic()
        return None

    def _remember_failed_document(self, frame_id: Optional[str], navigation: Optional[str],
                                  error: Optional[str]) -> None:
        """Keep the error of a document request that failed before its navigation committed.

        ⛔ AS PLAYWRIGHT'S OWN SERVER (frames.ts `_requestFailed`): a failed request of the pending document abandons
        the navigation. Firefox commits the empty document before it reports such a stop (a corrupted gzip body), so
        the engine sends no `navigationAborted` and `goto` timed out. Nothing is decided here: an HTTPS-First
        navigation that falls back fails its request too, and the engine's abort, which follows, names the successor.
        `NS_BINDING_ABORTED` is a cut request, which the engine ends itself."""
        f = self.frames.get(frame_id or self.main_frame)
        if f is None or not navigation or not error or error == "NS_BINDING_ABORTED":
            return
        if not any(committed == navigation for _, committed, _ in f._commits):
            f.failed_document[navigation] = error

    def _start_navigation(self, f: Frame, navigation: str, place: int) -> None:
        if f.navigation != navigation or navigation not in f._started:
            self._change(f.id)
        f.navigation = navigation
        f._begins(navigation)
        f._started.setdefault(navigation, place)
        f._asked_when.setdefault(navigation, f.asked)

    def _answered_empty(self, frame_id: Optional[str], navigation: Optional[str], hop: Optional[dict]) -> bool:
        """Whether the request that failed is a document the server answered, with an error status and no body.

        Playwright documents that `goto` does not raise for a valid HTTP status, 404 and 500 included, and the script
        reads `response.status`. With a body Firefox shows the server's document; with none it shows its error page
        (`browser.http.blank_page_with_error_response.enabled` is false, as retail, and a page can read the
        difference) and ends the navigation with a network error. The navigation is answered all the same: it is
        kept on its frame until the error page has taken its place."""
        if not navigation or hop is None or hop.get("error") not in _EMPTY_ANSWER or (hop.get("status") or 0) < 400:
            return False
        f = self.frames.get(frame_id or self.main_frame)
        if f is None or any(committed == navigation for _, committed, _ in f._commits):
            return False
        f.empty_answer = {"nav": navigation, "url": hop["url"], "abort": None, "page": None, "place": None,
                          "finished": False, "committed": False}
        hop["answered_empty"] = True
        return True

    def _finished_empty(self, frame_id: Optional[str], navigation: Optional[str], hop: Optional[dict],
                        size: Optional[int]) -> None:
        """The same answer without a Content-Length (chunked, ended by the close, or fulfilled by a route): the
        request ends well, the empty document commits and fires its `DOMContentLoaded`, and only then the engine
        loads its error page over it, under a navigation with no request.

        `size` is 0 for an empty body and for every fulfilled one, and a compressed empty body has a size: such a
        document is only watched, until its `load` says that nothing takes its place."""
        if not navigation or hop is None or (hop.get("status") or 0) < 400 or (size and not hop.get("compressed")):
            return
        f = self.frames.get(frame_id or self.main_frame)
        if f is None or f.navigation != navigation:
            return
        committed = any(c == navigation for _, c, _ in f._commits)
        if committed and "load" in f.states:
            return
        f.empty_answer = {"nav": navigation, "url": hop["url"], "abort": None, "page": None, "place": None,
                          "finished": True, "committed": committed}

    def answered_empty(self, request_id: str) -> bool:
        """Whether this request is a document the server answered with an error status and no body: for a client it
        is a request that finished, with an empty body. The engine ends it with `Network.requestFailed`; with no
        Content-Length it ends it well, and this is true once the error page has taken the document's place."""
        with self._cv:
            return bool(self._hop_of.get(request_id, {}).get("answered_empty"))

    def _release_empty_answer(self, f: Frame) -> None:
        """No error page took the answered navigation's place: it ends as the engine said, and the navigation held
        for the error page is one of its own."""
        held, f.empty_answer = f.empty_answer, None
        if held["abort"]:
            f.aborted.setdefault(held["nav"], held["abort"])
        if held["page"]:
            self._start_navigation(f, held["page"], held["place"])

    def _request_error(self, navigation: str) -> Optional[str]:
        """The error of `navigation`'s last request, when nothing answered it."""
        hops = self._hops.get(navigation)
        if not hops or hops[-1]["status"] is not None or hops[-1]["error"] == "NS_BINDING_ABORTED":
            return None
        return hops[-1]["error"]

    def _forget_requests(self, frame_ids, keep_navigation=None) -> None:
        """Drop the requests of these frames, except the one of `keep_navigation` (the new document's own request,
        which ends with it). A request without a frame belongs to the main frame. Called when a frame commits a new
        document and when frames leave: the requests of a document that is gone cannot hold the next one."""
        ids = set(frame_ids)
        for rid, (owner, nav) in list(self._open.items()):
            # A request of a frame this page does not have (its attach never reached us, or it left) can only be held
            # by a request whose end we will never see: it goes with the next document, as Playwright's never counted it.
            orphan = owner is not None and owner not in self.frames
            if orphan or ((owner or self.main_frame) in ids and not (keep_navigation and nav == keep_navigation)):
                del self._open[rid]

    def _tell(self, what: str, frame_id: str, url: Optional[str] = None,
              **detail) -> None:
        """Hand `what` to whoever listens (`announce`), under the lock and
        before any waiter is woken."""
        if self.announce is not None:
            self.announce(what, frame_id, url, **detail)

    def _retire(self, frame_id: str, *, itself: bool) -> None:
        """Remove `frame_id`'s descendants, and the frame too if `itself`,
        telling each one, the deepest first, the way a tree comes down."""
        gone = [k for k in self.frames
                if self._descendants(k, frame_id) or (itself and k == frame_id)]
        gone.sort(key=lambda k: -self._depth(k))
        self._forget_requests(gone)
        for k in gone:
            self._change(k)
            self.frames.pop(k, None)
            self._left_frames.add(k)
        if gone:
            # A wait on a frame that left ends on this, and `_on_event` wakes nobody for a detach.
            self._cv.notify_all()
        for k in gone:
            self._tell("frameDetached", k)

    def _depth(self, fid: str) -> int:
        depth, seen, cur = 0, set(), self.frames.get(fid)
        while cur and cur.parent and cur.parent not in seen:
            seen.add(cur.parent)
            depth += 1
            cur = self.frames.get(cur.parent)
        return depth

    def _descendants(self, fid: str, ancestor: str) -> bool:
        seen = set()
        cur = self.frames.get(fid)
        while cur and cur.parent and cur.parent not in seen:
            if cur.parent == ancestor:
                return True
            seen.add(cur.parent)
            cur = self.frames.get(cur.parent)
        return False

    def _frame(self, fid: str) -> Optional[Frame]:
        """The frame `fid` names; None for a frame that left.

        ⛔ A LATE EVENT OF A FRAME THAT LEFT IS NOT A FRAME. Its process can still
        report `navigationStarted`, a commit or a `load` after `frameDetached` (or
        after a commit above it dropped it); created again, with no parent, it was
        a ghost in the client's `page.frames` that no document holds. Playwright's
        frame manager drops the events of a frame it does not hold
        (`frameRequestedNavigation`, `frameAbortedNavigation`,
        `frameLifecycleEvent`: `if (!frame) return`).

        ⛔ BUT AN ID NEVER SEEN IS STILL A FRAME. A Lifecycle made for a page that
        is already live (the Juggler clients that attach to a page: actions,
        injected, the posix pipe) never sees the page's first `frameAttached`, and
        its first event is how it learns the main frame. Refusing those (the first
        version of this fix, 580bf80) answered "the page has not announced its main
        frame yet" to every goto of theirs: 30 e2e red on candidate #5."""
        if fid in self._left_frames:
            return None
        if fid not in self.frames:
            self.frames[fid] = Frame(fid, None)
            if self.main_frame is None:
                self.main_frame = fid
        return self.frames[fid]

    # ── waiting ─────────────────────────────────────────────────────────────
    def _reached(self, f: Frame, state: str) -> bool:
        # One rule for the four: networkidle is born in `_settle`, the
        # others at event intake, and all of them live in `f.states`.
        return state in f.states

    def _children_behind(self, f: Frame, state: str):
        """Every descendant of `f` that has started loading and has not reached
        `state`, with whether its document closes the wait without it:
        pyppeteer's `_checkLifecycle`, with puppeteer's later rule that a frame
        which never started (a lazy iframe out of view) is not waited for,
        since it never would be.

        ⛔ A STOPPED DOCUMENT NEVER SENDS `load`: a child that called
        `window.stop()` after it committed kept every such wait to its
        timeout. Such a child is over (`Frame.over`) once it is fetching
        nothing: HTML lets a `loading=lazy` iframe fetch on after its parent's
        `load`. For the two quiets it must have had them too (`_settle`).
        Until the engine reports the requests, none is known to fetch nothing."""
        quiet = state in _QUIETS
        for c in self.frames.values():
            if c.parent == f.id and c.started_loading:
                if not self._reached(c, state):
                    yield c, (c.over and self._observing and not self._fetching(c.id)
                              and (not quiet or state in c.idle_over))
                yield from self._children_behind(c, state)

    def _fetching(self, frame_id: str) -> bool:
        return any(owner == frame_id for owner, _ in self._open.values())

    def mark(self, frame_id: str) -> "NavigationMark":
        """Where `frame_id` stands now: its current navigation, and how many
        same-document navigations it has had. Taken BEFORE a command that
        navigates, it is what `wait_for_new_navigation` waits to move; taken
        after, it could already include the navigation it is meant to see."""
        with self._cv:
            f = self.frames.get(frame_id)
            if f is None:
                return NavigationMark(None, 0, self._interruptions)
            return NavigationMark(f.navigation, f.same_document,
                                  self._interruptions, len(f._commits),
                                  f.asked, self.c.delivered)

    def wait_for_new_navigation(self, frame_id: str, since: "NavigationMark",
                                state: Optional[str] = "load",
                                timeout: Optional[float] = 30.0, *,
                                replaced: str = "raise",
                                children: bool = False,
                                new_document: bool = False) -> Optional[str]:
        """Wait for the frame's next navigation after the mark `since`, and
        answer with the id of the new document's navigation, or None when the
        next navigation stayed in the same document. `replaced` and `children`
        as in `wait_for_state`; with `replaced="follow"` the answer is the
        document the wait ended on. With `new_document` only a new document
        answers.

        ⛔ THE NEW DOCUMENT IS THE FIRST ONE COMMITTED AFTER THE MARK, as in
        upstream Playwright (`_waitForNavigation`), not the first navigation
        started. A navigation can start and give its
        place to another before it commits: a `reload` of an error page starts
        two, and only the second commits (Firefox 77 on Windows, offline).
        Anchored on the first, the command raised "interrupted by another
        navigation" where Playwright answers. A navigation that ends with no
        document (a download, a 204, a failure) is the frame's current one,
        aborted, and decides the wait at once.

        ⛔ A SAME-DOCUMENT NAVIGATION ENDS THE WAIT AT ONCE (B290). History has
        same-document entries - a hash, a `pushState` - and going to one starts
        no navigation: there is no id and no document to load. Until 41.38.0
        this waited only for a navigation id, so `go_back` to a hash entry
        waited out its whole timeout and raised, in all three clients, where
        Playwright and pyppeteer answer null at once (their navigation watchers
        complete on `navigatedWithinDocument`) and Marionette ends its wait on
        `hashchange` and `popstate`. The frame counts those navigations
        (`Page.sameDocumentNavigation`), so the mark carries the count.

        The first of the two decides: a same-document navigation reported after
        the new document's commit is that document moving (a router's
        `replaceState` as it boots), and the answer is the document.

        ⛔ A `reload` PASSES `new_document`, as Playwright's `reload` requires
        one (`requiresNewDocument`; `goBack` and `goForward` do not). A reload
        always loads a document, so a `pushState` or a hash change of the page
        being left - in `beforeunload`, in `pagehide`, in a timer while the
        response is on its way - decides nothing. It ended the wait, and the
        command answered before the load.

        With `state` None the answer comes when the next navigation
        has started, which is what Selenium's "none" strategy waits for.

        ⛔ THE ID IS RETURNED BECAUSE ONLY THIS FUNCTION KNOWS IT. The caller
        needs it to answer `reload` / `go_back` with a Response, and reading
        the frame's current navigation afterwards would be a different value
        the moment the page navigates on its own. It is computed here anyway.

        ⛔ THIS IS THE HISTORY CASE, AND WITHOUT IT `go_back` IS A NO-OP THAT
        REPORTS SUCCESS. `Page.goBack` answers `{success: true}` the moment the
        browser accepts the request, not when the new document is loaded. Wait
        for `load` at that instant and it is already set - by the document you
        are navigating AWAY from - so the wait returns immediately and the next
        read sees the old page.

        Measured on 2026-08-27: `go_back()` from the second page, then
        `title()`, answered "second". The states were right, the document was
        not, and nothing raised.

        `goto` does not need this because `Page.navigate` hands back the
        navigationId to wait on. History gives no id, so the only thing to
        anchor on is what the frame does after the mark.
        """
        return self.new_navigation_wait(
            frame_id, since, state, timeout, replaced=replaced,
            children=children, new_document=new_document).result()

    def new_navigation_wait(self, frame_id: str, since: "NavigationMark",
                            state: Optional[str] = "load",
                            timeout: Optional[float] = 30.0, *,
                            replaced: str = "raise", children: bool = False,
                            new_document: bool = False,
                            decided: Optional[Callable[[], None]] = None) -> Wait:
        """`wait_for_new_navigation` as a `Wait`. With `decided`, it is made before the command that navigates, and its `arm` is that
        command's `on_done`."""
        wait = Wait(self, frame_id, children=children, timeout=timeout, decided=decided,
                    quiet=state is not None and (children or state in _QUIETS), early=state in _EARLY)
        return wait.follow(self._moved_steps(wait, frame_id, since, state,
                                             timeout, replaced, children,
                                             new_document))

    def _moved_steps(self, wait: Wait, frame_id: str, since: "NavigationMark",
                     state: Optional[str], timeout: Optional[float],
                     replaced: str, children: bool, new_document: bool):
        deadline = wait.deadline
        # Where `Frame.outcome` starts counting documents, when not from the
        # navigation's own start.
        after = None
        while True:
            f = self.frames.get(frame_id)
            started = f is not None and f.navigation != since.navigation
            committed = (f.committed_after(since.commits)
                         if f is not None and state is not None else None)
            # It decides when it came before the new document's commit.
            if (not new_document and f is not None
                    and f.same_document != since.same_document
                    and (committed is None
                         or committed[2] != since.same_document)):
                return None
            # A `goto` over the command: its document is not the command's,
            # and the navigation it took the place of is judged as any
            # replaced one (`_reach`), as Playwright's history waits are.
            if state is not None and replaced == "raise" and f is not None:
                navigation = f.taken_by_goto(since)
                if navigation is not None:
                    break
            if committed is not None:
                place, navigation, _ = committed
                after = place - 1
                break
            # No state asked: its start answers. Else an abort decides it; at
            # the deadline `_state_steps` says what the navigation that
            # started has not done.
            if started and (state is None or f.navigation in f.aborted
                            or deadline.passed()):
                navigation = f.navigation
                break
            self._check_alive("the next navigation of frame %s" % frame_id,
                              since.interruptions)
            if deadline.passed():
                raise TimeoutError(
                    "no new navigation on frame %s in %.0fs: the previous "
                    "one (%s) is still current"
                    % (frame_id, timeout, since.navigation))
            yield deadline, deadline.slice(0.05)
        if state is not None:
            left = deadline.left(floor=0.05)
            landed = yield from self._state_steps(
                frame_id, state, navigation, left, after, None,
                since.interruptions, replaced, children, None, Deadline(left))
            if replaced == "follow":
                return landed
            f = self.frames.get(frame_id)
            if f is not None:
                navigation = f.fallback.get(navigation, navigation)
        return navigation

    def wait_for_navigation_start(self, frame_id: str, previous: Optional[str],
                                  timeout: Optional[float], *,
                                  began: Optional[int] = None) -> Optional[str]:
        """The id of a navigation `frame_id` starts that is not `previous`, or
        None if none starts within `timeout`.

        The question a client asks after an action that MAY navigate: Selenium
        waits for the page a click unloads into and only if the click unloads
        one (Marionette, `clickElement`), so "did one start" is answered with
        no error either way. `wait_for_new_navigation` asks it too, and turns
        the None into its timeout. `began`: as in `wait_for_state`."""
        deadline = Deadline(timeout)
        sleeping = waiting.Sleeps(self._cv)
        with self._cv:
            if began is None:
                began = self._interruptions
            while True:
                f = self.frames.get(frame_id)
                if f is not None and f.navigation != previous:
                    return f.navigation
                self._check_alive("a new navigation of frame %s" % frame_id,
                                  began)
                if deadline.passed():
                    return None
                sleeping.sleep(deadline.slice(0.05))

    def wait_for_action_signals(self, frame_id: str, since: "NavigationMark",
                                timeout: Optional[float]) -> None:
        """After an input action, wait for the navigations it set off: every
        planned one to start (`Page.linkClicked` "before" ... "after"), and the
        one `frame_id` started after the mark `since` to commit, abort, or stay
        in the same document. Playwright's `waitForSignalsCreatedBy`, which its
        click and press run unless `noWaitAfter`; only the main frame counts,
        as there (`SignalBarrier.addFrameNavigation`).

        ⛔ FROM FIREFOX 157 A FORM SUBMISSION IS A PLANNED NAVIGATION
        (`dom.forms.submit_async_navigation`, the retail's default): it starts
        after the click that submitted it has returned. Measured 2026-10-27:
        the POST was announced 7 ms after `page.click()` came back, so
        `click()` then reading the requests saw none, where 151 had it before.
        The engine now reports the plan before the click's answer, and this
        waits for it; the page sees the retail's timing either way.
        """
        deadline = Deadline(timeout)
        sleeping = waiting.Sleeps(self._cv)
        with self._cv:
            while True:
                f = self.frames.get(frame_id)
                if self._link_clicks == 0:
                    if (f is None or f.navigation == since.navigation
                            or f.same_document != since.same_document
                            or (f._commits and f._commits[-1][1] == f.navigation)
                            or f.navigation in f.aborted):
                        return
                self._check_alive("the navigation started by an action on frame %s"
                                  % frame_id, since.interruptions)
                if deadline.passed():
                    raise TimeoutError(
                        "an action's navigation did not finish in %.0fs: %d planned "
                        "navigation(s) not started, frame %s at %s"
                        % (timeout, self._link_clicks, frame_id,
                           f.navigation if f else None))
                sleeping.sleep(deadline.slice(0.05))

    def wait_for_page_ready(self, timeout: Optional[float] = 20.0) -> None:
        """Return once the engine has said the page is ready (`Page.ready`), waiting for it to arrive.

        ⛔ A PAGE IS HANDED TO THE CALLER ONLY WHEN IT IS READY, as Playwright does (`FFPage` reports the page as new on `Page.ready`).
        The engine sends it "whenever the page has completed initialization, e.g. finished all the transient navigations to the
        `about:blank`" (PageHandler.js). Handing the page over on the main frame alone, the caller's first `goto` could be sent
        while the page's own initial `about:blank` was still to commit: `Frame.outcome` takes the first document committed after
        the reply of the command, that one is not ours, and the `goto` fails with "interrupted by another navigation to
        about:blank" (measured on a loaded machine: three different tests, two runs of the CI, and `new_context().new_page()`
        followed by `goto` in a loop in a fourth). `Page.ready` is replayed to a lifecycle built after it was sent, so a page that
        was already ready returns at once.
        """
        deadline = Deadline(timeout)
        sleeping = waiting.Sleeps(self._cv)
        with self._cv:
            while not self.ready:
                self._check_alive("the page to be ready")
                if deadline.passed():
                    raise TimeoutError(
                        "the page was not ready in %.0fs: the engine never said Page.ready (frames seen: %s)"
                        % (timeout, sorted(self.frames)))
                sleeping.sleep(deadline.slice(0.05))

    def wait_for_main_frame(self, timeout: Optional[float] = 20.0) -> str:
        """The main frame id, waiting for it to arrive.

        ⛔ IT ARRIVES AS AN EVENT, so reading `main_frame` right after attaching
        to a page is a race: it is set by `Page.frameAttached`, which the
        browser sends when it is ready and not when we ask. On a free machine
        the attribute is usually already there, which is exactly what makes
        this the kind of race that ships - it fails under load, on somebody
        else's machine, once in twenty runs.
        """
        deadline = Deadline(timeout)
        sleeping = waiting.Sleeps(self._cv)
        with self._cv:
            while self.main_frame is None:
                self._check_alive("the main frame")
                if deadline.passed():
                    raise TimeoutError(
                        "no main frame in %.0fs: the page never announced one. "
                        "Frames seen: %s" % (timeout, sorted(self.frames)))
                sleeping.sleep(deadline.slice(0.05))
            return self.main_frame

    def document_opened(self, frame_id: str) -> None:
        """The document of `frame_id` was opened again by `document.open()`, with no navigation and no event of the engine for it.

        The states of the frame start again at "commit", the requests of the old content are forgotten (the frame's own
        document request stays), and the quiet of networkidle starts here, as at a commit. Playwright's server does the same
        on the marker its `setContent` logs between `open()` and `write()` (`_onClearLifecycle`); the client of this class
        calls it on that marker and then waits for the state it wants."""
        with self._cv:
            f = self._frame(frame_id)
            if f is None:
                return
            self._forget_requests({f.id}, keep_navigation=f.navigation)
            f.states = {"commit"}
            # The content written next is the script's own, and it says its `load`.
            f.error_page = False
            self._change(f.id)
            self._last_activity = self._last_crowded = time.monotonic()
            self._tell("documentOpened", f.id, f.url)
            self._settle()
            self._cv.notify_all()

    def wait_for_state(self, frame_id: str, state: str, *,
                        navigation: Optional[str] = None,
                        timeout: Optional[float] = 30.0,
                        after: Optional[int] = None,
                        url: Optional[str] = None,
                        began: Optional[int] = None,
                        replaced: str = "raise",
                        children: bool = False,
                        asked: Optional[int] = None,
                        deadline: Optional[Deadline] = None) -> Optional[str]:
        """Wait until `frame_id` reaches `state`, and answer with the
        navigation of the document it was reached on. Given a `navigation`,
        only once its document has committed, and from then on on whichever
        document the frame carries; replaced by another before it committed,
        it is `NavigationInterrupted` at once (`Frame.outcome`, which says what
        `after` is), in upstream Playwright's words, naming `url`, the address
        asked for, when the caller has one.

        `replaced="follow"` waits on the replacing document instead, as
        pyppeteer's `NavigatorWatcher` does: it completes on whatever document
        the frame carries once one has committed after the wait began, and
        never says interrupted. A stop is decided only after
        the page has answered one question (`_ask_the_page`): with nothing in the
        stopped navigation's place it is the error, else the wait goes on there,
        within the same `timeout`. `children=True` wants `state` on every
        descendant frame that has started loading too, its `_checkLifecycle`;
        one whose document is over without it holds nothing
        (`Lifecycle._children_behind`). Both are the defaults' opposite only
        for the client that asks.

        `began`: the count of events that ended this page's waits, read
        before the command whose outcome this waits for (a `NavigationMark`
        carries it); an event after it ends the wait with `Interrupted`.
        Not given, it is read now.

        `deadline`: the caller's own, when the wait is one step of a longer
        call (`goto`). It bounds the one question asked after a navigation
        that was stopped (`_ask_the_page`); not given, the wait's
        own does."""
        return self.state_wait(
            frame_id, state, navigation=navigation, timeout=timeout,
            after=after, url=url, began=began, replaced=replaced,
            children=children, asked=asked, deadline=deadline).result()

    def state_wait(self, frame_id: str, state: str, *,
                   navigation: Optional[str] = None,
                   timeout: Optional[float] = 30.0,
                   after: Optional[int] = None,
                   url: Optional[str] = None,
                   began: Optional[int] = None,
                   replaced: str = "raise",
                   children: bool = False,
                   asked: Optional[int] = None,
                   deadline: Optional[Deadline] = None,
                   decided: Optional[Callable[[], None]] = None,
                   ready: Optional[Callable[[], bool]] = None) -> Wait:
        """`wait_for_state` as a `Wait`. With `decided`, its `arm` is the `on_done` of the command whose effect it waits for (`look`
        when there is none, or when that command failed); `ready` says from when a reached state is that effect and not what the frame
        already had (`set_content` and its console marker). `began` not given is read at the wait's first read: with `arm`, at the reply
        of the command, so what ended the page's waits while the command ran is not counted against this one. `timeout` None with a
        `deadline` bounds the wait by that deadline, whenever its first read comes."""
        wait = Wait(self, frame_id, children=children, timeout=timeout, deadline=deadline, decided=decided,
                    ready=ready, quiet=children or state in _QUIETS, early=state in _EARLY)
        return wait.follow(self._state_steps(
            frame_id, state, navigation, timeout, after, url, began, replaced,
            children, asked, wait.deadline))

    def _state_steps(self, frame_id: str, state: str,
                     navigation: Optional[str], timeout: Optional[float],
                     after: Optional[int], url: Optional[str], began: int,
                     replaced: str, children: bool, asked: Optional[int],
                     deadline: Deadline):
        if began is None:
            began = self._interruptions
        # With no timeout of its own the first read gets what is left of the deadline then, as a later one does.
        left = timeout if timeout is not None else deadline.left()
        while True:
            try:
                return (yield from self._reach(
                    frame_id, state, navigation, left, after, url, began,
                    replaced, children, asked))
            except NavigationInterrupted:
                raise
            except NavigationError as stopped:
                if str(stopped) != "NS_BINDING_ABORTED":
                    raise
                # What stopped it, or took its place, may not have been told
                # yet (`_ask_the_page`); the answer is decided after it has.
                answered = yield functools.partial(self._ask_the_page,
                                                   frame_id, deadline)
                f = self.frames.get(frame_id)
                if f is None or stopped.navigation is None:
                    raise
                took_its_place = (replaced == "follow"
                                  and f.navigation != stopped.navigation)
                if (not took_its_place and self._successor(
                        f, stopped.navigation) == (None, False)):
                    if replaced == "follow":
                        # A dialog that opened meanwhile ends the wait.
                        self._check_alive(
                            "%s on frame %s" % (state, frame_id), began)
                        if not answered:
                            raise TimeoutError(
                                "the page did not answer after a stopped "
                                "navigation") from None
                    raise
            left = deadline.left()

    def mark_after_a_stop(self, frame_id: str,
                          timeout: Optional[float] = 30.0, *,
                          began: Optional[int] = None) -> "NavigationMark":
        """Where `frame_id` stands once everything its page did to stop a
        navigation has been reported: `mark`, after one round trip with the
        page's process (`_ask_the_page`). For a client with its own rule for a
        stopped navigation (Selenium's `get`, which waits on for a later one);
        `replaced="follow"` asks the same by itself. `began`: as in
        `wait_for_state`."""
        if began is None:
            with self._cv:
                began = self._interruptions
        answered = self._ask_the_page(frame_id, Deadline(timeout))
        with self._cv:
            self._check_alive("the page after a stopped navigation", began)
            if not answered:
                raise TimeoutError(
                    "the page did not answer after a stopped navigation")
            return self.mark(frame_id)

    def _ask_each(self, frame_ids, deadline: Deadline) -> bool:
        """`_ask_the_page` for each frame: what their processes had already said is taken in before this returns."""
        return all(self._ask_the_page(i, deadline) for i in frame_ids)

    def _ask_the_page(self, frame_id: str, deadline: Deadline) -> bool:
        """One round trip with the page's process: False if `deadline` ran out
        before it answered. A barrier, never a wait for a time.

        ⛔ THE ENGINE SAYS A STOP BEFORE ITS CAUSE. The browser's own process
        reports `navigationAborted` as the document request is cut; what cut
        it - the navigation that takes its place, HTTPS-First's fall back, the
        same-document change of a `document.open()` - is told by the page's
        process, or reaches it, afterwards. A command that process answers
        is answered after everything it had already said. A page that was
        closing never answers, and the detach ends the command
        (`Connection._end_session`): `TargetClosedError`, which is what
        Playwright answers for a navigation stopped that way. A page that is
        there refuses the unknown object, in no world the page can see."""
        try:
            self.c.send("Page.describeNode",
                        {"frameId": frame_id, "objectId": "none"},
                        session=self.session, timeout=deadline.left())
        except ReplyTimeout:
            return False
        except (ProtocolError, Interrupted):
            pass
        return True

    def _reach(self, frame_id: str, state: str,
                        navigation: Optional[str], timeout: Optional[float],
                        after: Optional[int], url: Optional[str],
                        began: Optional[int], replaced: str, children: bool,
                        asked: Optional[int]):
        if state not in STATES:
            raise ValueError("unknown state: %r (the states are %s)"
                              % (state, ", ".join(STATES)))
        if replaced not in ("raise", "follow"):
            raise ValueError("replaced is 'raise' or 'follow', not %r"
                             % (replaced,))
        deadline = Deadline(timeout)
        # The children found over whose processes have answered since.
        heard: set = set()
        while True:
            f = self.frames.get(frame_id)
            if f is None and frame_id in self._left_frames:
                raise FrameDetached("Frame was detached")
            decided = None
            if f is not None:
                if (navigation and f.aborted.get(navigation) == "NS_BINDING_ABORTED"
                        and replaced == "follow"
                        and f.navigation != navigation):
                    # Following: another navigation took the frame after
                    # ours was stopped, and pyppeteer's NavigatorWatcher
                    # waits on the document in its place; if that one is
                    # stopped too, it is judged as ours was. `outcome`
                    # keeps counting the documents from where ours began.
                    if after is None:
                        after = f._started.get(navigation)
                    navigation = f.navigation
                    continue
                if navigation and navigation in f.aborted:
                    # A document that committed and is the fall back decides it, whatever has
                    # been told of the loads between the two.
                    decided = f.outcome(navigation, after)
                    successor, undecided = (self._successor(f, navigation, decided[0])
                                            if decided else (None, False))
                    if successor is None:
                        successor, undecided = self._successor(f, navigation)
                    if successor is not None:
                        f.fallback[navigation] = successor
                        navigation = successor
                        continue
                    # Stopped by a navigation the caller asked for after
                    # this one (`asked`, the frame's count when this one
                    # was sent): upstream Playwright calls that
                    # interrupted, naming the new address, and not an
                    # error page (`second_goto_probe.py upstream`).
                    if undecided:
                        pass
                    elif asked is not None and f.asked > asked:
                        raise NavigationInterrupted(
                            'Navigation %s is interrupted by another '
                            'navigation to "%s"'
                            % ('to "%s"' % url if url else navigation,
                               f.asked_url), navigation)
                    if not undecided:
                        raise NavigationError(f.aborted[navigation], navigation)
                if navigation is not None:
                    decided = f.outcome(navigation, after)
                    if (decided is not None and decided[0] != navigation
                            and replaced == "raise"):
                        # HTTPS-First's http document can commit before the abort of the load it replaces is told: the
                        # engine holds that cut until the parent's https request ends (`FrameNavigations`, `_carried`).
                        later = self._successor(f, navigation, landed=decided[0])[0]
                        if later is not None:
                            f.fallback[navigation] = navigation = later
                            continue
                        raise NavigationInterrupted(
                            'Navigation %s is interrupted by another '
                            'navigation to "%s"'
                            % ('to "%s"' % url if url else navigation,
                               decided[1]), navigation)
                # ⛔ CLEARING THE STATES ON `navigationStarted` IS NOT
                # ENOUGH, and this is the real defect measured on
                # 2026-08-27.
                #
                # `Page.navigate` answers with the navigationId BEFORE
                # `navigationStarted` has arrived. In that window the
                # frame still carries the states of the previous
                # document - `about:blank` already has commit,
                # domcontentloaded and load - and whoever is waiting
                # for `commit` finds it right away and returns.
                # Measured: the first `goto(until="commit")` returned
                # in 0.01s with `url=about:blank`, i.e. before it had
                # even started.
                #
                # The fix is not to wait a moment: it is to require
                # that OUR document has committed before any state
                # counts (`Frame.outcome` says why the states of a later
                # document count too). A document from BEFORE ours is
                # not ours, no matter what it says.
                if ((navigation is None or decided is not None)
                        and self._reached(f, state)):
                    behind = (list(self._children_behind(f, state))
                              if children else [])
                    if all(closed for _, closed in behind):
                        unheard = [c for c, _ in behind
                                   if (c.id, c.navigation) not in heard]
                        if not unheard:
                            return f.navigation
                        # ⛔ OVER IS TAKEN ONLY AFTER ITS PROCESS HAS
                        # ANSWERED: the `load` of a frame of another site can
                        # still be on its way, and a stop is told before what
                        # takes its place (`_ask_the_page`). The parents
                        # too, after them: Juggler holds a frame's commit
                        # back until its name is read where its <iframe> is.
                        keys = {(c.id, c.navigation) for c in unheard}
                        ids = [c.id for c in unheard]
                        ids += sorted({c.parent for c in unheard})
                        if (yield functools.partial(self._ask_each, ids, deadline)):
                            heard |= keys
                            continue
            self._check_alive("%s on frame %s" % (state, frame_id), began)
            if deadline.passed():
                if f is None:
                    reason = "the frame does not exist"
                elif navigation is not None and decided is None:
                    # The message must say THIS, because it is the
                    # case where the states are there but are not
                    # ours, and without this line it would look like
                    # the browser is not responding. And when the
                    # frame's navigation IS ours, it started and never
                    # ended: "nav-165, not our nav-165" was what a Dot
                    # read when the engine dropped its abort [B302].
                    if f.navigation == navigation:
                        reason = ("our navigation %s started and has "
                                  "neither committed nor been aborted"
                                  % navigation)
                    else:
                        reason = ("the current navigation is %s, not "
                                  "our %s, which has not committed"
                                  % (f.navigation, navigation))
                else:
                    reason = ("states reached: %s"
                              % (sorted(f.states) or "none"))
                raise TimeoutError(
                    "%s not reached in %.0fs (%s, inflight requests: "
                    "%s)" % (state, timeout, reason, len(self._open) if self._observing else "not observed"))
            # networkidle comes true on a SILENCE DEADLINE, when nothing
            # happens; `_settle`'s timer notifies then, so every state
            # can sleep until the next notify.
            yield deadline, deadline.left()

    # ── navigation ──────────────────────────────────────────────────────────
    def goto(self, url: str, *, frame_id: Optional[str] = None,
              until: Optional[str] = "load", timeout: Optional[float] = 30.0,
              referer: Optional[str] = None, replaced: str = "raise",
              children: bool = False,
              decided: Optional[Callable[[], None]] = None) -> dict:
        """Navigate `frame_id` (the main frame when not given) to `url` and
        wait for `until` on its document, one of the `STATES`. `replaced` and
        `children` as in `wait_for_state`; the answer's `landed` is the
        navigation of the document the wait ended on, `navigationId` the one
        the command started.

        `until=None` waits for no state: it returns once the engine has
        started the navigation, its reply to `Page.navigate`. That is
        WebDriver's "none" page load strategy (Marionette returns once the
        navigation has started, `navigate.sys.mjs`), which a client offers and
        Playwright does not. A same-document navigation is still waited for:
        it has no document to wait on, and the engine reports it at once.

        A deadline that runs out and a frame that leaves are answered in
        Playwright's words, with its call log as the error's `log`.

        `decided`: called by the reader when what the engine has said decides
        this call (`Wait`), from the reply of `Page.navigate` on.
        """
        if until is not None and until not in STATES:
            raise ValueError("unknown state: %r (the states are %s)"
                              % (until, ", ".join(STATES)))
        fid = frame_id or self.main_frame
        if fid is None:
            raise RuntimeError("no frame: the page has not announced its "
                                "main frame yet")
        try:
            return self._goto(url, fid, until, timeout, referer, replaced,
                              children, decided)
        except TimeoutError as late:
            if timeout is None:
                raise
            error = TimeoutError("Timeout %sms exceeded." % _millis(timeout))
            error.log = [_navigating(url, until)]
            raise error from late
        except FrameDetached as gone:
            gone.log = [_navigating(url, until)]
            raise

    def _goto(self, url: str, fid: str, until: Optional[str],
              timeout: Optional[float], referer: Optional[str], replaced: str,
              children: bool,
              decided: Optional[Callable[[], None]]) -> dict:
        params = {"frameId": fid, "url": url}
        if referer:
            params["referer"] = referer
        deadline = Deadline(timeout)
        # Counted BEFORE the command: the engine may report the same-document
        # navigation before its reply arrives, and a dialog that opens while
        # the command is on its way ends the wait.
        with self._cv:
            f = self._frame(fid)
            if f is None:
                raise FrameDetached("Frame was detached")
            before = f.same_document
            began = self._interruptions
            f.asked += 1
            f.asked_url = url
            asked = f.asked
            # A wait on this frame for an earlier navigation reads what has been asked since.
            self._change(fid)
        wait = Wait(self, fid, children=children, deadline=deadline, decided=decided,
                    quiet=until is not None and (children or until in _QUIETS), early=until in _EARLY)

        def steps(result, after):
            return self._goto_steps(
                wait, url, fid, until, (result or {}).get("navigationId"),
                after, before, began, asked, timeout, replaced, children)

        def arrived(reply) -> None:
            # On the reader, before what the engine said next. A command that failed is raised to the thread that sent it.
            try:
                result, after = reply.outcome()
            except Exception:  # noqa: BLE001
                return
            wait.follow(steps(result, after)).arm()

        # The reply's place in the event stream is the line `Frame.outcome`
        # decides on.
        with wait:
            result, after = self.c.send_placed(
                "Page.navigate", params, session=self.session, timeout=timeout,
                **({} if decided is None else {"on_done": arrived}))
            return wait.follow(steps(result, after)).result()

    def _goto_steps(self, wait: Wait, url: str, fid: str, until: Optional[str],
                    nav: Optional[str], after: int, before: int, began: int,
                    asked: int, timeout: Optional[float], replaced: str,
                    children: bool):
        deadline = wait.deadline
        # ⛔ A NULL `navigationId` is not an error: the protocol declares
        # it `Nullable`, and Juggler answers it for a url that differs from
        # the current one only by its fragment. There is no `load` to wait
        # for, and waiting for one would be a timeout on something that
        # succeeded.
        #
        # ⛔ BUT THE ANSWER WAITS FOR THE SAME-DOCUMENT NAVIGATION, as
        # upstream's `goto` does. Answering on the reply put it ahead of
        # `Page.sameDocumentNavigation`, and the client read the OLD url
        # after `goto` returned, until its next call delivered the event
        # (measured 2026-10-04, one step behind on every fragment goto).
        if nav is None:
            while True:
                f = self._frame(fid)
                if f is None:
                    raise FrameDetached("Frame was detached")
                if f.same_document != before:
                    break
                self._check_alive("the same-document navigation to %s" % url,
                                  began)
                if deadline.passed():
                    raise TimeoutError(
                        "the same-document navigation to %s was not "
                        "reported in %.0fs" % (url, timeout))
                yield deadline, deadline.left()
            return {"navigationId": None, "landed": None,
                    "url": self.frames[fid].url}

        landed = nav
        if until is not None:
            try:
                landed = yield from self._state_steps(
                    fid, until, nav, timeout, after, url, began, replaced,
                    children, asked, deadline)
            except NavigationInterrupted:
                raise
            except NavigationError as failed:
                # A stop decides on its own (`_state_steps`); a document that failed is followed by Firefox's error page.
                if str(failed) != "NS_BINDING_ABORTED":
                    yield from self._error_page_steps(fid, failed.navigation,
                                                      asked, began, deadline)
                raise
            # HTTPS-First's fall back: the navigation that went on to the http address is the one this command made.
            nav = self.frames[fid].fallback.get(nav, nav)
            if landed == nav:
                self._check_landed(fid, nav, url)
        return {"navigationId": nav, "landed": landed,
                "url": self.frames[fid].url}

    def _error_page_steps(self, fid: str, failed: str, asked: int,
                          began: int, deadline: Deadline):
        """Wait until the navigation the frame makes by itself after `failed` has ended: Firefox's error page.

        ⛔ THE ENGINE SAYS THE FAILURE BEFORE THE ERROR PAGE HAS TAKEN THE
        FRAME. A command sent right after `goto` raised found the document from
        before it: `reload` after a failed goto loaded about:blank again, and a
        `goto` of its own could be cut by the error page still on its way. The
        error page's start is read after one round trip with the page's process
        (`_ask_the_page`); a navigation no command asked for is then waited for
        up to its commit, or its end. Never a time: the frame leaving, the page
        closing, a dialog, another navigation or the goto's own deadline end
        the wait, and the caller raises the failure it had."""
        def barrier() -> bool:
            try:
                return self._ask_the_page(fid, deadline)
            except TargetClosedError:
                return False

        answered = yield barrier
        f = self.frames.get(fid)
        if not answered or f is None:
            return
        page = f.navigation
        while (page not in (None, failed) and f.navigation == page
               and f.asked == asked and page not in f.aborted
               and not any(nav == page for _, nav, _ in f._commits)):
            try:
                self._check_alive("the error page of %s" % failed, began)
            except (TargetClosedError, Interrupted):
                return
            if deadline.passed():
                return
            yield deadline, deadline.left()
            f = self.frames.get(fid)
            if f is None:
                return

    def _check_landed(self, fid: str, nav: str, url: str) -> None:
        """Refuse a success the engine made up: our navigation reported
        committed on a document that is not where its request went.

        ⛔ firefox-45 DID THIS 7 TIMES IN 40 ([B302]). The page being left
        rewrote itself with document.open() while our goto was on its way; the
        engine dropped the abort that causes and took the document.write() for
        our commit, with the OLD page's address, and `goto` answered OK on the
        old page. The engine is fixed in firefox-46. This is the client's own
        line, so the next defect of the kind is an error instead of a page the
        caller is not on. Judged only when the request was seen: data:,
        about:blank and file: go to no network, and the fragment is never
        sent."""
        with self._cv:
            f = self.frames.get(fid)
            committed = None
            if f is not None:
                for _place, n, u in reversed(f._commits):
                    if n == nav:
                        committed = u
                        break
            went = self._went.get(nav)
        if committed is None or went is None:
            return
        if committed.split("#", 1)[0] != went.split("#", 1)[0]:
            raise LandedElsewhere(
                'Navigation to "%s" was reported committed on "%s", which is '
                'not where it went ("%s"): the page is not the one asked for'
                % (url, committed, went))

    def went_to(self, navigation_id: str, url: str) -> None:
        """A route sent this navigation's document request on to `url`.

        The engine applies a route's URL as an INTERNAL redirect and sends no
        event of it, as upstream's does: the only one who knows is whoever
        continued the route. Until this, `_went` kept the URL the request was
        sent with, and `_check_landed` refused the navigation that committed
        where the route had sent it (B326, Playwright's own
        `test_should_override_request_url`, 10 runs out of 10).
        """
        with self._cv:
            self._record_went(navigation_id, url)

    def _record_went(self, navigation_id: str, url: Optional[str]) -> None:
        """Where a navigation's document request went, newest last. Under
        `_cv`. Re-inserted so a redirect chain does not age at its first hop."""
        self._went.pop(navigation_id, None)
        self._went[navigation_id] = url
        while len(self._went) > _WENT_KEPT:
            del self._went[next(iter(self._went))]

    def _record_hop(self, navigation_id: str, p: dict, frame_id: Optional[str]) -> None:
        """One hop of a navigation's document request, made by `frame_id`. Under `_cv`."""
        hop = {"url": p.get("url") or "", "first": not p.get("redirectedFrom"),
               "status": None, "failed": False, "error": None, "compressed": False, "rid": p.get("requestId"),
               "frame": frame_id}
        self._hops.setdefault(navigation_id, []).append(hop)
        self._hop_of[hop["rid"]] = hop
        while len(self._hops) > _WENT_KEPT:
            for old in self._hops.pop(next(iter(self._hops))):
                self._hop_of.pop(old["rid"], None)

    def _successor(self, f: Frame, navigation: str, landed: Optional[str] = None):
        """Whether the aborted `navigation` is HTTPS-First's upgrade, which
        the browser gave up to load the http address: `(successor, False)` if
        so, `(None, True)` while an event that decides it has not arrived, and
        `(None, False)` if not, so the abort stands.

        Firefox 78 names the successor on the abort event
        (`httpsFirstFallbackNavigationId`), a fact of the engine. Without that
        name (Firefox 77, or the abort not told yet) all of these must hold:
        the abort, if it has arrived, is NS_BINDING_ABORTED
        and `navigation` never committed; the caller has asked for no other
        address since it started; `navigation` was upgraded, that is its last
        two hops are http://X and then https://X (the upgrade is an internal
        redirect of the channel, `NS_ShouldSecureUpgrade`, so the hop before
        it is always the http one); that https request failed (cancelled
        included: the engine cancels it when http answers first), was
        answered 400 or more, or is still unanswered when the successor's
        document has committed (http answered first, and the end of the https
        request can be told after it); and, of the navigations started after it, in the
        order they started, one has X as the first request: the first such is
        the successor. A navigation of the page to another address is passed
        over.

        With `landed`, the document that committed, only that navigation is
        asked about: the engine's own fall back or the page's own navigation to
        X, it is the document the caller asked for.

        ⛔ One false positive is left, and accepted: a `goto` of http://X
        while the page's script goes to http://X too. The wait may then follow
        the page's navigation, to the very page the caller asked for.
        """
        named = f._named.get(navigation)
        if named:
            return named, False
        no = (None, False)
        if (f.aborted.get(navigation) not in (None, "NS_BINDING_ABORTED")
                or navigation not in f._started
                or f._asked_when.get(navigation) != f.asked
                or any(c[1] == navigation for c in f._commits)):
            return no
        hops = self._hops.get(navigation, ())
        if len(hops) < 2:
            return no
        url = hops[-2]["url"].split("#", 1)[0]
        upgraded = hops[-1]
        if (not url.startswith("http://")
                or upgraded["url"].split("#", 1)[0] != "https://" + url[len("http://"):]):
            return no
        order = list(f._started)
        ahead = order[order.index(navigation) + 1:]
        for later in ahead if landed is None else [n for n in ahead if n == landed]:
            # Once a later navigation has ended, a missing event will not come.
            committed = any(c[1] == later for c in f._commits)
            over = later in f.aborted or committed
            first = next((h for h in self._hops.get(later, ()) if h["first"]), None)
            if first is None:
                if not over:
                    return None, True
                continue
            if first["url"].split("#", 1)[0] != url:
                continue
            if upgraded["failed"] or (upgraded["status"] or 0) >= 400 or (committed and upgraded["status"] is None):
                return later, False
            if upgraded["status"] is None and not over:
                return None, True
            return no
        return no

    # ── inspection ──────────────────────────────────────────────────────────
    def frame_tree(self) -> dict:
        return {fid: {"parent": f.parent, "url": f.url,
                       "states": sorted(f.states),
                       "navigation": f.navigation}
                for fid, f in self.frames.items()}

    @property
    def inflight(self) -> int:
        return len(self._open)
