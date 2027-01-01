"""A document the server answers with an error status and no body is an answer, not a lost navigation.

With no body to show, Firefox puts its own error page in the frame and ends the navigation with
NS_ERROR_NET_EMPTY_RESPONSE or NS_ERROR_NET_ERROR_RESPONSE: `goto` raised, `response.status` was never
readable, and in a frame below (where the engine tells the error page as an abort of another navigation,
never as a commit) `goto` and a click that navigates waited out their whole timeout. Playwright documents
that `goto` does not raise for a valid HTTP status.

The event sequences are the ones the released engine (firefox-79) delivered, Linux and Windows alike.
A state machine fed by events, tested by feeding it events.
"""
from __future__ import annotations

import threading

import pytest

from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.lifecycle import Lifecycle, NavigationError

pytestmark = pytest.mark.unit

URL = "http://h/a"
EMPTY, ERROR = "NS_ERROR_NET_EMPTY_RESPONSE", "NS_ERROR_NET_ERROR_RESPONSE"


class FakeConnection(EventListeners):
    def __init__(self):
        super().__init__()
        self.after_navigate = ()

    def send(self, method, params=None, session=None, timeout=None):
        if method != "Page.navigate":
            return None
        threading.Timer(0.1, self.feed, self.after_navigate).start()
        return {"navigationId": "N1"}

    def feed(self, *pairs):
        for method, params in pairs:
            self.dispatch_event(method, params, "S1")


def committed(frame, navigation, url):
    return ("Page.navigationCommitted", {"frameId": frame, "navigationId": navigation, "url": url})


def fired(frame, name):
    return ("Page.eventFired", {"frameId": frame, "name": name})


def started(frame, navigation):
    return ("Page.navigationStarted", {"frameId": frame, "navigationId": navigation})


def aborted(frame, navigation, text):
    return ("Page.navigationAborted", {"frameId": frame, "navigationId": navigation, "errorText": text})


def requested(frame, navigation, url=URL, rid="R1"):
    return ("Network.requestWillBeSent",
            {"requestId": rid, "frameId": frame, "navigationId": navigation, "url": url, "method": "GET"})


def answered(status, rid="R1", encoding=None):
    headers = [{"name": "content-encoding", "value": encoding}] if encoding else []
    return ("Network.responseReceived", {"requestId": rid, "status": status, "headers": headers})


def finished(size=0, rid="R1"):
    return ("Network.requestFinished", {"requestId": rid, "encodedBodySize": size, "transferSize": size})


def failed(error, rid="R1"):
    return ("Network.requestFailed", {"requestId": rid, "errorCode": error})


def page():
    """A loaded page with a loaded frame below it."""
    c = FakeConnection()
    v = Lifecycle(c, "S1")
    c.feed(("Page.frameAttached", {"frameId": "F1"}), committed("F1", "N0", "http://h/"), fired("F1", "load"),
           ("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}), committed("F2", "N0f", "http://h/i"),
           fired("F2", "load"))
    return c, v


def main_answer(status, text, url=URL):
    """The top document: the abort of the asked navigation, then the error page under a navigation of its own."""
    return (started("F1", "N1"), requested("F1", "N1", url), answered(status), failed(text), aborted("F1", "N1", text),
            started("F1", "N2"), committed("F1", "N2", url), fired("F1", "DOMContentLoaded"))


def frame_answer(status, text):
    """A frame below: the asked navigation gets no abort, the error page is an abort of another one."""
    return (started("F2", "N1"), requested("F2", "N1"), answered(status), failed(text), started("F2", "N2"),
            aborted("F2", "N2", text), fired("F2", "DOMContentLoaded"))


@pytest.mark.parametrize("status, text", [(404, EMPTY), (500, ERROR)])
def test_goto_answers_the_navigation_of_an_error_status_with_no_body(status, text):
    c, v = page()
    c.after_navigate = main_answer(status, text)
    try:
        result = v.goto(URL)
    except NavigationError as error:    # the answer is taken for a lost navigation
        result = error
    assert not isinstance(result, NavigationError), repr(result)
    assert (result["navigationId"], result["landed"], result["url"]) == ("N1", "N1", URL)
    assert v.frames["F1"].states >= {"commit", "domcontentloaded", "load"}
    assert v.frames["F1"].error_page and v.answered_empty("R1")


def test_the_content_written_over_the_error_page_says_its_own_load():
    c, v = page()
    c.feed(*main_answer(404, EMPTY))
    v.document_opened("F1")
    c.feed(fired("F1", "DOMContentLoaded"))
    assert not v.frames["F1"].error_page and "load" not in v.frames["F1"].states


def test_goto_of_a_frame_below_ends_on_the_error_page_of_an_error_status_with_no_body():
    c, v = page()
    c.after_navigate = frame_answer(500, ERROR)
    try:
        result = v.goto(URL, frame_id="F2")
    except TimeoutError as error:    # the navigation never ends
        result = error
    assert not isinstance(result, TimeoutError), repr(result)
    assert (result["navigationId"], result["landed"], result["url"]) == ("N1", "N1", URL)


def test_a_click_that_navigates_ends_on_the_error_page_of_an_error_status_with_no_body():
    """`expect_navigation` and `reload`: the waiter wakes with every event up to the commit already in, and the
    error page's `DOMContentLoaded` is the last thing the engine says."""
    c, v = page()
    since = v.mark("F1")
    steps = main_answer(500, ERROR)
    c.feed(*steps[:-1])
    threading.Timer(0.1, c.feed, steps[-1:]).start()
    assert v.wait_for_new_navigation("F1", since, "load") == "N1"


@pytest.mark.parametrize("text", ["NS_ERROR_CONNECTION_REFUSED", EMPTY])
def test_a_network_error_page_with_no_answer_still_raises(text):
    c, v = page()
    steps = (started("F1", "N1"), requested("F1", "N1"), failed(text), aborted("F1", "N1", text),
             started("F1", "N2"), committed("F1", "N2", URL), fired("F1", "DOMContentLoaded"))
    c.after_navigate = steps[:4]
    with pytest.raises(NavigationError) as error:
        v.goto(URL)
    assert str(error.value) == text
    c.feed(*steps[4:])
    assert "load" not in v.frames["F1"].states
    assert not v.frames["F1"].error_page and not v.answered_empty("R1")


@pytest.mark.parametrize("real", ["NS_ERROR_PROXY_BAD_GATEWAY", "NS_ERROR_PROXY_FORBIDDEN"])
def test_a_tunnel_a_proxy_refused_raises_the_error_of_the_request(real):
    c, v = page()
    c.after_navigate = (started("F1", "N1"), requested("F1", "N1"), failed(real), aborted("F1", "N1", ERROR),
                        started("F1", "N2"), committed("F1", "N2", URL), fired("F1", "DOMContentLoaded"))
    with pytest.raises(NavigationError) as error:
        v.goto(URL)
    assert str(error.value) == real


def test_a_frame_below_with_no_answer_raises_the_error_of_the_request():
    c, v = page()
    c.after_navigate = (started("F2", "N1"), requested("F2", "N1"), failed("NS_ERROR_UNKNOWN_HOST"),
                        started("F2", "N2"), aborted("F2", "N2", ERROR), fired("F2", "DOMContentLoaded"))
    with pytest.raises(NavigationError) as error:
        v.goto(URL, frame_id="F2")
    assert str(error.value) == "NS_ERROR_UNKNOWN_HOST"


@pytest.mark.parametrize("next_one, url", [
    ((requested("F1", "N2", "http://h/b", "R2"), answered(200, "R2"), committed("F1", "N2", "http://h/b")),
     "http://h/b"),
    ((committed("F1", "N2", "data:text/html,b"),), "data:text/html,b"),
])
def test_a_navigation_after_the_answer_that_is_not_its_error_page_stays_its_own(next_one, url):
    c, v = page()
    c.feed(started("F1", "N1"), requested("F1", "N1"), answered(404), failed(EMPTY), aborted("F1", "N1", EMPTY),
           started("F1", "N2"), *next_one, fired("F1", "load"))
    frame = v.frames["F1"]
    assert (frame.navigation, frame.url, frame.aborted["N1"]) == ("N2", url, EMPTY)
    assert frame.states >= {"commit", "load"}


def unsized_answer(status, size=0, encoding=None, late=False):
    """No Content-Length: the request ends well and the empty document commits. `late` is the other order the
    parent and the content process may deliver it in, the commit before the end of the request."""
    end = finished(size)
    document = (committed("F1", "N1", URL), fired("F1", "DOMContentLoaded"))
    return ((started("F1", "N1"), requested("F1", "N1"), answered(status, encoding=encoding))
            + (document + (end,) if late else (end,) + document))


def error_page_over():
    """The error page the engine loads over the empty document: a navigation with no request."""
    return (started("F1", "N2"), committed("F1", "N2", URL), fired("F1", "DOMContentLoaded"))


def watch(v):
    told = []
    v.announce = lambda what, frame_id, url=None, **detail: told.append((what, detail.get("navigation")))
    return told


@pytest.mark.parametrize("status, size, encoding, late", [
    (404, 0, None, False), (500, 0, None, False), (404, 0, None, True), (503, 20, "gzip", False)])
def test_an_answer_with_no_length_ends_on_its_error_page_and_is_told_once(status, size, encoding, late):
    c, v = page()
    told = watch(v)
    c.after_navigate = unsized_answer(status, size, encoding, late) + error_page_over()
    try:
        result = v.goto(URL)
    except TimeoutError as error:    # the navigation never ends
        result = error
    assert not isinstance(result, TimeoutError), repr(result)
    assert (result["navigationId"], result["landed"], result["url"]) == ("N1", "N1", URL)
    frame = v.frames["F1"]
    assert frame.error_page and frame.states >= {"commit", "domcontentloaded", "load"}
    assert [t for t in told if t[0] == "commit"] == [("commit", "N1")]
    # The body the engine held went with the document: the client is told it was empty.
    assert v.answered_empty("R1")


@pytest.mark.parametrize("status", [404, 500])
def test_an_error_page_over_a_document_that_never_committed_leaves_the_body_empty(status):
    """The same answer when the empty document commits nothing: the request ends well and the only commit is the
    error page's. The error page is what says the body was empty, not a commit of the document it replaces."""
    c, v = page()
    told = watch(v)
    c.after_navigate = (started("F1", "N1"), requested("F1", "N1"), answered(status), finished(0)) + error_page_over()
    result = v.goto(URL)
    assert (result["navigationId"], result["landed"], result["url"]) == ("N1", "N1", URL)
    assert v.frames["F1"].error_page
    assert [t for t in told if t[0] == "commit"] == [("commit", "N1")]
    assert v.answered_empty("R1")


@pytest.mark.parametrize("status, size", [(404, 0), (404, 9), (200, 0)])
def test_a_document_that_loads_keeps_what_comes_after_its_own(status, size):
    """A fulfilled body has no size either: once the document loaded, a navigation with no request is its own."""
    c, v = page()
    told = watch(v)
    c.feed(*unsized_answer(status, size), fired("F1", "load"), *error_page_over())
    frame = v.frames["F1"]
    assert (frame.navigation, frame.error_page) == ("N2", False)
    assert [t for t in told if t[0] == "commit"] == [("commit", "N1"), ("commit", "N2")]
    assert "load" not in frame.states
    assert not v.answered_empty("R1")


def test_a_request_of_the_page_after_an_answer_with_no_length_stays_its_own():
    c, v = page()
    told = watch(v)
    c.feed(*unsized_answer(404), started("F1", "N2"), requested("F1", "N2", URL, "R2"), answered(200, "R2"),
           finished(9, "R2"), committed("F1", "N2", URL), fired("F1", "DOMContentLoaded"))
    frame = v.frames["F1"]
    assert (frame.navigation, frame.error_page) == ("N2", False)
    assert [t for t in told if t[0] == "commit"] == [("commit", "N1"), ("commit", "N2")]
    assert "load" not in frame.states
    assert not v.answered_empty("R1")


def decided_wait(c, v, state, frame_id="F1"):
    """A wait on N1 the reader answers (`decided`), and what a listener behind the lifecycle heard, with the place the wait
    was decided at. The reader reads a wait again only when a message changed what it reads: nothing else wakes it."""
    heard = []
    c.add_listener(lambda method, params, session: heard.append(method))
    wait = v.state_wait(frame_id, state, navigation="N1", decided=lambda: heard.append("decided"))
    wait.arm()
    return wait, heard


@pytest.mark.parametrize("steps", [
    main_answer(404, EMPTY), unsized_answer(404) + error_page_over()], ids=["no-body", "no-length"])
def test_the_reader_decides_at_the_domcontentloaded_of_the_error_page(steps):
    c, v = page()
    wait, heard = decided_wait(c, v, "load")
    c.feed(*steps, ("Page.ready", {}))
    assert heard[-3:] == ["Page.eventFired", "decided", "Page.ready"] and heard.count("decided") == 1
    assert wait.result() == "N1"


def test_the_reader_decides_the_answered_navigation_when_one_of_its_own_starts_in_its_place():
    """The request of the next navigation was said before its start: it is not the error page, so the answered one
    ends at that start."""
    c, v = page()
    wait, heard = decided_wait(c, v, "load")
    c.feed(started("F1", "N1"), requested("F1", "N1"), answered(404), failed(EMPTY), aborted("F1", "N1", EMPTY),
           requested("F1", "N2", "http://h/b", "R2"), started("F1", "N2"), ("Page.ready", {}))
    assert heard[-3:] == ["Page.navigationStarted", "decided", "Page.ready"] and heard.count("decided") == 1
    with pytest.raises(NavigationError) as error:
        wait.result()
    assert str(error.value) == EMPTY


@pytest.mark.parametrize("frame, steps", [
    ("F1", (started("F1", "N1"), requested("F1", "N1"), failed("NS_ERROR_PROXY_BAD_GATEWAY"),
            aborted("F1", "N1", ERROR))),
    ("F2", (started("F2", "N1"), requested("F2", "N1"), failed("NS_ERROR_PROXY_BAD_GATEWAY"), started("F2", "N2"),
            aborted("F2", "N2", ERROR)))], ids=["top", "below"])
def test_the_reader_decides_at_the_abort_that_takes_the_error_of_the_request(frame, steps):
    c, v = page()
    wait, heard = decided_wait(c, v, "load", frame)
    c.feed(*steps, ("Page.ready", {}))
    assert heard[-3:] == ["Page.navigationAborted", "decided", "Page.ready"] and heard.count("decided") == 1
    with pytest.raises(NavigationError) as error:
        wait.result()
    assert str(error.value) == "NS_ERROR_PROXY_BAD_GATEWAY"
