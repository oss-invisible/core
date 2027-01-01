"""Within one keyboard command two events never have the same instant, and the instants that had no tie are where the hand planned them (F607).

THE KNOWN-BAD, measured on GitHub runners with the hand on: `press("Control+A")` reached the page with its four events 0-3 ms apart, a
click with two modifiers 0-6 ms, `down("@")` 0-3 ms. Every event took its instant in `Keyboard._emit` as "not before the event sent
last", so wherever nobody had set a time, or the planned one had passed (the letters around a Shift or an AltGr, the first letter after a
keyboard switch), two events fell on one instant. No hand puts a key down and up in the same millisecond.

The rule, now in `_emit`: an event nobody gave a time takes the hand's (the release of the key that has just gone down, its dwell; a key
that goes down, or a text put in, the lead; another key coming up, the lag), from a stream of its own, `typing-chord`. A time that was set
counts, zero included. A text keeps its plan: Shift takes its lead and lag inside the gap between the two letters, sharing the gap when it
is too short, and every letter is counted from the release of the one before.

No browser starts here: the real `Keyboard`, the real plan, and the connection of `_stroke_fakes`. The instants compared are the `at`
each command carries, from the start of its stroke, which the engine holds it for.
"""
from __future__ import annotations

import contextlib
import functools
import random

import pytest

from _stroke_fakes import Clock, Engine
from invisible_core.juggler import keyboard as kb
from invisible_core.juggler._behaviour import InputLatency, PageActs, TypingPersona, plan_shift, plan_typing
from invisible_core.juggler.connection import ProtocolError

pytestmark = pytest.mark.unit

SEEDS = range(1, 201)
KEYBOARDS = ("en-US", "it-IT", "fr-FR", "ru-RU", "ba-RU", "hy-AM")
#: Two events of one command are more than this apart, in ms.
APART_MS = 0.001


@pytest.fixture(autouse=True)
def _closures_built_once(monkeypatch):
    """A keyboard builds the table of its layout at every use; thousands of keyboards are built here."""
    monkeypatch.setattr(kb, "closure_for", functools.lru_cache(maxsize=None)(kb.closure_for))


def _board(monkeypatch, seed, keyboard="en-US", *, persona=True, fail=None):
    """(engine, keyboard of a session with `seed` on the Windows of `keyboard`, the hand on unless `persona` is False)."""
    clock = Clock()
    monkeypatch.setattr(kb, "time", clock)
    engine = Engine(clock, 2.0, fail=fail)
    layout = "us" if keyboard == "en-US" else kb.profiles_for([keyboard], keyboard.split("-")[1])
    board = kb.Keyboard(engine, "s", TypingPersona.from_seed(seed) if persona else None, acts=PageActs(0),
                        latency=InputLatency.from_seed(seed) if persona else None, layout=layout)
    return engine, board


@contextlib.contextmanager
def _one_command(board):
    """The keys of one command. Before `one_command` existed only the keyboard itself could make several calls one stroke (`_stroking`),
    so the old code is asked that way and fails on the instants, not on the name."""
    open_command = getattr(board, "one_command", None)
    if open_command is None:
        with board._stroking():
            yield
    else:
        with open_command():
            yield


def _events(engine):
    """[(stroke, type, key, at ms)] of every command sent."""
    return [(p["stroke"], p.get("type", "insert"), p.get("key", p.get("text")), p["at"]) for p in engine.params()]


def _one_key(a, b):
    """The Control that Windows makes of AltGr, and the AltGr: one key of the hand, and retail gives the page both with one time stamp,
    down and up, 20 of 20, where two keys 40 ms apart read 31-47 ms (GitHub run 53073882039, probe/n12-accent, Firefox 162.0.2)."""
    return a[1] == b[1] and (a[2], b[2]) == ("Control", "AltGraph") and a[3] == b[3]


def _ties(engine):
    """The pairs of consecutive events of one stroke that are not `APART_MS` apart, a pair out of order among them."""
    events = _events(engine)
    return [(a, b) for a, b in zip(events, events[1:]) if a[0] == b[0] and not b[3] - a[3] > APART_MS and not _one_key(a, b)]


# ── the cases of the table ───────────────────────────────────────────────────
def _press(*keys):
    def run(board):
        for key in keys:
            board.press(key)
    return run


def _type(*texts):
    def run(board):
        for text in texts:
            board.type(text)
    return run


def _down_and_up(key):
    def run(board):
        board.down(key)
        board.up(key)
    return run


def _held_for_an_action(board):
    with board.modifiers_held(["Control", "Shift"]):
        pass


def _a_modifier_alone(board):
    with _one_command(board):
        _down_and_up("Control")(board)


def _a_modifier_alone_then_a_key(board):
    with _one_command(board):
        _down_and_up("Control")(board)
        board.press("x")


def _shift_alone_then_a_key(board):
    with _one_command(board):
        _down_and_up("Shift")(board)
        board.press("x")


def _a_text_then_shift_alone(board):
    with _one_command(board):
        board.type("abc")
        _down_and_up("Shift")(board)


def _a_text_enter_and_a_capital(board):
    with _one_command(board):
        board.type("abc")
        board.press("Enter")
        board.type("Xyz")


#: The six places two events fell on one instant, by the point of the sheet each one is.
CASES = {
    "1 press Control+A": _press("Control+A"),
    "1 press Control+Shift+K": _press("Control+Shift+K"),
    "1 press Control+@": _press("Control+@"),
    "1 the modifiers of an action": _held_for_an_action,
    "1 down and up of @": _down_and_up("@"),
    "1 down and up of {": _down_and_up("{"),
    "2 press x": _press("x"),
    "2 press Control+a": _press("Control+a"),
    "3 a password": _type("aB3$xY9!kLmQ"),
    "3 an address": _type("anna@example.com"),
    "4 a modifier alone": _a_modifier_alone,
    "4 a modifier alone then a key": _a_modifier_alone_then_a_key,
    "4 Shift alone then a key": _shift_alone_then_a_key,
    "4 a text then Shift alone": _a_text_then_shift_alone,
    "4 a text, Enter and a capital": _a_text_enter_and_a_capital,
}

#: The cases a keyboard has no key for, so the call raises: neither Armenian keyboard nor the Russian one beside them types a Latin
#: letter (a text of them is inserted instead; `press` of one is `UnknownKey`, a shortcut included, F627).
NO_KEY = {("hy-AM", case) for case in ("1 press Control+A", "1 press Control+Shift+K", "2 press x", "2 press Control+a",
                                       "4 a modifier alone then a key", "4 Shift alone then a key")}


@pytest.mark.parametrize("keyboard", KEYBOARDS)
@pytest.mark.parametrize("case", list(CASES))
def test_no_two_events_of_a_command_share_an_instant(monkeypatch, case, keyboard):
    tied = {}
    for seed in SEEDS:
        engine, board = _board(monkeypatch, seed, keyboard)
        if (keyboard, case) in NO_KEY:
            with pytest.raises(kb.UnknownKey):
                CASES[case](board)
            continue
        CASES[case](board)
        assert engine.sent, "nothing was sent: the case is not testing"
        if _ties(engine):
            tied[seed] = _ties(engine)[0]
    assert not tied, "%d of %d seeds, the first %s" % (len(tied), len(SEEDS), next(iter(tied.items())))


_KEYS = ("Control", "Shift", "Alt", "a", "B", "@", "{", "Enter", "KeyA", "д")
_TEXTS = ("ab", "Ab@", "д x", "é€", "{[A", "Ω")
_CHORDS = ("Control+", "Shift+", "Control+Shift+", "Alt+")
_VERBS = ("down", "up", "press", "chord", "type", "delayed", "insert", "modifiers")


def _a_step(rnd, board, log, depth=0):
    verb, key = rnd.choice(_VERBS), rnd.choice(_KEYS)
    log.append((verb, key))
    with contextlib.suppress(kb.UnknownKey):       # a keyboard without the key: what was sent before it is judged all the same
        if verb == "down":
            board.down(key)
        elif verb == "up":
            board.up(key)
        elif verb == "press":
            board.press(key)
        elif verb == "chord":
            board.press(rnd.choice(_CHORDS) + key)
        elif verb == "type":
            board.type(rnd.choice(_TEXTS))
        elif verb == "delayed":
            board.type(rnd.choice(_TEXTS), delay_ms=1.0)
        elif verb == "insert":
            board.insert_text("é")
        elif not depth:
            with board.modifiers_held(rnd.sample(["Control", "Shift", "Alt", "Meta"], rnd.randint(0, 3))):
                if rnd.random() < 0.5:
                    _a_step(rnd, board, log, depth + 1)


def test_no_sequence_of_the_verbs_puts_two_events_on_one_instant(monkeypatch):
    """500 sequences from one fixed seed, of every verb, alone and inside one command: the form nobody thought of."""
    rnd = random.Random(607)
    pairs, tied = 0, []
    for _ in range(500):
        keyboard, seed = rnd.choice(KEYBOARDS), rnd.randrange(1, 5000)
        engine, board = _board(monkeypatch, seed, keyboard)
        log: list = []
        if rnd.random() < 0.5:
            with _one_command(board):
                for _step in range(rnd.randint(1, 5)):
                    _a_step(rnd, board, log)
        else:
            for _step in range(rnd.randint(1, 4)):
                _a_step(rnd, board, log)
        events = _events(engine)
        pairs += sum(a[0] == b[0] for a, b in zip(events, events[1:]))
        if _ties(engine):
            tied.append((keyboard, seed, log, _ties(engine)[0]))
    assert pairs > 2000, "only %d pairs: the sequences are not testing" % pairs
    assert not tied, "%d of 500 sequences, the first %s" % (len(tied), tied[0])


# ── the instants that did not tie are where they were ────────────────────────
def _expected_text(text, seed):
    """[(type, key, at ms)] of `text` on the US keyboard, from the plan alone: every letter where `plan_typing` puts it; a Shift run's
    Shift goes down `lead` before its first letter and up `lag` after its last, and where the gap on that side is shorter the gap is
    shared between that Shift's lead and lag, in their proportion."""
    persona = TypingPersona.from_seed(seed)
    plan = plan_typing(text, persona, nonce=PageActs(0).next("typing"))
    closure = kb.closure_for("us")
    shifted = [bool(closure[ch].get("needs_shift")) for ch in text]
    starts = [s and (i == 0 or not shifted[i - 1]) for i, s in enumerate(shifted)]
    ends = [s and (i == len(text) - 1 or not shifted[i + 1]) for i, s in enumerate(shifted)]
    timing = iter(plan_shift(persona, sum(starts), nonce=PageActs(0).next("typing-shift")))

    def within(room, ms, other):
        return ms if ms <= room else room * ms / (ms + other)

    out, start, lead, lag = [], 0.0, 0.0, 0.0
    for i, ch in enumerate(text):
        dwell, gap = plan[i]
        if starts[i]:
            lead, lag = next(timing)          # the run's own two times, of which each side may take only a share
            if i:
                before = within(plan[i - 1][1], lead, lag)
            else:
                before = start = lead
            out.append(("keydown", "Shift", start - before))
        out.append(("keydown", closure[ch]["key"], start))
        out.append(("keyup", closure[ch]["key"], start + dwell))
        if ends[i]:
            out.append(("keyup", "Shift", start + dwell + (lag if i == len(text) - 1 else within(gap, lag, lead))))
        start += dwell + gap
    return out


def test_a_text_on_the_us_keyboard_keeps_the_plan_of_every_letter(monkeypatch):
    text = "Ab The quick Brown FOX jumps! OK"
    for seed in SEEDS:
        engine, board = _board(monkeypatch, seed)
        board.type(text)
        got = [(t, k, at) for _s, t, k, at in _events(engine)]
        expected = _expected_text(text, seed)
        assert [(t, k) for t, k, _ in got] == [(t, k) for t, k, _ in expected], seed
        assert [at for _, _, at in got] == pytest.approx([at for _, _, at in expected], abs=1e-6), seed


@pytest.mark.parametrize("keyboard", ["it-IT", "ru-RU"])
def test_every_letter_of_a_text_is_counted_from_the_release_of_the_one_before(monkeypatch, keyboard):
    """Behind an AltGr or a keyboard switch the text starts later, and its letters keep the planned gaps from there."""
    text = "anna@example.com"
    for seed in SEEDS:
        engine, board = _board(monkeypatch, seed, keyboard)
        layout = board.layout             # the plan is drawn on the keyboard the text starts on, before any switch
        board.type(text)
        events = [(t, k, at) for _s, t, k, at in _events(engine)]
        plan = plan_typing(text, TypingPersona.from_seed(seed), layout=layout, nonce=PageActs(0).next("typing"))
        letter, checked = 0, 0
        for (kind, key, at), (kind_after, key_after, at_after) in zip(events, events[1:]):
            if kind == "keyup" and len(key) == 1:
                if kind_after == "keydown" and len(key_after) == 1:
                    assert at_after - at == pytest.approx(plan[letter][1], abs=1e-6), (seed, keyboard, key, key_after)
                    checked += 1
                letter += 1
        assert checked >= 5, (seed, checked)


def test_a_key_under_shift_and_the_keys_of_a_switch_are_where_the_hand_planned_them(monkeypatch):
    for seed in SEEDS:
        persona = TypingPersona.from_seed(seed)
        lead, lag = plan_shift(persona, 1, nonce=PageActs(0).next("typing-shift"))[0]
        dwell = plan_typing("x", persona, nonce=PageActs(0).next("typing"))[0][0]
        engine, board = _board(monkeypatch, seed)
        board.press("@")
        assert [(t, k) for _s, t, k, _at in _events(engine)] == [("keydown", "Shift"), ("keydown", "@"), ("keyup", "@"), ("keyup", "Shift")]
        assert [at for *_, at in _events(engine)] == pytest.approx([0.0, lead, lead + dwell, lead + dwell + lag]), seed

        engine, board = _board(monkeypatch, seed, "ru-RU")
        board.press("x")
        second = PageActs(0)
        second.next("typing")
        dwell = plan_typing("x", persona, nonce=second.next("typing"))[0][0]      # the switch draws its dwell after the key's own
        switch = _events(engine)[:4]
        assert [(t, k) for _s, t, k, _at in switch] == [("keydown", "Alt"), ("keydown", "Shift"), ("keyup", "Shift"), ("keyup", "Alt")]
        assert [at for *_, at in switch] == pytest.approx([0.0, lead, lead + dwell, lead + dwell + lag]), seed


@pytest.mark.parametrize("keyboard", KEYBOARDS)
def test_without_a_hand_every_event_is_at_the_start(monkeypatch, keyboard):
    for case, run in CASES.items():
        if (keyboard, case) in NO_KEY:
            continue
        engine, board = _board(monkeypatch, 1, keyboard, persona=False)
        run(board)
        assert {at for *_, at in _events(engine)} == {0.0}, case


@pytest.mark.parametrize("dwell_ms", [0.0, 300.0])
def test_the_dwell_the_caller_asks_for_is_the_dwell_of_the_key(monkeypatch, dwell_ms):
    """0 included: a time somebody set counts, and every other event is still apart."""
    for seed in SEEDS:
        engine, board = _board(monkeypatch, seed)
        board.press("Control+A", dwell_ms=dwell_ms)
        events = _events(engine)
        down, up = events[1], events[2]
        assert (down[1], down[2], up[1], up[2]) == ("keydown", "a", "keyup", "a")
        assert up[3] - down[3] == pytest.approx(dwell_ms), seed
        assert [pair for pair in _ties(engine) if pair != (down, up)] == [], seed


def test_a_modifier_alone_does_not_move_the_numbers_of_the_next_text(monkeypatch):
    """The times of a modifier alone come from their own stream: the text after it is planned as the first text of the page."""
    for seed in SEEDS:
        engine, board = _board(monkeypatch, seed)
        with _one_command(board):
            _down_and_up("Control")(board)
            board.type("abcd")
        letters = [at for _s, _t, k, at in _events(engine) if k != "Control"]
        plan = plan_typing("abcd", TypingPersona.from_seed(seed), nonce=PageActs(0).next("typing"))
        planned, start = [], 0.0
        for dwell, gap in plan:
            planned += [start, start + dwell]
            start += dwell + gap
        assert [at - letters[0] for at in letters] == pytest.approx(planned, abs=1e-6), seed


# ── one command ──────────────────────────────────────────────────────────────
def test_one_command_is_one_stroke_whose_replies_are_read_after_each_piece(monkeypatch):
    engine, board = _board(monkeypatch, 2)
    assert hasattr(board, "one_command"), "the keyboard cannot make the pieces of one command one stroke"
    with board.one_command() as answered:
        board.press("a")
        answered()
        board.press("Enter")
        answered()
    assert [k for k, _t in engine.log] == ["send", "send", "wait", "wait", "send", "send", "wait", "wait"]
    assert len({stroke for stroke, *_ in _events(engine)}) == 1
    assert not _ties(engine), _ties(engine)


def test_a_piece_whose_reply_fails_stops_the_command_there(monkeypatch):
    engine, board = _board(monkeypatch, 2, fail={1: ProtocolError("gone")})
    assert hasattr(board, "one_command"), "the keyboard cannot make the pieces of one command one stroke"
    with pytest.raises(ProtocolError, match="gone"):
        with board.one_command() as answered:
            board.press("a")
            answered()
            board.press("Enter")
    assert len(engine.sent) == 2
    board.press("b")
    assert engine.params()[-1]["stroke"] != engine.params()[0]["stroke"], "the failed command's stroke was left open"
