"""While the hand hesitates before the first key the page can take the focus from the field: a notice that opens, a script that gives it to
another field. `type` and `fill` see it in the same look that sees the text change, give the focus back once, with a plain `focus()`, and the
pause starts again from there, as for any change the field shows. A page that takes it a second time, or had taken it before the first look
(in its own `focus`), keeps it: the text goes whole where the focus is, as with a person.
"""
from __future__ import annotations

import pytest

import invisible_core.juggler._behaviour as behaviour
import invisible_core.juggler.actions as actions_module
from invisible_core.juggler._behaviour import TypingPersona
from invisible_core.juggler.actions import Actions
from test_a_node_that_is_gone_is_not_acted_on import _Acts, _actions, _no_real_time, _Page  # noqa: F401 (the clock only a pause moves)

pytestmark = pytest.mark.unit

PAUSE_S = 0.8


def _typed(monkeypatch, takes, first=True):
    """What `type` does in a page whose field loses the focus at the looks of ``takes`` (1 is the one after the first) : the seconds from the
    last time the focus was given to the first key, how many times it was given back, and whether the field has it when the key goes."""
    monkeypatch.setattr(behaviour, "plan_hesitation", lambda *a, **k: PAUSE_S * 1000.0)
    page = _Page(gone=())
    actions = _actions(page)
    actions.typing_persona = TypingPersona.from_seed(1)
    actions.acts = _Acts()
    state = {"has": first, "looks": 0, "given": [], "key": None, "has_at_key": None}
    real = page.call

    def call(frame, declaration, *args, **kw):
        if declaration == Actions._FIELD_JS:
            if state["looks"] in takes:
                state["has"] = False
            state["looks"] += 1
            return ["abc", state["has"]]
        if declaration == "(injected, el) => el.focus()":
            assert kw.get("own_task"), "the focus given back has a task of its own"
            state["given"].append(actions_module.time.monotonic())
            state["has"] = True
            return None
        return real(frame, declaration, *args, **kw)

    def types(*args, **kw):
        state["key"], state["has_at_key"] = actions_module.time.monotonic(), state["has"]

    page.call, page.type = call, types
    began = actions_module.time.monotonic()
    actions.type_text("#e", "x", element_id="old")
    assert state["key"] is not None, "no key went"
    return state["key"] - (state["given"][-1] if state["given"] else began), len(state["given"]), state["has_at_key"]


@pytest.mark.parametrize("takes, first, given, has", [
    ((), True, 0, True),
    ((2,), True, 1, True),
    ((2, 5), True, 1, False),
    ((), False, 0, False),
], ids=["a page that leaves it alone", "taken once", "taken again after it was given back", "taken before the first look"])
def test_the_focus_lost_during_the_pause_is_given_back_once_and_the_pause_starts_again(monkeypatch, takes, first, given, has):
    after, back, has_at_key = _typed(monkeypatch, takes, first)
    assert (back, has_at_key) == (given, has)
    assert after >= PAUSE_S - 1e-6, "the first key went %.0f ms after the focus, and the pause is %.0f" % (after * 1000, PAUSE_S * 1000)
