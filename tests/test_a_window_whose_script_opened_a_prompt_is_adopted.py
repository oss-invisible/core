"""A window whose script opened a prompt is adopted while the prompt is open, and the prompt can then be accepted.

Such a window answers no command until the prompt is closed, and only a caller that holds its `Page` can close it: an adoption that
asks the page for anything waits for ever. The scripted engine says it as the real one does: from `Page.dialogOpened` on, no command
to that session is answered until `Page.handleDialog`.
"""
from __future__ import annotations

import pytest

from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.instance import Browser

pytestmark = pytest.mark.unit

TARGET, SESSION = "T1", "S1"


class _Engine(EventListeners):
    def __init__(self):
        super().__init__()
        self.sent = []
        self.prompt_open = False

    def send(self, method, params=None, session=None, timeout=None):
        self.sent.append((method, params, session))
        if session == SESSION and self.prompt_open:
            if method != "Page.handleDialog":
                raise TimeoutError("%s: no reply while the prompt is open" % method)
            self.prompt_open = False
        if method == "Browser.createBrowserContext":
            return {"browserContextId": "CTX"}
        return {}

    def startup_send(self, method, params=None):
        return self.send(method, params)

    def open_a_window_with_a_prompt(self, context_id):
        self.dispatch_event("Browser.attachedToTarget", {"sessionId": SESSION, "targetInfo": {
            "targetId": TARGET, "browserContextId": context_id, "openerId": "T0", "type": "page"}}, None)
        self.dispatch_event("Page.frameAttached", {"frameId": "F1"}, SESSION)
        self.dispatch_event("Page.ready", {}, SESSION)
        self.prompt_open = True
        self.dispatch_event("Page.dialogOpened", {"dialogId": "D1", "type": "alert", "message": "hello"}, SESSION)


def test_the_window_is_adopted_with_the_prompt_open_and_the_prompt_is_accepted():
    engine = _Engine()
    context = Browser(engine, "151.0").new_context()
    engine.open_a_window_with_a_prompt("CTX")
    page = context.adopt(TARGET)
    assert engine.prompt_open
    assert [method for method, _, session in engine.sent if session == SESSION] == []
    page.send("Page.handleDialog", {"dialogId": "D1", "accept": True})
    assert not engine.prompt_open


@pytest.mark.parametrize("make, address", [("new_context", {"browserContextId": "CTX"}), ("default_context", {})])
def test_every_context_declares_the_two_worlds_when_it_is_made(make, address):
    from invisible_core.juggler.injected import init_script_list

    engine = _Engine()
    getattr(Browser(engine, "151.0"), make)()
    lists = [params for method, params, _ in engine.sent if method == "Browser.setInitScripts"]
    assert lists == [dict(address, scripts=init_script_list(()))]
