"""A node the page takes away before the gesture gets nothing: a caller's handle
is told at once, a selector looks for the node that took its place.

The calls on the element answer `error:notconnected` and nobody read three of
them; `injected.selectText` and `injected.selectOptions` do not look at
`isConnected` at all (the same call has to ask). So a key went to whatever held
the focus and the action answered ok. And a handle whose node was gone was
retried until the timeout, as a selector is, where stock Playwright raises at
once: a handle names one node and no other will do.
"""
from __future__ import annotations

import ast
import inspect
import re

import pytest

from invisible_core.juggler import actions as actions_module
from invisible_core.juggler import deadline as deadline_module
from invisible_core.juggler.actions import Actions, ElementNotActionable
from invisible_core.juggler.connection import ProtocolError
from invisible_core.juggler import injected as injected_module
from invisible_core.juggler.injected import ContextDestroyed, EvaluationError

pytestmark = pytest.mark.unit

_DETACHED = "Protocol error (Page.scrollIntoViewIfNeeded): Node is detached from document"
_NO_LAYOUT = "Protocol error (Page.scrollIntoViewIfNeeded): Node does not have a layout object"
_QUAD = {"p1": {"x": 390, "y": 295}, "p2": {"x": 410, "y": 295},
         "p3": {"x": 410, "y": 305}, "p4": {"x": 390, "y": 305}}


class _Clock:
    """The clock of the action's deadline and of its pauses: only a pause moves
    it, so an action that keeps retrying reaches its limit at once."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture(autouse=True)
def _no_real_time(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(actions_module, "time", clock)
    monkeypatch.setattr(deadline_module, "time", clock)


class _Page:
    """A connection, an injected script and a keyboard without a browser. The
    selector finds "old" first and "new" after it; the node "old" left the
    document between the checks and the call on it. The answers are the
    bundle's: `focusNode` and `blurNode` say a node is not connected,
    `selectText` and `selectOptions` act on it unless the same call asks."""

    main_frame = "main"

    def __init__(self, *, gone=("old",), states=None, scroll=None, quads=None,
                 field=None):
        self.gone = set(gone)
        self.states = list(states or [])
        self.scroll = scroll
        self.quads = [_QUAD] if quads is None else quads
        self.field = list(field or [""])
        self.found = []
        self.log = []               # ("call", name, node) | ("key", text) | ("send", method, node)
        self.state_turns = 0

    # the connection
    def send(self, method, params=None, session=None, timeout=None):
        params = params or {}
        if method == "Page.getContentQuads":
            return {"quads": self.quads}
        self.log.append(("send", method, params.get("objectId")))
        return {}

    def post(self, method, params=None, session=None):
        pass

    # the injected script
    def context_id(self, frame, timeout=None):
        return "context"

    def query_selector(self, frame, selector, strict=False):
        element = "old" if not self.found else "new"
        self.found.append(element)
        return element

    def element_states(self, frame, element, states, unless_hidden=False):
        self.state_turns += 1
        answer = self.states.pop(0) if self.states else {"ok": True}
        if isinstance(answer, Exception):
            raise answer
        return answer

    def check_hit_target(self, frame, element, point):
        return "done"

    def frame_origin(self, frame):
        return {"x": 0, "y": 0}

    def scroll_into_view(self, frame, element, rect=None):
        if self.scroll is not None:
            self.scroll(rect)

    def scroll_element(self, frame, element, align):
        pass

    def call(self, frame, declaration, *args, **kw):
        node = args[0]["objectId"] if args else None
        gone = node in self.gone
        if declaration == Actions._FIELD_TEXT_JS:
            text = self.field.pop(0) if len(self.field) > 1 else self.field[0]
            return "error:notconnected" if gone else text
        name = re.search(r"injected\.([a-zA-Z]+)\(el", declaration).group(1)
        self.log.append(("call", name, node))
        if name == "retarget":
            return node
        asks = name in ("focusNode", "blurNode") or "isConnected" in declaration
        if gone and asks:
            return "error:notconnected"
        if name == "selectOptions":
            return {"indices": [0], "values": ["b"]}
        return "done"

    def dispose(self, frame, element):
        pass

    # the keyboard
    def press(self, key, dwell_ms=None):
        self.log.append(("key", key))

    def type(self, text, delay_ms=0.0):
        self.log.append(("key", text))


class _Acts:
    def next(self, name):
        return 0


def _actions(page):
    actions = Actions.__new__(Actions)
    actions.lifecycle = page
    actions.inj = page
    actions.c = page
    actions.keyboard = page
    actions.session = "s"
    actions.position = (0.0, 0.0)
    return actions


#: The places that call the injected script on the element and whose answer
#: says the node is gone: the method, the call, and how a test drives it.
_SITES = {
    "focus": ("focusNode", lambda a, **kw: a.focus("#e", **kw)),
    "press": ("focusNode", lambda a, **kw: a.press("#e", "a", **kw)),
    "_reach_field": ("focusNode", lambda a, **kw: a.type_text("#e", "x", **kw)),
    "blur": ("blurNode", lambda a, **kw: a.blur("#e", **kw)),
    "select_text": ("selectText", lambda a, **kw: a.select_text("#e", **kw)),
    "select_option": ("selectOptions", lambda a, **kw: a.select_option("#e", ["b"], **kw)),
}
#: The other calls on an element, and why nothing of this is theirs: the
#: retarget of a select is followed by the select's own call, `fill` writes
#: where the focus is, the field's text is read by its own check, and a
#: dispatched event on a node that is gone is ok in stock Playwright too.
_OTHERS = {("select_option", "retarget"), ("fill", "fill"),
           ("_FIELD_TEXT_JS", "retarget"), ("dispatch_event", "dispatchEvent")}


def test_every_call_on_the_element_is_one_of_the_known_places():
    """A seventh place would ignore the answer in silence: it has to be listed
    here, and a site in `_SITES` is driven by the tests below."""
    tree = ast.parse(inspect.getsource(actions_module))
    [cls] = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Actions"]
    found = set()
    for member in cls.body:
        if isinstance(member, ast.FunctionDef):
            name = member.name
        elif isinstance(member, ast.Assign):
            name = member.targets[0].id
        else:
            continue
        doc = ast.get_docstring(member, clean=False) if isinstance(member, ast.FunctionDef) else None
        for node in ast.walk(member):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value != doc:
                found.update((name, call) for call in re.findall(r"injected\.([a-zA-Z]+)\(el", node.value))
    assert found == {(method, call) for method, (call, _) in _SITES.items()} | _OTHERS


@pytest.mark.parametrize("site", sorted(_SITES))
def test_a_selector_acts_on_the_node_that_took_its_place(site):
    call, act = _SITES[site]
    page = _Page()
    act(_actions(page))
    assert page.found == ["old", "new"]
    calls = [e[2] for e in page.log if e[0] == "call" and e[1] == call]
    assert calls == ["old", "new"]
    assert not [e for e in page.log if e[0] == "send" and e[2] == "old"]
    # Nothing goes out before the call on the new node has said it is there.
    first_call_on_new = page.log.index(("call", call, "new"))
    assert not [e for e in page.log[:first_call_on_new] if e[0] in ("key", "send")]


@pytest.mark.parametrize("site", sorted(set(_SITES) - {"blur"}))
def test_a_handle_is_told_at_the_first_turn_and_nothing_goes_out(site):
    call, act = _SITES[site]
    page = _Page()
    with pytest.raises(EvaluationError, match="error:notconnected"):
        act(_actions(page), element_id="old")
    assert [e for e in page.log if e[0] == "call" and e[1] == call] == [("call", call, "old")]
    assert not [e for e in page.log if e[0] in ("key", "send")]


def test_blur_of_a_handle_answers_as_before():
    """Selenium's `clear` blurs the handle after its text is gone."""
    page = _Page()
    assert _actions(page).blur("#e", element_id="old") == "error:notconnected"


@pytest.mark.parametrize("frame_id, states", [
    (None, [{"ok": False, "missing": "error:notconnected"}]),
    ("child", [{"ok": True}, {"ok": False, "missing": "error:notconnected"}]),
])
def test_a_handle_gone_at_the_checks_is_told_at_once(frame_id, states):
    page = _Page(states=states)
    with pytest.raises(EvaluationError, match="error:notconnected"):
        _actions(page).press("#e", "a", element_id="old", frame_id=frame_id)
    assert page.state_turns == len(states)
    assert page.log == []


def test_a_handle_in_a_frame_that_navigated_is_told_at_once():
    page = _Page(states=[ContextDestroyed("Execution context was destroyed")])
    with pytest.raises(ContextDestroyed):
        _actions(page).press("#e", "a", element_id="old")
    assert page.state_turns == 1


def test_a_handle_the_engine_will_not_scroll_because_it_is_detached_is_told_at_once():
    def refuse(rect):
        raise ProtocolError(_DETACHED)

    page = _Page(scroll=refuse)
    with pytest.raises(ProtocolError, match="Node is detached"):
        _actions(page).press("#e", "a", element_id="old")
    assert page.state_turns == 1


def test_a_forced_handle_with_no_quad_asks_the_engine_and_is_told_it_is_detached():
    """`force` runs no check, so nothing else would say the node left."""
    asked = []

    def refuse(rect):
        asked.append(rect)
        raise ProtocolError(_DETACHED)

    page = _Page(scroll=refuse, quads=[])
    with pytest.raises(ProtocolError, match="Node is detached"):
        _actions(page).click("#e", element_id="old", force=True)
    assert asked == [None]


@pytest.mark.parametrize("opts", [{"element_id": "old"}, {}])
def test_a_forced_node_with_no_layout_ends_at_its_timeout_with_our_sentence(opts):
    def refuse(rect):
        raise ProtocolError(_NO_LAYOUT)

    page = _Page(scroll=refuse, quads=[], gone=())
    with pytest.raises(ElementNotActionable, match="has no quad"):
        _actions(page).click("#e", force=True, **opts)


def test_a_forced_handle_tried_once_asks_no_scroll():
    """Selenium's `clear`: once and forced keeps its answer."""
    asked = []
    page = _Page(scroll=asked.append, quads=[])
    with pytest.raises(ElementNotActionable, match="has no quad"):
        _actions(page).click("#e", element_id="old", force=True, once=True)
    assert asked == []


def test_a_handle_whose_field_goes_during_the_pause_gets_no_key():
    from invisible_core.juggler._behaviour import TypingPersona

    page = _Page(gone=())
    actions = _actions(page)
    actions.typing_persona = TypingPersona.from_seed(1)
    actions.acts = _Acts()
    real = page.call
    reads = []

    def goes(frame, declaration, *args, **kw):
        if declaration == Actions._FIELD_TEXT_JS:
            reads.append(declaration)
            if len(reads) == 2:
                page.gone.add("old")
        return real(frame, declaration, *args, **kw)

    page.call = goes
    with pytest.raises(EvaluationError, match="error:notconnected"):
        actions.type_text("#e", "x", element_id="old")
    assert len(reads) == 2
    assert not [e for e in page.log if e[0] == "key"]


@pytest.mark.parametrize("first", [{"ok": False, "missing": "enabled"}, ProtocolError(_NO_LAYOUT)])
def test_a_handle_that_is_not_ready_yet_is_waited_for_and_acted_on_once(first):
    turns = []

    def refuse_once(rect):
        turns.append(rect)
        if len(turns) == 1 and isinstance(first, ProtocolError):
            raise first

    states = [first] if isinstance(first, dict) else []
    page = _Page(states=states, scroll=refuse_once, gone=())
    _actions(page).press("#e", "a", element_id="old")
    assert [e for e in page.log if e[0] == "key"] == [("key", "a")]


@pytest.mark.parametrize("said, gone", [
    ('Failed "callFunction": browser::page[0f2a]/10/23622320129/17 is disposed.', True),
    ('Failed "getContentQuads": browser::page[0f2a]/root-23622320129 is disposed.', True),
    ('Failed "getFrameQuads": connector for namespace "page" in channel "browser::page[0f2a]/10/23622320129/17" is disposed.', False),
    ('Failed "send": content::10/23622320129/1 is disposed.', False),
    ('the object is disposed', False),
])
def test_only_the_engines_sentence_for_a_root_that_left_is_read_as_one(said, gone):
    """The sentence is `SimpleChannel.dispose` with the name a page gives the channel of a root (`ContentMux`, `bindToActor`)."""
    assert bool(injected_module.ROOT_GONE.search("Runtime.callFunction: " + said)) is gone
