"""A context-level init script has one place: the context's list, which the engine gives to every page of the context.

The client also put it in the list of each page already open, so those pages ran it twice in every later document, and removing it from
the context took away a page's own copy of the same source. What the real engine does with the one list is in
`tests/test_a_context_init_script_runs_once_e2e.py`.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.instance import Browser

pytestmark = pytest.mark.unit

TARGET, SESSION = "T1", "S1"


class _Engine(EventListeners):
    """The two lists the engine holds: the context's (`Browser.setInitScripts`) and one page's (`Page.setInitScripts`)."""

    def __init__(self):
        super().__init__()
        self.context_list = []
        self.page_list = []

    def send(self, method, params=None, session=None, timeout=None):
        if method == "Browser.setInitScripts":
            self.context_list = [s["script"] for s in params["scripts"] if s["script"]]
        if method == "Page.setInitScripts":
            self.page_list = [s["script"] for s in params["scripts"] if s["script"]]
        if method == "Browser.createBrowserContext":
            return {"browserContextId": "CTX"}
        return {}

    def send_async(self, method, params=None, session=None):
        result = self.send(method, params, session)
        return SimpleNamespace(wait=lambda timeout=None: (result, 0))

    def startup_send(self, method, params=None):
        return self.send(method, params)

    def runs(self):
        """What the next document of the page runs, as the engine builds it: the context's list, then the page's."""
        return self.context_list + self.page_list


def _a_page_already_open():
    engine = _Engine()
    context = Browser(engine, "151.0").new_context()
    engine.dispatch_event("Browser.attachedToTarget", {"sessionId": SESSION, "targetInfo": {
        "targetId": TARGET, "browserContextId": "CTX", "type": "page"}}, None)
    engine.dispatch_event("Page.frameAttached", {"frameId": "F1"}, SESSION)
    engine.dispatch_event("Page.ready", {}, SESSION)
    return engine, context, context.adopt(TARGET)


def test_a_script_of_the_context_runs_once_in_a_page_already_open():
    engine, context, _ = _a_page_already_open()
    context.add_init_script("a")
    assert engine.runs() == ["a"]
    context.remove_init_script("a")
    assert engine.runs() == []


def test_removing_it_from_the_context_keeps_the_page_s_own_copy():
    engine, context, page = _a_page_already_open()
    page.injected.add_init_script("a")
    context.add_init_script("a")
    assert engine.runs() == ["a", "a"]
    context.remove_init_script("a")
    assert engine.runs() == ["a"]
