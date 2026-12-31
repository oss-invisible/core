"""Every key down and every text of a command carries one `pauseAfterFocus`: how long this hand takes to reach the key.

A Tab past the last field of a page takes the focus of the window to its chrome, where no key of the client reaches the page. The engine
gives the focus back before the next key, and a person who comes back to a page types after a moment, not at once. Only the engine knows
whether it had to give the focus back, so the client sends the pause with every key down and text and the engine waits it only then. It is
one hesitation of the session's typing persona (`_behaviour.plan_hesitation`), one number per command, another for the next command; a key
up carries none, and without a persona nothing is sent. It moves no instant of the plan of `type` and `press`.

No browser starts here: the real `Keyboard`, the real plan, a clock that only moves when something sleeps or a reply is waited for, and an
engine that refuses what the protocol mirror does not declare.
"""
from __future__ import annotations

import pytest

from _stroke_fakes import Clock, Engine
from invisible_core.juggler import keyboard as kb
from invisible_core.juggler._behaviour import InputLatency, PageActs, TypingPersona, plan_hesitation, plan_typing

pytestmark = pytest.mark.unit

SEED = 2


def _board(monkeypatch, persona=True):
    clock = Clock()
    monkeypatch.setattr(kb, "time", clock)
    engine = Engine(clock)
    board = kb.Keyboard(engine, "s", TypingPersona.from_seed(SEED) if persona else None, acts=PageActs(0),
                        latency=InputLatency.from_seed(SEED) if persona else None)
    return board, engine


def _command(engine, run):
    """(type or "text", pauseAfterFocus or None) of what `run` sent."""
    before = len(engine.sent)
    run()
    return [(p.get("type", "text"), p.get("pauseAfterFocus")) for p in engine.params()[before:]]


def test_the_key_downs_and_texts_of_a_command_carry_one_pause_and_the_key_ups_none(monkeypatch):
    board, engine = _board(monkeypatch)
    # Capitals hold Shift down on its own; the ideogram is inserted as text.
    sent = _command(engine, lambda: board.type("Ab漢"))
    assert [kind for kind, _ in sent] == ["keydown", "keydown", "keyup", "keyup", "keydown", "keyup", "text"]
    carried = {pause for kind, pause in sent if kind != "keyup"}
    assert len(carried) == 1 and None not in carried
    assert [pause for kind, pause in sent if kind == "keyup"] == [None, None, None]


def test_the_pause_is_a_hesitation_of_the_hand_and_the_next_command_draws_another(monkeypatch):
    board, engine = _board(monkeypatch)
    persona, acts = TypingPersona.from_seed(SEED), PageActs(0)
    expected = [plan_hesitation(persona, "come-back", acts.next("come-back")) for _ in range(6)]
    assert len(set(expected)) == 6
    got = []
    for run in (lambda: board.press("Tab"), lambda: board.press("Shift+Tab"), lambda: board.down("Control"),
                lambda: board.down("a"), lambda: board.insert_text("x"), lambda: board.type("hi")):
        carried = {pause for kind, pause in _command(engine, run) if kind != "keyup"}
        assert len(carried) == 1
        got.append(carried.pop())
    assert got == expected


def test_the_shift_of_a_click_with_a_modifier_carries_the_pause(monkeypatch):
    board, engine = _board(monkeypatch)

    def click():
        with board.modifiers_held(["Shift"]):
            pass

    sent = _command(engine, click)
    assert [kind for kind, _ in sent] == ["keydown", "keyup"]
    assert sent[0][1] is not None and sent[1][1] is None


def test_a_session_with_no_persona_sends_no_pause(monkeypatch):
    board, engine = _board(monkeypatch, persona=False)

    def run():
        board.type("Ab漢")
        board.press("Tab")
        board.insert_text("x")

    assert {pause for _, pause in _command(engine, run)} == {None}


def test_the_instants_of_the_plan_stay_where_they_were(monkeypatch):
    board, engine = _board(monkeypatch)
    plan = plan_typing("hello", TypingPersona.from_seed(SEED), nonce=PageActs(0).next("typing"))
    board.type("hello")
    at, expected = 0.0, []
    for dwell, gap in plan:
        expected += [at, at + dwell]
        at += dwell + gap
    assert [p["at"] for p in engine.params()] == pytest.approx(expected)
