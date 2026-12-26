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
#: The limit of every wait below is a safety net: each one ends on an event.
NET = 10


class FakeConnection(EventListeners):
    def __init__(self):
        super().__init__()
        self.after_navigate = ()

    def send(self, method, params=None, session=None, timeout=30):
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


def answered(status, rid="R1"):
    return ("Network.responseReceived", {"requestId": rid, "status": status})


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
    result = v.goto(URL, timeout=NET)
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
    result = v.goto(URL, frame_id="F2", timeout=NET)
    assert (result["navigationId"], result["landed"], result["url"]) == ("N1", "N1", URL)


def test_a_click_that_navigates_ends_on_the_error_page_of_an_error_status_with_no_body():
    """`expect_navigation` and `reload`: the waiter wakes with every event up to the commit already in, and the
    error page's `DOMContentLoaded` is the last thing the engine says."""
    c, v = page()
    since = v.mark("F1")
    steps = main_answer(500, ERROR)
    c.feed(*steps[:-1])
    threading.Timer(0.1, c.feed, steps[-1:]).start()
    assert v.wait_for_new_navigation("F1", since, "load", timeout=NET) == "N1"


@pytest.mark.parametrize("text", ["NS_ERROR_CONNECTION_REFUSED", EMPTY])
def test_a_network_error_page_with_no_answer_still_raises(text):
    c, v = page()
    steps = (started("F1", "N1"), requested("F1", "N1"), failed(text), aborted("F1", "N1", text),
             started("F1", "N2"), committed("F1", "N2", URL), fired("F1", "DOMContentLoaded"))
    c.after_navigate = steps[:4]
    with pytest.raises(NavigationError) as error:
        v.goto(URL, timeout=NET)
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
        v.goto(URL, timeout=NET)
    assert str(error.value) == real


def test_a_frame_below_with_no_answer_raises_the_error_of_the_request():
    c, v = page()
    c.after_navigate = (started("F2", "N1"), requested("F2", "N1"), failed("NS_ERROR_UNKNOWN_HOST"),
                        started("F2", "N2"), aborted("F2", "N2", ERROR), fired("F2", "DOMContentLoaded"))
    with pytest.raises(NavigationError) as error:
        v.goto(URL, frame_id="F2", timeout=NET)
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
