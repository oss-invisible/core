"""The lifecycle: frame tree, navigations, the four load states.

⛔ Most of these tests do NOT launch a browser, and that is deliberate: the
lifecycle is a state machine fed by events, and a state machine is tested by
feeding it events. The defect this file exists to guard against - the states
of the PREVIOUS document satisfying the wait for the next one - reproduces
in three lines here and "almost never" with a real browser.
"""
from __future__ import annotations

import threading
import time

import pytest

from _listening import Listening
from invisible_core.juggler.lifecycle import (
    Lifecycle, NavigationError, NavigationInterrupted, IDLE_QUIET)
from invisible_core.juggler.connection import EventListeners, ReplyTimeout


class FakeConnection(Listening, EventListeners):
    """The minimum that `Lifecycle` uses: the subscriber registry and a `send`.

    It INHERITS the registry rather than imitating it, so what these tests
    exercise is the same `add_listener`/`dispatch_event` the browser runs."""

    def __init__(self, responses=None):
        super().__init__()
        self.sent = []
        self._responses = responses or {}

    def send(self, method, params=None, session=None, timeout=30):
        self.sent.append((method, params, session))
        return self._responses.get(method)


def lifecycle(responses=None):
    c = FakeConnection(responses)
    v = Lifecycle(c, "S1")
    v.context_listens(("networkIdle",))
    return c, v


def events(v, *pairs):
    for method, params in pairs:
        v.c.dispatch_event(method, params, "S1")


# ── the tree ────────────────────────────────────────────────────────────────

def test_the_frame_without_a_parent_is_the_main_one():
    c, v = lifecycle()
    events(v, ("Page.frameAttached", {"frameId": "F1"}))
    assert v.main_frame == "F1"
    assert v.frames["F1"].parent is None


def test_frameDetached_takes_away_the_SUBTREE_not_just_the_node():
    """An orphaned child would be left responding for a frame that no
    longer exists."""
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}),
           ("Page.frameAttached", {"frameId": "F3", "parentFrameId": "F2"}),
           ("Page.frameDetached", {"frameId": "F2"}))
    assert set(v.frames) == {"F1"}, v.frame_tree()


def test_the_events_of_ANOTHER_session_do_not_get_in():
    """Two pages open together: without the sessionId, whoever waits for
    a load gets the other tab's."""
    c, v = lifecycle()
    c.dispatch_event("Page.frameAttached", {"frameId": "OTHER"}, "S2")
    assert v.frames == {}


def test_does_not_steal_events_from_whoever_was_already_subscribed():
    """Two subscribers, one event, both served.

    The chain this replaced could silence an observer by forgetting to call
    the next link; a list cannot. What it CAN do is stop calling the rest
    when one of them raises, so the second half of this asserts on that.
    """
    c = FakeConnection()
    seen = []
    c.add_listener(lambda m, p, s: seen.append(m))
    v = Lifecycle(c, "S1")
    v.context_listens(("networkIdle",))
    c.dispatch_event("Page.frameAttached", {"frameId": "F1"}, "S1")
    assert seen == ["Page.frameAttached"], "the other subscriber went silent"
    assert "F1" in v.frames


def test_a_subscriber_that_raises_does_not_cost_the_others_their_event():
    c = FakeConnection()
    def explodes(m, p, s):
        raise RuntimeError("boom")
    c.add_listener(explodes)
    v = Lifecycle(c, "S1")
    v.context_listens(("networkIdle",))
    c.dispatch_event("Page.frameAttached", {"frameId": "F1"}, "S1")
    assert "F1" in v.frames, "the raising subscriber took the event with it"
    assert any("boom" in e for e in c.handler_errors),         "the failure was swallowed without a trace"


# ── the states, and the defect that matters ─────────────────────────────────

def test_the_states_are_reset_by_the_commit_not_by_navigationStarted():
    """The states belong to the committed document. Playwright clears them at the commit and not at the request (server/frames.ts at 654e165b:
    `_onClearLifecycle` is called on commit, line 276; `frameRequestedNavigation`, lines 228-242, clears nothing).
    """
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "A",
                                         "url": "http://a/", "name": ""}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}))
    assert v.frames["F1"].states == {"commit", "load", "domcontentloaded"}, "A is still the document in the frame"
    events(v, ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "B", "url": "http://b/", "name": ""}))
    assert v.frames["F1"].states == {"commit"}, "A's states survived B's commit"


def test_THE_STATES_OF_ONE_NAVIGATION_DO_NOT_COUNT_FOR_ANOTHER():
    """⛔ THE KNOWN-BAD INPUT OF THIS FILE.

    Reproduces the defect measured on 2026-08-27: `Page.navigate` answers
    with the navigationId BEFORE `navigationStarted` arrives, and in that
    window the frame still carries `commit`/`load` from the previous
    document. With cleanup only on `navigationStarted`, the wait was
    satisfied by those and returned immediately - measured: 0.01s and
    `url=about:blank`.

    Here A's states are present, our navigation is B, and the wait must
    NOT settle for them.
    """
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "A",
                                         "url": "about:blank", "name": ""}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    assert v.frames["F1"].states >= {"commit", "load"}

    with pytest.raises(TimeoutError) as e:
        v.wait_for_state("F1", "commit", navigation="B", timeout=0.3)
    assert "not our" in str(e.value), (
        "the message doesn't say the states belong to another "
        "navigation: %s" % e.value)

    # and as soon as B commits, the wait unblocks
    events(v, ("Page.navigationCommitted",
               {"frameId": "F1", "navigationId": "B",
                "url": "http://b/", "name": ""}))
    v.wait_for_state("F1", "commit", navigation="B", timeout=1.0)
    assert v.frames["F1"].url == "http://b/"


def test_a_navigation_that_REPLACES_ours_after_commit_closes_the_wait():
    """The known-bad input of [B228], measured 2026-09-25.

    A page that replaces itself from script while it loads - `location.replace`,
    a JavaScript challenge, YouTube's `?themeRefresh=1` - starts a new
    navigation after ours committed. Ours never reaches `load` (its document is
    gone), the new one does, and stock Playwright's `goto` returns on it. This
    one used to wait for ours until the timeout: 45 s on a ready page.
    """
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "A"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "A",
                                         "url": "http://a/", "name": ""}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "B",
                                         "url": "http://a/next", "name": ""}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    v.wait_for_state("F1", "load", navigation="A", timeout=0.5)
    assert v.frames["F1"].url == "http://a/next"


def test_a_navigation_from_BEFORE_ours_that_commits_after_it_replaced_ours():
    """The other side of the same line: a document that is not ours must not
    satisfy the wait, and when it commits in ours' place the wait must SAY so.

    P is the page we are leaving, A is ours and has started; then P commits,
    with a load. Recorded on firefox-41 on 2026-10-12 (P a `location.replace`
    of the previous page, A a `goto` sent while it was in flight): P's document
    stayed, and A was never heard of again - no commit, no abort. Settling for
    P's load would return a page that is not ours; waiting for A waited for
    the timeout, 45 s in the MCP server. Known-bad: either of the two.
    """
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "P"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "A"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "P",
                                         "url": "http://p/", "name": ""}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    assert v.frames["F1"].navigation == "P"
    started = time.monotonic()
    with pytest.raises(NavigationInterrupted) as e:
        v.wait_for_state("F1", "load", navigation="A", timeout=5)
    assert time.monotonic() - started < 1, "it waited instead of saying so"
    assert 'interrupted by another navigation to "http://p/"' in str(e.value), e.value

def test_the_states_of_the_document_we_asked_for_survive_the_next_navigation_starting():
    """F295, read on the wire: a page that calls `location.replace` from its `load` handler. The engine delivered our
    document's commit, `DOMContentLoaded`, `load` and the start of the replacement within 0.2 ms, before the goto waiting
    for them had run. Cleared at the start, `domcontentloaded` was gone and the goto timed out on a page that had reached
    it (22 of 192, the stock driver 0). The states are the committed document's; the next commit replaces them.

    Known-bad: clear `states` on `navigationStarted`.
    """
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "A"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "A", "url": "http://a/", "name": ""}),
           ("Page.eventFired", {"frameId": "F1", "name": "DOMContentLoaded"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}))
    for state in ("commit", "domcontentloaded", "load"):
        v.wait_for_state("F1", state, navigation="A", timeout=0)
    # B started and has not committed: a wait for B does not read A's states
    with pytest.raises(TimeoutError):
        v.wait_for_state("F1", "commit", navigation="B", timeout=0)
    events(v, ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "B", "url": "http://b/", "name": ""}))
    assert v.frames["F1"].states == {"commit"}, "A's states survived B's commit"


def test_an_action_waits_for_the_commit_of_the_navigation_it_started_not_of_the_one_before():
    """The committed document's `commit` stays while the next navigation is on its way, so an action's wait asks
    whether the last commit is that navigation's.

    Known-bad: ask only whether `commit` is among the states.
    """
    c, v = _committed_page()
    since = v.mark("F1")
    events(v, ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}))
    with pytest.raises(TimeoutError):
        v.wait_for_action_signals("F1", since, timeout=0)
    events(v, ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "B", "url": "http://a/b"}))
    v.wait_for_action_signals("F1", since, timeout=0)


@pytest.mark.timeout(60)
def test_a_document_opened_again_starts_its_states_and_requests_over():
    c, v = lifecycle()
    told = []
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "A",
                                         "url": "http://a/", "name": ""}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           ("Network.requestWillBeSent", {"requestId": "old", "frameId": "F1"}))
    v.announce = lambda what, frame_id, url, **detail: told.append((what, frame_id))
    v.document_opened("F1")
    assert v.frames["F1"].states == {"commit"}
    assert told == [("documentOpened", "F1")]
    with pytest.raises(TimeoutError):
        v.wait_for_state("F1", "load", timeout=0)
    # The request of the old content is forgotten: networkidle comes after the new load and a quiet counted from the open.
    assert v._open == {}
    events(v, ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    v.wait_for_state("F1", "networkidle")


def test_a_document_opened_in_a_frame_that_left_says_nothing():
    c, v = lifecycle()
    told = []
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}),
           ("Page.frameDetached", {"frameId": "F2"}))
    v.announce = lambda what, frame_id, url, **detail: told.append(what)
    v.document_opened("F2")
    assert told == [] and "F2" not in v.frames


def test_sameDocumentNavigation_does_NOT_reset_the_states():
    """It's the same document: a history push does not reload the page,
    and treating it as a navigation makes you wait for a load that never
    arrives."""
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "A",
                                         "url": "http://a/", "name": ""}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           ("Page.sameDocumentNavigation",
            {"frameId": "F1", "url": "http://a/#x"}))
    assert "load" in v.frames["F1"].states
    assert v.frames["F1"].url == "http://a/#x"


def test_load_implies_domcontentloaded():
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    assert "domcontentloaded" in v.frames["F1"].states


def test_an_aborted_navigation_RAISES_instead_of_timing_out():
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "A"}),
           ("Page.navigationAborted", {"frameId": "F1", "navigationId": "A",
                                       "errorText": "NS_ERROR_UNKNOWN_HOST"}))
    with pytest.raises(NavigationError) as e:
        v.wait_for_state("F1", "load", navigation="A", timeout=5)
    assert "NS_ERROR_UNKNOWN_HOST" in str(e.value)


def _document(v, navigation="A", request="R", frame="F1"):
    events(v,
           ("Page.frameAttached", {"frameId": frame}),
           ("Page.navigationStarted", {"frameId": frame, "navigationId": navigation}),
           ("Network.requestWillBeSent", {"requestId": request, "frameId": frame,
                                          "navigationId": navigation}))


def _failed(v, request="R", error="NS_ERROR_INVALID_CONTENT_ENCODING"):
    events(v, ("Network.requestFailed", {"requestId": request, "errorCode": error}))


def _commit(v, navigation="A", frame="F1"):
    events(v, ("Page.navigationCommitted", {"frameId": frame, "navigationId": navigation,
                                            "url": "http://x.test/"}))


def test_the_commit_of_a_document_whose_request_failed_is_the_error_page():
    c, v = lifecycle()
    _document(v)
    _failed(v)
    assert not v.frames["F1"].aborted, "nothing is decided before the commit"
    _commit(v)
    with pytest.raises(NavigationError) as e:
        v.wait_for_state("F1", "load", navigation="A")
    assert "NS_ERROR_INVALID_CONTENT_ENCODING" in str(e.value)
    assert v.frames["F1"].failed_document == {}


def test_the_engines_abort_of_a_failed_document_request_decides_with_its_successor():
    c, v = lifecycle()
    _document(v)
    _failed(v, error="NS_ERROR_CONNECTION_REFUSED")
    events(v, ("Page.navigationAborted", {"frameId": "F1", "navigationId": "A",
                                          "errorText": "NS_ERROR_CONNECTION_REFUSED",
                                          "httpsFirstFallbackNavigationId": "B"}))
    assert v.frames["F1"].failed_document == {}
    _document(v, navigation="B", request="R2")
    _commit(v, navigation="B")
    events(v, ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    v.wait_for_state("F1", "load", navigation="A", replaced="follow")
    assert "B" not in v.frames["F1"].aborted


def test_a_failed_subresource_says_nothing_about_the_navigation():
    c, v = lifecycle()
    _document(v)
    events(v, ("Network.requestWillBeSent", {"requestId": "S", "frameId": "F1"}))
    _failed(v, request="S")
    _commit(v)
    assert v.frames["F1"].aborted == {}


def test_a_body_cut_after_the_commit_leaves_the_navigation_standing():
    c, v = lifecycle()
    _document(v)
    _commit(v)
    _failed(v, error="NS_ERROR_NET_PARTIAL_TRANSFER")
    events(v, ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    v.wait_for_state("F1", "load", navigation="A")
    assert v.frames["F1"].aborted == {} and v.frames["F1"].failed_document == {}


def test_a_cut_document_request_is_left_to_the_engine():
    c, v = lifecycle()
    _document(v)
    _failed(v, error="NS_BINDING_ABORTED")
    _commit(v)
    events(v, ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    v.wait_for_state("F1", "load", navigation="A")
    assert v.frames["F1"].aborted == {}


def test_an_invented_state_is_rejected_immediately():
    c, v = lifecycle()
    with pytest.raises(ValueError) as e:
        v.wait_for_state("F1", "whenIFeelLikeIt", timeout=0.1)
    # The state asked for, and the ones there are.
    assert "whenIFeelLikeIt" in str(e.value)
    assert "networkidle2" in str(e.value) and "domcontentloaded" in str(e.value)


# ── networkidle ─────────────────────────────────────────────────────────────

def test_the_inflight_counter_does_not_go_below_zero():
    """A response without its request really does arrive - a load that
    started before we attached - and a negative counter would make
    networkidle unreachable FOREVER."""
    c, v = lifecycle()
    events(v, ("Network.requestFinished", {"requestId": "R"}),
           ("Network.requestFinished", {"requestId": "R2"}))
    assert v.inflight == 0


def test_the_favicon_is_not_a_request_in_flight():
    """Playwright leaves the browser's favicon request out of what networkidle
    waits on (`favicon.py`). Known bad: counted, a favicon still loading kept
    the page from going idle, and its redirect hop counted twice."""
    c, v = lifecycle()
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           ("Network.requestWillBeSent",
            {"requestId": "FAV", "url": "http://127.0.0.1/favicon.ico"}))
    assert v.inflight == 0
    v.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 4)
    # The engine finishes a redirect's hop before it sends the next one.
    events(v, ("Network.requestFinished", {"requestId": "FAV"}),
           ("Network.requestWillBeSent",
            {"requestId": "FAV-redirect1", "url": "http://127.0.0.1/icon.png",
             "redirectedFrom": "FAV"}),
           ("Network.requestFinished", {"requestId": "FAV-redirect1"}),
           ("Network.requestWillBeSent",
            {"requestId": "R", "url": "http://127.0.0.1/data.json"}))
    assert v.inflight == 1, "the page's own request still counts"
    # The session's one memory, which a page's server asks: it still knows the
    # chain after both hops finished.
    assert v.favicons.is_favicon("FAV") and v.favicons.is_favicon("FAV-redirect1")
    assert not v.favicons.is_favicon("R")


def test_the_handshake_of_a_web_socket_is_not_a_request_in_flight():
    """Playwright's server leaves it out (`ffNetworkManager`, `cause === "TYPE_WEBSOCKET"`). Known bad: counted, a server that never
    answered the handshake kept `networkidle` away for good."""
    c, v = lifecycle()
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           ("Network.requestWillBeSent", {"requestId": "WS", "frameId": "F1", "cause": "TYPE_WEBSOCKET"}))
    assert v.inflight == 0
    v.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 4)


@pytest.mark.parametrize("end", ["Network.requestFinished", "Network.requestFailed"])
def test_the_end_of_a_web_socket_handshake_does_not_restart_the_quiet(end):
    """Playwright's server holds no request for it, so its end is nothing: no timer starts again."""
    c, v = lifecycle()
    events(v, ("Network.requestWillBeSent", {"requestId": "WS", "frameId": "F1", "cause": "TYPE_WEBSOCKET"}))
    v._last_activity = 0.0  # a mark no clock gives: an end that restarts the quiet writes over it
    events(v, (end, {"requestId": "WS", "errorCode": "NS_ERROR_WEBSOCKET_CONNECTION_REFUSED"}))
    assert v.inflight == 0 and v._last_activity == 0.0


def test_networkidle_wants_SILENCE_not_just_zero():
    c, v = lifecycle()
    # A loaded document: networkidle implies load (see the class test).
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           ("Network.requestWillBeSent", {"requestId": "R"}),
           ("Network.requestFinished", {"requestId": "R"}))
    assert v.inflight == 0
    # Right after zero, the silence has not matured yet.
    with pytest.raises(TimeoutError):
        v.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET / 2)
    # Waiting for the quiet period, though, it unblocks.
    v.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 4)


def test_networkidle_unblocks_by_TIMEOUT_not_by_an_event():
    """⛔ The condition comes true when NOTHING happens. If the wait slept
    until the next event, it would stay stuck in exactly the case it must
    succeed. Here no event arrives after the last one."""
    c, v = lifecycle()
    # A loaded document: networkidle implies load (see the class test).
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           ("Network.requestWillBeSent", {"requestId": "R"}),
           ("Network.requestFinished", {"requestId": "R"}))
    t0 = time.monotonic()
    v.wait_for_state("F1", "networkidle", timeout=5)
    assert time.monotonic() - t0 < 2, "unblocked too late"


# ── goto ────────────────────────────────────────────────────────────────────

def test_a_NULL_navigationId_is_not_an_error():
    """The protocol declares it Nullable: it happens when the navigation
    does not create a new document (an anchor). Waiting for a load there
    would be a timeout on something that succeeded.

    The engine's same-document event is what `goto` waits for instead, and
    here it arrives BEFORE the command's reply, which must still count."""
    c, v = lifecycle({"Page.navigate": {"navigationId": None}})
    events(v, ("Page.frameAttached", {"frameId": "F1"}))
    real_send = c.send

    def send(method, params=None, session=None, timeout=30):
        if method == "Page.navigate":
            events(v, ("Page.sameDocumentNavigation",
                       {"frameId": "F1", "url": "http://a/#x"}))
        return real_send(method, params, session, timeout)
    c.send = send
    result = v.goto("http://a/#x", timeout=1)
    assert result == {"navigationId": None, "landed": None,
                      "url": "http://a/#x"}


def test_goto_without_a_main_frame_SAYS_SO():
    c, v = lifecycle()
    with pytest.raises(RuntimeError) as e:
        v.goto("http://a/")
    assert "main frame" in str(e.value)


def test_goto_until_None_returns_once_the_navigation_has_started():
    """WebDriver's "none" page load strategy: the reply says the engine has
    started ours, and nothing after it is waited for - not even the commit,
    which here never comes."""
    c, v = lifecycle({"Page.navigate": {"navigationId": "N1"}})
    events(v, ("Page.frameAttached", {"frameId": "F1"}))
    began = time.monotonic()
    result = v.goto("http://slow/", until=None, timeout=5)
    assert time.monotonic() - began < 1
    assert result["navigationId"] == "N1"
    assert [m for m, _, _ in c.sent] == ["Page.navigate"]


def test_goto_with_an_invented_state_is_refused_before_it_navigates():
    c, v = lifecycle({"Page.navigate": {"navigationId": "N1"}})
    events(v, ("Page.frameAttached", {"frameId": "F1"}))
    with pytest.raises(ValueError, match="unknown state"):
        v.goto("http://a/", until="loaded")
    assert c.sent == []


def test_goto_networkidle_waits_for_ITS_OWN_document_not_the_quiet_old_one():
    """⛔ The old page's silence must not satisfy the wait for the new one.

    Measured on 2026-10-03: a production single-page login app loaded and went
    quiet, then `goto(<another site>, wait_until="networkidle")` returned at
    once with no Response while the browser was still on the old page, so a
    caller reported a same-document navigation there. `navigationStarted` clears the states, and from then on
    `follows()` accepts the frame, but networkidle read only the GLOBAL
    request counter - zero, and quiet for seconds - so it was reached before
    the new document's request had even been sent.
    """
    c, v = lifecycle({"Page.navigate": {"navigationId": "N1"}})
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N0"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N0",
                                         "url": "http://old/"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    time.sleep(IDLE_QUIET * 1.5)  # the old page has gone quiet

    real_send = c.send

    def send(method, params=None, session=None, timeout=30):
        out = real_send(method, params, session, timeout)
        if method == "Page.navigate":
            # the browser starts ours; its document has not answered yet
            events(v, ("Page.navigationStarted",
                       {"frameId": "F1", "navigationId": "N1"}))
        return out
    c.send = send

    with pytest.raises(TimeoutError) as e:
        v.goto("http://new/", until="networkidle", timeout=IDLE_QUIET * 2)
    # Playwright's words: the time in the message, the awaited state in the log.
    assert str(e.value) == "Timeout %sms exceeded." % round(IDLE_QUIET * 2000)
    assert e.value.log == ['  - navigating to "http://new/", waiting until "networkidle"']

    # once ours commits and loads, and the network is quiet, it is reached
    events(v, ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N1",
                                            "url": "http://new/"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    v.wait_for_state("F1", "networkidle", navigation="N1",
                     timeout=IDLE_QUIET * 4)
    assert v.frames["F1"].url == "http://new/"


@pytest.mark.parametrize("anchored", [True, False],
                         ids=["anchored", "unanchored"])
def test_networkidle_is_never_reached_on_a_document_that_has_not_loaded(anchored):
    """The class behind the goto case above: networkidle is the last of the
    four states, so it implies `load` the way `load` implies
    `domcontentloaded`, and ONE definition says so, for every wait.

    While a navigation is on its way, a wait anchored on it waits for its
    document, and an unanchored one answers for the committed document, which
    is still the old one. Playwright clears them at the commit and not at the request (server/frames.ts at 654e165b:
    `_onClearLifecycle` is called on commit, line 276; `frameRequestedNavigation`, lines 228-242, clears nothing).

    Known-bad: answer networkidle from the request counter alone again, or
    gate it on `load` for one kind of wait only.
    """
    c, v = lifecycle()
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N0"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N0",
                                         "url": "http://old/"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    time.sleep(IDLE_QUIET * 1.5)  # the old page has gone quiet
    events(v, ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N1"}))
    nav = {"navigation": "N1"} if anchored else {}

    if anchored:
        with pytest.raises(TimeoutError) as e:
            v.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 2, **nav)
        assert "networkidle" in str(e.value)
    else:
        v.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 2)
        assert v.frames["F1"].url == "http://old/"

    events(v, ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N1",
                                            "url": "http://new/"}))
    assert v.frames["F1"].states == {"commit"}, "the old document's states survived the commit"
    events(v, ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    v.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 4, **nav)
    assert "networkidle" in v.frames["F1"].states


def test_networkidle_is_born_once_and_announced_without_anyone_waiting():
    """networkidle is a STATE of the document, born in one place and handed
    to whoever listens, like `load`.

    It used to exist only as a predicate evaluated inside `wait_for_state`, so
    nothing could tell the client: the server never emitted
    `loadstate {"add": "networkidle"}`, and `page.wait_for_load_state(
    "networkidle")` - which waits for exactly that event - timed out on a
    loaded, silent page. Measured on main 2026-10-04: load in 0.0 s,
    networkidle TimeoutError at 5 s.

    Known-bad: answer networkidle from a predicate inside the wait again, so
    nobody hears it unless somebody is waiting.
    """
    c, v = lifecycle()
    heard = []
    v.announce = lambda what, frame_id, url=None, **_: heard.append((what, frame_id))
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N0"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N0",
                                         "url": "http://a/"}),
           ("Network.requestWillBeSent", {"requestId": "R"}),
           ("Network.requestFinished", {"requestId": "R"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    time.sleep(IDLE_QUIET * 3)
    # The frame's birth is announced too, since 41.36.0: the frame tree is the
    # lifecycle's, and a client builds its frames from these announcements.
    # networkidle2 (at most two in flight) is born with it on a silent page.
    # ⛔ In no fixed order between the two: networkidle's quiet counts from the
    # last request event, networkidle2's from the last moment more than two
    # were in flight, which is earlier, so networkidle2 can fall due first and
    # the settle timer, set for the nearer deadline, announces it first (as
    # pyppeteer's networkidle2 comes before networkidle0). On a loaded runner
    # the two instants are milliseconds apart: main's CI on 946d1b8 heard
    # networkidle2 first, while every other run heard them in one settle.
    # The commit is announced too, since the page sends `navigated` from it.
    assert heard[:2] == [("frameAttached", "F1"), ("commit", "F1")], heard
    assert sorted(heard[2:]) == [("networkidle", "F1"), ("networkidle2", "F1")], heard
    announced = list(heard)
    assert "networkidle" in v.frames["F1"].states

    # A later request does not take it back (Playwright fires it once per
    # document); the next document does.
    events(v, ("Network.requestWillBeSent", {"requestId": "R2"}))
    assert "networkidle" in v.frames["F1"].states
    # The next navigation starting takes nothing away: the states are the committed document's, and Playwright
    # clears them at the commit (server/frames.ts at 654e165b: line 276, not lines 228-242).
    events(v, ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N1"}))
    assert "networkidle" in v.frames["F1"].states
    assert heard == announced, heard  # born once: nothing announced again
    events(v, ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N1", "url": "http://b/"}))
    assert v.frames["F1"].states == {"commit"}, "the previous document's states survived the commit"


def test_a_nested_frame_after_the_silence_does_not_take_networkidle_from_its_parent(monkeypatch):
    """A page with a frame that was quiet for the half second, then a request, then a nested frame: a
    `goto(..., "networkidle")` waiting for the main frame returns. Playwright's driver 1.61.0 can leave
    that wait pending for ever; our client keeps the state of a document until that document is replaced,
    whatever its children do.

    Known-bad: take networkidle from the parent when a child attaches or starts to navigate.

    No clock: the lifecycle's clock is replaced by a counter the test moves."""
    from invisible_core.juggler import lifecycle as lifecycle_module

    now = [1000.0]
    monkeypatch.setattr(lifecycle_module, "time", type("Clock", (), {"monotonic": staticmethod(lambda: now[0])}))
    c, v = lifecycle()
    heard = []
    v.announce = lambda what, frame_id, url=None, **_: heard.append((what, frame_id))
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N0"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N0",
                                         "url": "http://a/"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    now[0] += IDLE_QUIET * 3
    events(v, ("Network.dataReceived", {"requestId": "nothing"}))  # any event runs the settle
    assert ("networkidle", "F1") in heard, heard

    events(v, ("Network.requestWillBeSent", {"requestId": "R"}),
           ("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F2", "navigationId": "N1"}))
    assert "networkidle" in v.frames["F1"].states
    v.wait_for_state("F1", "networkidle")  # answers at once: the state is there
    assert "networkidle" not in v.frames["F2"].states
    assert heard.count(("networkidle", "F1")) == 1, heard


def test_the_silence_before_a_document_commits_does_not_count_for_it(monkeypatch):
    """⛔ networkidle's half second of quiet is the NEW document's, counted from its commit at the earliest, as in
    Playwright (`Frame._onClearLifecycle` restarts the idle timer at the commit).

    The known-bad input, from the wrapper's e2e `test_networkidle_is_reached_on_the_page_that_replaced_ours[/x50]`
    (Windows, PR #535, run 44636883786): `goto(".../ix50", "networkidle")` returned with the page still on /ix50, a page
    whose `load` handler opens a request the server holds and moves once its first bytes arrive. The parent finished
    /ix50's document request, then the frame changed process: nothing reaches the client while the content process
    is chosen and the document commits. The quiet was counted from that last request event, so the silence of the
    process swap was already half a second when `load` arrived, and networkidle was born on `load` itself, before the
    parent announced the held request of the page's `load` handler.

    No clock: the lifecycle's clock is replaced by a counter the test moves."""
    from invisible_core.juggler import lifecycle as lifecycle_module

    now = [1000.0]
    monkeypatch.setattr(lifecycle_module, "time", type("Clock", (), {"monotonic": staticmethod(lambda: now[0])}))
    c, v = lifecycle()
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N0"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N0", "url": "http://localhost/landed"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}),
           # our goto: the document request, seen and ended in the parent
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N1"}),
           ("Network.requestWillBeSent", {"requestId": "D1", "frameId": "F1", "navigationId": "N1",
                                          "url": "http://127.0.0.1/ix50"}),
           ("Network.requestFinished", {"requestId": "D1"}))
    now[0] += IDLE_QUIET * 1.2  # the process swap: no event
    events(v, ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N1", "url": "http://127.0.0.1/ix50"}),
           ("Page.eventFired", {"frameId": "F1", "name": "DOMContentLoaded"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    assert "networkidle" not in v.frames["F1"].states, "the silence before the commit counted for the new document"

    # the `load` handler's request, announced by the parent after `load`: held open until the page moves
    events(v, ("Network.requestWillBeSent", {"requestId": "H", "frameId": "F1", "url": "http://127.0.0.1/hold"}))
    now[0] += IDLE_QUIET * 10
    events(v, ("Network.responseReceived", {"requestId": "H"}))
    assert "networkidle" not in v.frames["F1"].states

    # the page moves; networkidle is born on the document that replaced it
    events(v, ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N2"}),
           ("Network.requestFailed", {"requestId": "H"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N2", "url": "http://localhost/landed"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    assert "networkidle" not in v.frames["F1"].states
    now[0] += IDLE_QUIET
    events(v, ("Network.dataReceived", {"requestId": "nothing"}))  # any event runs the settle
    assert "networkidle" in v.frames["F1"].states
    assert v.frames["F1"].url == "http://localhost/landed"


def test_a_same_document_goto_answers_after_the_engine_reports_it():
    """Upstream Playwright's `goto`, for a navigation that creates no
    document, waits for the frame's same-document navigation before it
    answers, so the client has the new URL when `goto` returns.

    This one answered the moment `Page.navigate` replied `navigationId: null`,
    before `Page.sameDocumentNavigation` had arrived: `page.url` kept the old
    URL until the NEXT call delivered the event. Measured on main 2026-10-04:
    `goto(url + "#sec")` returned with `page.url == url`, and after a second
    `goto(url + "#other")` it read `url + "#sec"` - one step behind.

    Known-bad: return on a null navigationId without waiting, or announce the
    URL after waking the waiter.
    """
    c, v = lifecycle({"Page.navigate": {"navigationId": None}})
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N0",
                                         "url": "http://a/"}))
    order = []
    v.announce = lambda what, frame_id, url=None, **_: order.append((what, url))
    real_send = c.send

    def send(method, params=None, session=None, timeout=30):
        out = real_send(method, params, session, timeout)
        if method == "Page.navigate":
            threading.Timer(0.2, events, (v, ("Page.sameDocumentNavigation", {
                "frameId": "F1", "url": "http://a/#x"}))).start()
        return out
    c.send = send

    result = v.goto("http://a/#x", timeout=5)
    order.append(("returned", result["url"]))
    assert order == [("sameDocument", "http://a/#x"),
                     ("returned", "http://a/#x")], order


def test_a_navigation_that_started_and_never_ended_is_named_as_ours():
    """A Dot's goto waited 45 s and said "the current navigation is nav-165,
    not our nav-165, which has not committed": the frame's navigation WAS
    ours, started and then neither committed nor aborted (the engine dropped
    the abort that document.open() caused, [B302]). The message has to say
    that, not contradict itself."""
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}))
    with pytest.raises(TimeoutError) as e:
        v.wait_for_state("F1", "domcontentloaded", navigation="B", timeout=0.3)
    msg = str(e.value)
    assert "not our B" not in msg, msg
    assert "our navigation B started and has neither committed nor been aborted" in msg, msg


# ── the navigations an action sets off (wait_for_action_signals) ────────────
#
# Firefox 157 submits a form as a PLANNED navigation (the retail's
# dom.forms.submit_async_navigation): it starts after the click returns. The
# engine brackets the plan with Page.linkClicked "before" / "after"; a click or
# a press waits for the bracket and for the navigation it started to commit.

def _committed_page():
    c, v = lifecycle()
    events(v,
           ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationStarted", {"frameId": "F1", "navigationId": "A"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "A", "url": "http://a/"}))
    return c, v


def test_an_action_that_navigates_nowhere_does_not_wait():
    c, v = _committed_page()
    since = v.mark("F1")
    started = time.monotonic()
    v.wait_for_action_signals("F1", since, timeout=5)
    assert time.monotonic() - started < 0.5


def test_a_planned_form_navigation_is_waited_for_until_it_commits():
    """The 157 order: the click's answer, then (7 ms later) the navigation."""
    c, v = _committed_page()
    since = v.mark("F1")
    events(v, ("Page.linkClicked", {"phase": "before"}))
    order = []
    def plan_runs():
        events(v, ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}),
               ("Page.linkClicked", {"phase": "after"}))
        time.sleep(0.2)
        order.append("committed")
        events(v, ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "B", "url": "http://a/post"}))
    threading.Timer(0.1, plan_runs).start()
    v.wait_for_action_signals("F1", since, timeout=5)
    order.append("returned")
    assert order == ["committed", "returned"], order
    assert v.frames["F1"].url == "http://a/post"


def test_the_commit_is_announced_before_the_wait_it_ends_returns():
    """The page sends `navigated` from this announcement, so the client has
    the new URL when click() answers. Sent from the page's own listener,
    which runs after the lifecycle's, it raced the answer: on a 157 engine
    `page.click("#next")` returned with `page.url` still on the page it had
    left (2026-10-27).

    Known-bad: no `commit` announcement, or one made after the waiter is woken.
    """
    c, v = _committed_page()
    since = v.mark("F1")
    order = []
    v.announce = lambda what, fid, url=None, **detail: order.append(
        (what, url, detail))
    events(v, ("Page.linkClicked", {"phase": "before"}))
    threading.Timer(0.1, events, (v,
        ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}),
        ("Page.linkClicked", {"phase": "after"}),
        ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "B",
                                      "url": "http://a/next", "name": "n"}))).start()
    v.wait_for_action_signals("F1", since, timeout=5)
    order.append("returned")
    assert order == [("commit", "http://a/next", {"name": "n", "navigation": "B"}),
                     "returned"], order


def test_a_document_re_announced_is_a_commit_without_a_navigation():
    """A new PageAgent re-sends its committed document without an id: the
    page must not take it for a navigation of its own."""
    c, v = _committed_page()
    heard = []
    v.announce = lambda what, fid, url=None, **detail: heard.append((what, detail))
    events(v, ("Page.navigationCommitted", {"frameId": "F1", "url": "http://a/"}))
    assert ("commit", {"name": v.frames["F1"].name, "navigation": None}) in heard, heard


def test_a_re_announced_document_keeps_its_children_and_a_new_one_retires_them():
    """The children of a document belong to it: a commit without an id, or
    with the id already committed, is that document announced again by a new
    PageAgent and must not detach them (nothing attaches them back); only a
    commit with a new navigation id retires them."""
    c, v = _committed_page()
    gone = []
    v.announce = lambda what, fid, url=None, **detail: (
        gone.append(fid) if what == "frameDetached" else None)
    events(v, ("Page.navigationCommitted", {"frameId": "F1", "url": "http://a/"}),
           ("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "A",
                                         "url": "http://a/"}),
           ("Page.navigationCommitted", {"frameId": "F1", "url": "http://a/"}))
    assert set(v.frames) == {"F1", "F2"} and gone == [], (v.frame_tree(), gone)
    events(v, ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "B",
                                         "url": "http://a/"}))
    assert set(v.frames) == {"F1"} and gone == ["F2"], (v.frame_tree(), gone)


def test_a_plan_that_opens_elsewhere_ends_with_its_after(later):
    """A link with target=_blank: before and after, and no navigation here."""
    c, v = _committed_page()
    since = v.mark("F1")
    events(v, ("Page.linkClicked", {"phase": "before"}))
    later(0.1, events, v, ("Page.linkClicked", {"phase": "after"}))
    started = time.monotonic()
    v.wait_for_action_signals("F1", since, timeout=5)
    assert 0.05 < time.monotonic() - started < 2


def test_an_aborted_navigation_ends_the_wait():
    c, v = _committed_page()
    since = v.mark("F1")
    events(v, ("Page.navigationStarted", {"frameId": "F1", "navigationId": "B"}))
    threading.Timer(0.1, events, (v, ("Page.navigationAborted", {
        "frameId": "F1", "navigationId": "B", "errorText": "NS_BINDING_ABORTED"}))).start()
    v.wait_for_action_signals("F1", since, timeout=5)


def test_a_same_document_navigation_ends_the_wait():
    c, v = _committed_page()
    since = v.mark("F1")
    events(v, ("Page.sameDocumentNavigation", {"frameId": "F1", "url": "http://a/#x"}))
    v.wait_for_action_signals("F1", since, timeout=5)


def test_a_plan_that_never_starts_times_out_and_says_so():
    c, v = _committed_page()
    since = v.mark("F1")
    events(v, ("Page.linkClicked", {"phase": "before"}))
    with pytest.raises(TimeoutError) as e:
        v.wait_for_action_signals("F1", since, timeout=0.3)
    assert "1 planned navigation(s) not started" in str(e.value)


def test_an_after_without_a_before_does_not_go_below_zero():
    c, v = _committed_page()
    events(v, ("Page.linkClicked", {"phase": "after"}))
    since = v.mark("F1")
    v.wait_for_action_signals("F1", since, timeout=1)
    assert v._link_clicks == 0


# ── HTTPS-First's fall back to http ─────────────────────────────────────────
# The order measured in the browser on a site with no https (Firefox 77): the
# upgraded request fails, the http navigation N2 starts, THEN N1 is aborted.

def _request(rid, nav, url, redirected_from=None):
    p = {"requestId": rid, "frameId": "F1", "navigationId": nav, "url": url,
         "method": "GET"}
    if redirected_from:
        p["redirectedFrom"] = redirected_from
    return ("Network.requestWillBeSent", p)


def _upgrade(https_ends="failed", second="http://a/"):
    """N1 goes to http://a/, is upgraded, gives way to N2 at `second`."""
    out = [("Page.navigationStarted", {"frameId": "F1", "navigationId": "N1"}),
           _request("R1", "N1", "http://a/"),
           ("Network.responseReceived", {"requestId": "R1", "status": 307}),
           _request("R2", "N1", "https://a/", "R1")]
    if https_ends == "failed":
        out.append(("Network.requestFailed", {"requestId": "R2",
                                              "errorCode": "NS_ERROR_CONNECTION_REFUSED"}))
    else:
        out.append(("Network.responseReceived", {"requestId": "R2",
                                                 "status": https_ends}))
    return out + [
        ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N2"}),
        _request("R3", "N2", second),
        ("Page.navigationAborted", {"frameId": "F1", "navigationId": "N1",
                                    "errorText": "NS_BINDING_ABORTED"})]


def _lands(nav="N2", url="http://a/"):
    return [("Page.navigationCommitted", {"frameId": "F1", "navigationId": nav,
                                          "url": url}),
            ("Page.eventFired", {"frameId": "F1", "name": "load"})]


def _loaded_page(responses=None):
    c, v = lifecycle(responses)
    events(v, ("Page.frameAttached", {"frameId": "F1"}),
           ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N0",
                                         "url": "http://old/"}),
           ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    return c, v


def _after_the_reply(c, start):
    """Call `start` once the place of the reply of `Page.navigate` is taken, so what it delivers comes after that reply however
    long this thread is held: `send_placed` reads the place once `send` is back, and a timer started inside `send` can beat it."""
    real = c.send_placed

    def send_placed(method, *args, **kwargs):
        out = real(method, *args, **kwargs)
        if method == "Page.navigate":
            start()
        return out
    c.send_placed = send_placed


def _goto(sequence, url="http://a/"):
    c, v = _loaded_page({"Page.navigate": {"navigationId": "N1"}})
    _after_the_reply(c, lambda: threading.Timer(0.1, events, (v, *sequence)).start())
    return v.goto(url)


@pytest.mark.parametrize("https_ends", ["failed", 404])
def test_goto_follows_the_fall_back_to_http(https_ends):
    result = _goto(_upgrade(https_ends) + _lands())
    assert result["navigationId"] == "N2" == result["landed"]
    assert result["url"] == "http://a/"


def test_goto_follows_the_fall_back_when_the_second_request_comes_after_the_abort():
    steps = _upgrade()
    steps[-2], steps[-1] = steps[-1], steps[-2]
    assert _goto(steps + _lands())["navigationId"] == "N2"


def test_goto_answers_with_the_error_of_the_http_navigation_that_fails():
    with pytest.raises(NavigationError) as failed:
        _goto(_upgrade() + [("Page.navigationAborted", {
            "frameId": "F1", "navigationId": "N2",
            "errorText": "NS_ERROR_NET_RESET"})])
    assert str(failed.value) == "NS_ERROR_NET_RESET"


@pytest.mark.parametrize("why, steps", [
    ("https answered", _upgrade(200) + _lands()),
    ("another address", _upgrade(second="http://b/") + _lands(url="http://b/")),
    ("never upgraded", [
        ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N1"}),
        _request("R1", "N1", "http://a/"),
        ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N2"}),
        _request("R3", "N2", "http://a/"),
        ("Page.navigationAborted", {"frameId": "F1", "navigationId": "N1",
                                    "errorText": "NS_BINDING_ABORTED"})]),
])
def test_goto_keeps_the_abort_when_it_is_not_the_fall_back(why, steps):
    with pytest.raises(NavigationError) as failed:
        _goto(steps)
    assert str(failed.value) == "NS_BINDING_ABORTED", why


@pytest.mark.parametrize("started_first", [True, False])
def test_goto_takes_the_successor_the_engine_names(started_first):
    """Firefox 78 names it on the abort, whichever of the two comes first."""
    started = ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N2"})
    aborted = ("Page.navigationAborted", {
        "frameId": "F1", "navigationId": "N1", "errorText": "NS_BINDING_ABORTED",
        "httpsFirstFallbackNavigationId": "N2"})
    result = _goto([("Page.navigationStarted", {"frameId": "F1", "navigationId": "N1"}),
                    *((started, aborted) if started_first else (aborted, started))]
                   + _lands())
    assert result["navigationId"] == "N2"


@pytest.mark.parametrize("command", ["reload", "go_back", "go_forward"])
def test_a_history_command_follows_the_fall_back(command):
    """The three wait in `wait_for_new_navigation`, whatever the command."""
    c, v = _loaded_page()
    since = v.mark("F1")
    steps = _upgrade()
    events(v, steps[0])
    threading.Timer(0.2, events, (v, *steps[1:], *_lands())).start()
    assert v.wait_for_new_navigation("F1", since, "load") == "N2"


def test_a_click_waits_for_the_http_document():
    c, v = _loaded_page()
    since = v.mark("F1")
    events(v, *_upgrade())
    threading.Timer(0.2, events, (v, *_lands())).start()
    v.wait_for_action_signals("F1", since, 2)
    assert v.frames["F1"].url == "http://a/"


# The orders of the browser's own log when the page navigates while a `goto` waits (Firefox 77, run 51337976918 of the wrapper).

def _nav(kind, nav, **more):
    return ("Page.navigation" + kind, dict({"frameId": "F1", "navigationId": nav}, **more))


def _abort(nav):
    return _nav("Aborted", nav, errorText="NS_BINDING_ABORTED")


def _promoted(nav, url="http://a/", first="R1", https="failed"):
    """`nav` asks `url`, which HTTPS-First upgrades; the https request fails, or is left pending."""
    out = [_request(first, nav, url),
           ("Network.responseReceived", {"requestId": first, "status": 307}),
           _request(first + "s", nav, "https://" + url[len("http://"):], first)]
    if https == "failed":
        out.append(("Network.requestFailed", {"requestId": first + "s", "errorCode": "NS_BINDING_ABORTED"}))
    return out


def _goto_in_batches(before, during=(), after=(), url="http://a/"):
    """`goto` with the events in the order given: `before` arrives at once (the waiter wakes after all of it),
    `during` while the question after an abort is answered, `after` later. Returns (result or error, commands)."""
    c, v = _loaded_page({"Page.navigate": {"navigationId": "N1"}})
    real_send = c.send
    pending = [list(during)]

    def deliver(steps):
        with v._cv:
            events(v, *steps)

    def send(method, *args, **kwargs):
        out = real_send(method, *args, **kwargs)
        if method == "Page.describeNode" and pending:
            deliver(pending.pop())
        return out

    def later():
        threading.Timer(0.1, deliver, (before,)).start()
        threading.Timer(0.4, deliver, (after,)).start()
    c.send = send
    _after_the_reply(c, later)
    return v.goto(url), [m for m, _, _ in c.sent]


_PAGE_GOES_ELSEWHERE = [_nav("Started", "P"), *_promoted("P", "http://a/elsewhere", "P1", https="pending"), _abort("P")]


@pytest.mark.parametrize("cell", ["direct-mute-location", "proxy-mute-link"])
def test_the_fall_back_is_found_past_a_navigation_of_the_page(cell):
    before = [_nav("Started", "N1"), *_promoted("N1"), _abort("N1"), _nav("Started", "N2"),
              _request("R3", "N2", "http://a/"), *_PAGE_GOES_ELSEWHERE]
    result, _ = _goto_in_batches(before, after=_lands())
    assert result["navigationId"] == "N2" == result["landed"], cell


def test_the_fall_back_is_found_when_its_start_comes_after_the_abort_is_read():
    result, sent = _goto_in_batches(
        [_nav("Started", "N1"), *_promoted("N1"), _abort("N1")],
        during=[_nav("Started", "N2"), _request("R3", "N2", "http://a/")], after=_lands())
    assert result["navigationId"] == "N2" == result["landed"]
    assert sent.count("Page.describeNode") == 1


@pytest.mark.parametrize("cell", ["proxy-mute-location-the-http-address", "socks5-mute-link-the-http-address"])
def test_a_navigation_of_the_page_to_the_http_address_is_not_the_fall_back_of_an_https_goto(cell):
    before = [_nav("Started", "N1"), _request("R1", "N1", "https://a/"),
              ("Network.requestFailed", {"requestId": "R1", "errorCode": "NS_BINDING_ABORTED"}), _nav("Started", "P"),
              *_promoted("P", first="P1", https="pending"), _abort("N1")]
    after = [("Network.requestFailed", {"requestId": "P1s", "errorCode": "NS_BINDING_ABORTED"}), _nav("Started", "N2"),
             _request("R3", "N2", "http://a/"), _abort("P"), *_lands()]
    with pytest.raises(NavigationError) as failed:
        _goto_in_batches(before, after=after, url="https://a/")
    assert str(failed.value) == "NS_BINDING_ABORTED", cell


def test_the_fall_back_of_a_site_reached_by_a_redirect():
    before = [_nav("Started", "N1"), _request("R0", "N1", "http://from/"),
              ("Network.responseReceived", {"requestId": "R0", "status": 302}),
              _request("R1", "N1", "http://a/", "R0"), ("Network.responseReceived", {"requestId": "R1", "status": 307}),
              _request("R2", "N1", "https://a/", "R1"),
              ("Network.requestFailed", {"requestId": "R2", "errorCode": "NS_ERROR_CONNECTION_REFUSED"}),
              _nav("Started", "N2"), _request("R3", "N2", "http://a/"), _abort("N1")]
    result, _ = _goto_in_batches(before, after=_lands(), url="http://from/")
    assert result["navigationId"] == "N2"


# The orders the engine does not promise (wrapper run 51489830247, job 159123745487, a site whose https never answers): the
# http document commits before the abort of the upgraded load, or before the end of its https request, is told.

_MUTE = [_nav("Started", "N1"), *_promoted("N1", https="pending"), _nav("Started", "N2"), _request("R3", "N2", "http://a/")]
_HTTPS_ENDS = ("Network.requestFailed", {"requestId": "R1s", "errorCode": "NS_BINDING_ABORTED"})


@pytest.mark.parametrize("before, after", [
    (_MUTE + _lands(), [_abort("N1"), _HTTPS_ENDS]),
    (_MUTE + _lands(), []),
    (_MUTE + [_abort("N1")] + _lands(), [_HTTPS_ENDS]),
    (_MUTE + [_abort("N1")], _lands()),
], ids=["commit-then-abort", "no-abort", "commit-before-the-https-end", "https-never-ends"])
def test_the_http_document_is_the_fall_back_whenever_the_abort_and_the_https_end_are_told(before, after):
    result, _ = _goto_in_batches(before, after=after)
    assert result["navigationId"] == "N2" == result["landed"]
    assert result["url"] == "http://a/"


@pytest.mark.parametrize("why, steps", [
    ("https answered", [_nav("Started", "N1"), *_promoted("N1", https="pending"),
                        ("Network.responseReceived", {"requestId": "R1s", "status": 200}),
                        _nav("Started", "N2"), _request("R3", "N2", "http://a/"), *_lands()]),
    ("another address", [_nav("Started", "N1"), *_promoted("N1", https="pending"), _nav("Started", "N2"),
                         _request("R3", "N2", "http://b/"), *_lands(url="http://b/")]),
    ("never upgraded", [_nav("Started", "N1"), _request("R1", "N1", "http://a/"), _nav("Started", "N2"),
                        _request("R3", "N2", "http://a/"), *_lands()]),
])
def test_a_commit_told_before_the_abort_interrupts_when_it_is_not_the_fall_back(why, steps):
    with pytest.raises(NavigationError) as failed:
        _goto_in_batches(steps)
    assert "is interrupted by another navigation" in str(failed.value), why


def test_an_https_goto_is_interrupted_by_the_http_document_committed_before_the_abort():
    steps = [_nav("Started", "N1"), _request("R1", "N1", "https://a/"), _nav("Started", "N2"),
             _request("R3", "N2", "http://a/"), *_lands()]
    with pytest.raises(NavigationError) as failed:
        _goto_in_batches(steps, url="https://a/")
    assert "is interrupted by another navigation" in str(failed.value)


@pytest.mark.parametrize("after", [[_abort("N1"), _HTTPS_ENDS], []], ids=["commit-then-abort", "no-abort"])
def test_a_history_command_and_a_click_get_the_http_document_whenever_the_abort_is_told(after):
    c, v = _loaded_page()
    since = v.mark("F1")
    events(v, _MUTE[0])
    threading.Timer(0.2, events, (v, *_MUTE[1:], *_lands(), *after)).start()
    assert v.wait_for_new_navigation("F1", since, "load") == "N2"
    v.wait_for_action_signals("F1", since, 2)
    assert v.frames["F1"].url == "http://a/"


# The page's own navigation to the same http address, while our load is still on https. It is upgraded too and falls back.
_PAGE = [_nav("Started", "N1"), *_promoted("N1", https="pending"), _nav("Started", "P"), *_promoted("P", first="P1"),
         _nav("Started", "Q"), _request("Q1", "Q", "http://a/")]
_PLAIN_PAGE = [_nav("Started", "N1"), *_promoted("N1", https="pending"), _nav("Started", "P"), _request("P1", "P", "http://a/")]


@pytest.mark.parametrize("before, after", [
    (_PLAIN_PAGE + _lands("P"), [_abort("N1")]),
    (_PAGE + _lands("Q"), [_abort("N1"), _abort("P")]),
    (_PAGE + [_abort("N1"), _abort("P")] + _lands("Q"), []),
], ids=["not-upgraded", "upgraded-commit-first", "upgraded-aborts-first"])
def test_a_goto_ends_on_the_document_when_the_page_goes_to_the_same_address(before, after):
    result, _ = _goto_in_batches(before, after=after)
    assert result["url"] == "http://a/"
    assert result["landed"] == before[-2][1]["navigationId"]


def test_an_abort_with_no_navigation_after_it_is_the_error_after_one_question():
    with pytest.raises(NavigationError) as failed:
        _goto_in_batches([_nav("Started", "N1"), *_promoted("N1"), _abort("N1")])
    assert str(failed.value) == "NS_BINDING_ABORTED"


def test_the_fall_back_is_found_past_two_navigations_of_the_page():
    pages = [_nav("Started", "P"), _request("P1", "P", "http://a/x"), _abort("P"),
             _nav("Started", "Q"), _request("Q1", "Q", "http://a/y")]
    before = [_nav("Started", "N1"), *_promoted("N1"), _abort("N1"), *pages,
              _nav("Started", "N2"), _request("R3", "N2", "http://a/"), _abort("Q")]
    result, _ = _goto_in_batches(before, after=_lands())
    assert result["navigationId"] == "N2"


# `replaced="follow"`, what pyppeteer's and Selenium's clients wait with. The engine says a stop from the browser's own process
# before the page's process has said what stopped it, so what took the place arrives only with the answer of the question that
# the wait asks the page (`Lifecycle._ask_the_page`).

def _followed(before, answers, after=(), history=False, silent=False):
    """A followed wait: `before` arrives at once, one batch of `answers` with each question asked of the page, `after` behind the last one.
    Returns (the landed navigation, the number of questions)."""
    c, v = _loaded_page({"Page.navigate": {"navigationId": "N1"}})
    real_send = c.send
    answers = [list(a) for a in answers]

    def deliver(steps):
        with v._cv:
            events(v, *steps)

    def send(method, *args, **kwargs):
        out = real_send(method, *args, **kwargs)
        if method == "Page.describeNode":
            if answers:
                batch = answers.pop(0)
                deliver(batch if answers else batch + list(after))
            if silent:
                raise ReplyTimeout("no reply")
        return out
    c.send = send
    _after_the_reply(c, lambda: threading.Timer(0.1, deliver, (before,)).start())
    if history:
        since = v.mark("F1")
        deliver(before)
        landed = v.wait_for_new_navigation("F1", since, "load", timeout=None, replaced="follow")
    else:
        landed = v.goto("http://a/", timeout=None, replaced="follow")["landed"]
    return landed, [m for m, _, _ in c.sent].count("Page.describeNode")


@pytest.mark.timeout(30)
@pytest.mark.parametrize("history", [False, True])
def test_a_followed_wait_goes_on_to_what_the_page_had_not_yet_said(history):
    landed, asked = _followed([_nav("Started", "N1"), _abort("N1")], [[_nav("Started", "N2")]], _lands(), history)
    assert (landed, asked) == ("N2", 1)


@pytest.mark.timeout(30)
def test_a_followed_wait_goes_on_through_a_second_stop():
    landed, asked = _followed([_nav("Started", "N1"), _abort("N1")],
                              [[_nav("Started", "N2"), _abort("N2")], [_nav("Started", "N3")]], _lands("N3"))
    assert (landed, asked) == ("N3", 2)


@pytest.mark.timeout(30)
@pytest.mark.parametrize("before", [
    [_nav("Started", "N1"), _abort("N1")],
    [_nav("Started", "N1"), _abort("N1"), _nav("Started", "N2"), _abort("N2")],
], ids=["window.stop", "the replacement stopped too"])
def test_a_followed_wait_with_nothing_in_the_place_of_the_stopped_one_keeps_the_error(before):
    with pytest.raises(NavigationError) as failed:
        _followed(before, [])
    assert str(failed.value) == "NS_BINDING_ABORTED"


@pytest.mark.timeout(30)
def test_a_followed_wait_whose_page_does_not_answer_after_a_stop_times_out():
    with pytest.raises(TimeoutError, match="did not answer"):
        _followed([_nav("Started", "N1"), _abort("N1")], [], silent=True)


@pytest.mark.timeout(30)
def test_the_mark_after_a_stop_has_what_the_page_said_before_it_answered():
    """A `document.open()` that stopped the navigation: its same-document change comes from the page's process, later."""
    c, v = _loaded_page()
    real_send = c.send

    def send(method, *args, **kwargs):
        real_send(method, *args, **kwargs)
        events(v, ("Page.sameDocumentNavigation", {"frameId": "F1", "url": "http://old/x"}))
    c.send = send
    before = v.mark("F1")
    assert v.mark_after_a_stop("F1", None).same_document == before.same_document + 1


@pytest.mark.timeout(30)
def test_the_mark_of_a_page_that_does_not_answer_after_a_stop_times_out():
    c, v = _loaded_page()

    def send(method, *args, **kwargs):
        raise ReplyTimeout("no reply")
    c.send = send
    with pytest.raises(TimeoutError, match="did not answer"):
        v.mark_after_a_stop("F1", None)


# ── a goto that follows a replacing navigation ──────────────────────────────
# `replaced="follow"` follows only a stop: a load that failed is its error, even
# when the browser's error page has already started when the waiter wakes.

def _follow(sequence):
    """A `goto` of http://a/ that follows, the whole `sequence` told before it
    looks again (the lock is held while the events are delivered)."""
    c, v = _loaded_page({"Page.navigate": {"navigationId": "N1"}})

    def at_once():
        with v._cv:
            events(v, *sequence)

    _after_the_reply(c, lambda: threading.Timer(0.1, at_once).start())
    return v.goto("http://a/", replaced="follow")


def test_a_following_goto_answers_with_the_error_when_the_error_page_has_started():
    with pytest.raises(NavigationError) as failed:
        _follow([_nav("Started", "N1"),
                 _nav("Aborted", "N1", errorText="NS_ERROR_OFFLINE"),
                 _nav("Started", "N2")])
    assert str(failed.value) == "NS_ERROR_OFFLINE"


def test_a_following_goto_still_follows_a_stop():
    result = _follow([_nav("Started", "N1"), _nav("Started", "N2"), _abort("N1")]
                     + _lands(url="http://b/"))
    assert result["landed"] == "N2"


def test_a_following_goto_takes_the_fall_back_the_engine_names_on_a_connection_error():
    result = _follow([_nav("Started", "N1"), _nav("Started", "N2"),
                      _nav("Aborted", "N1", errorText="NS_ERROR_CONNECTION_REFUSED",
                           httpsFirstFallbackNavigationId="N2")]
                     + _lands())
    assert result["navigationId"] == "N2" == result["landed"]
