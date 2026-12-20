"""The juggler provenance contract exists twice. This is what compares them.

WHAT THE CONTRACT IS. Four file paths inside a built engine, two marker byte
strings that must appear in them, and the directory those paths live under.
Together they answer "is this a build of OUR patched Firefox, or a stock one?" -
the question that decides whether an engine is sealed, whether an archive may be
released, and whether a cached tree may be launched.

WHY IT EXISTS TWICE. The runtime copy is `invisible_core.seal`, in a published
package. The producer copy is `scripts/validate_release.py` in the SOURCE repo,
which cannot import the core: it runs inside a Firefox build checkout, before any
of this is installed, and making a release script depend on a package from the
index would invert the dependency that release is trying to produce.

So two copies is the right answer here, and the wrong part was that **nothing
compared them.** `18-gate-inventory.md` A1 recorded them as byte-identical,
compared by hand on 2026-07-25, "with nothing gating that" - and open item 4 said
the same. A hand comparison dated three days ago is a fact about that afternoon.

WHAT DRIFT WOULD COST. The publish side requires 4/4 marked entries and the
runtime tolerates 2/4, each reading its own tuple. A juggler restructure that
renames one of the four paths makes the producer refuse a good build, or - worse
in the other direction - lets the runtime accept a tree whose provenance was
never actually established, because two of the four paths it looks for no longer
exist and it only needs two.

The source repo is not always present, so this skips outside the workbench. The
producer copy is PARSED, never imported: that file lives in a Firefox checkout
with its own imports and running it here would prove nothing about it.
"""
from __future__ import annotations

import ast
import re

import pytest

from _engine_source import EngineSource
from invisible_core import seal
from invisible_core.juggler import _stroke

pytestmark = pytest.mark.unit

#: The producer that released the PINNED engine, read at the seal's commit and
#: not in whatever the source checkout holds now (`tests/_engine_source.py`).
_SOURCE = EngineSource.pinned()
_PRODUCER = "scripts/validate_release.py"

#: The names that must agree. `JUGGLER_MIN_MARKED` is deliberately NOT here: the
#: producer requires all four and the runtime two, which is the asymmetry the
#: test below pins on purpose rather than the drift it refuses.
_SHARED = ("JUGGLER_ENTRIES", "JUGGLER_DIR_REL", "JUGGLER_MARKERS")


def _module_constants(source: str, names) -> dict:
    """Read module-level assignments by parsing. No import, no execution."""
    tree = ast.parse(source)
    found: dict = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in names:
                try:
                    found[target.id] = ast.literal_eval(node.value)
                except ValueError:
                    pytest.fail(
                        f"{_PRODUCER}: {target.id} is not a literal any more, so "
                        f"this comparison cannot see it. If it became computed, "
                        f"compare the computed value instead of deleting this test")
    return found


@pytest.mark.skipif(_SOURCE.unavailable() is not None,
                    reason=_SOURCE.unavailable() or "")
def test_the_two_copies_of_the_juggler_contract_agree():
    ours = {name: getattr(seal, name) for name in _SHARED}
    text = _SOURCE.show(_PRODUCER)
    assert text is not None, f"{_PRODUCER} is not in {_SOURCE.commit}"
    theirs = _module_constants(text, set(_SHARED))

    absent = sorted(set(_SHARED) - set(theirs))
    assert not absent, (
        f"{_PRODUCER} no longer defines {absent}. Either it started importing "
        f"them from somewhere - in which case say so here and compare that - or "
        f"the producer has stopped checking juggler provenance at all")

    differing = {n: (ours[n], theirs[n]) for n in _SHARED if ours[n] != theirs[n]}
    assert not differing, (
        "the runtime and the producer disagree about what proves a build is "
        f"ours:\n  " +
        "\n  ".join(f"{n}: core={o!r} producer={t!r}" for n, (o, t) in differing.items()) +
        f"\n\nOne of them will refuse a good build or accept an unproven tree. "
        f"Both copies exist on purpose ({_PRODUCER} runs inside a Firefox "
        f"checkout and cannot import this package); keeping them equal is what "
        f"was missing.")


def test_the_two_thresholds_are_different_on_purpose_and_stay_where_they_are():
    """Not drift - a deliberate asymmetry, pinned so a change is a decision.

    The producer requires 4 of 4 marked entries, because it is looking at an
    archive it has just built and anything less is an eroding build. The runtime
    accepts 2 of 4, because it is looking at a user's extracted tree and a
    stricter rule there turns a cosmetic upstream change into a launch refusal on
    every machine.

    `make_seal.py` USED to be a third value, 0/4 - it refused only a completely
    unmarked build. Raised to the producer's bar on 2026-08-17, so there are two
    numbers now and not three, and the reason is not tidiness: at 1/4 it minted a
    seal for a build the runtime (2/4) refuses on every machine, and for the
    macOS legs no `validate_release.py` path runs at all, so nothing downstream
    would have caught it. It is still not asserted here - it lives in the source
    repo's own test, `scripts/test_make_seal.py`, which carries the 1/4 and 3/4
    refusals and the 4/4 that must NOT fire.
    """
    assert seal.JUGGLER_MIN_MARKED == 2, (
        f"the runtime now needs {seal.JUGGLER_MIN_MARKED} of "
        f"{len(seal.JUGGLER_ENTRIES)} marked entries. Raising it turns an "
        f"upstream rename into a launch refusal for every user; lowering it to 1 "
        f"means a single string decides provenance")
    assert len(seal.JUGGLER_ENTRIES) == 4, len(seal.JUGGLER_ENTRIES)
    assert seal.JUGGLER_MIN_MARKED < len(seal.JUGGLER_ENTRIES), (
        "the runtime threshold reached the producer's, so the asymmetry this "
        "test describes is gone. If that was deliberate, rewrite this test - the "
        "reason it existed is in its docstring")


@pytest.mark.skipif(_SOURCE.unavailable() is not None,
                    reason=_SOURCE.unavailable() or "")
def test_the_comparison_would_notice_a_changed_path():
    """Its known-bad input: the check must fail on a difference it is handed.

    Without this, a `_module_constants` that quietly returned `{}` for everything
    would make the comparison above pass on any two files - the empty-set shape
    that has been the recurring defect in this codebase's gates.
    """
    theirs = _module_constants(_SOURCE.show(_PRODUCER) or "", set(_SHARED))
    assert theirs, "parsed nothing out of the producer; every comparison is vacuous"
    tampered = dict(theirs)
    tampered["JUGGLER_DIR_REL"] = "chrome/juggler-renamed"
    differing = {n for n in _SHARED if getattr(seal, n) != tampered[n]}
    assert differing == {"JUGGLER_DIR_REL"}, differing


#: The engine's cap on an early wait: a command that would wait longer goes out at that deadline (`due()` of StrokeBirth).
_STROKE_BIRTH = "juggler/StrokeBirth.js"
_MAX_EARLY_WAIT = re.compile(r"^const MAX_EARLY_WAIT_MS = (\d+);", re.MULTILINE)


def _engine_max_early_wait_ms(text: str):
    found = _MAX_EARLY_WAIT.findall(text or "")
    return int(found[0]) if len(found) == 1 else None


def test_the_reader_of_the_engines_cap_finds_it_and_refuses_what_is_not_it():
    """Its known-bad input: a reader that returned None for everything would make the comparison below vacuous."""
    assert _engine_max_early_wait_ms("// c\nconst MAX_EARLY_WAIT_MS = 10000;\n") == 10000
    assert _engine_max_early_wait_ms("const OTHER = 10000;") is None
    assert _engine_max_early_wait_ms("const MAX_EARLY_WAIT_MS = 1;\nconst MAX_EARLY_WAIT_MS = 2;") is None


@pytest.mark.skipif(_SOURCE.unavailable() is not None,
                    reason=_SOURCE.unavailable() or "")
def test_the_early_write_of_a_command_is_below_the_engines_cap_on_an_early_wait():
    """`Stroke.send` writes a tagged command up to EARLY_MS before its instant and the engine holds it until then, but never for more
    than its MAX_EARLY_WAIT_MS: a command that would wait longer goes out at that deadline, so a release planned 15 s after its press
    would reach the page at 10 s. The core mirrors the engine's number (`_stroke.ENGINE_MAX_EARLY_WAIT_MS`) and the two change together:
    this reads the engine's source at the commit the seal pins."""
    text = _SOURCE.show(_STROKE_BIRTH)
    assert text is not None, f"{_STROKE_BIRTH} is not in {_SOURCE.commit}"
    engine = _engine_max_early_wait_ms(text)
    assert engine is not None, (f"{_STROKE_BIRTH} no longer defines MAX_EARLY_WAIT_MS as one `const MAX_EARLY_WAIT_MS = <number>;` line, "
                                f"so this comparison cannot see it: compare the new form instead of deleting this test")
    assert _stroke.ENGINE_MAX_EARLY_WAIT_MS == engine, (
        f"the engine's cap on an early wait is {engine} ms and the core's mirror says {_stroke.ENGINE_MAX_EARLY_WAIT_MS}: "
        f"change `_stroke.ENGINE_MAX_EARLY_WAIT_MS` and decide `_stroke.EARLY_MS` again, in the same change")
    assert _stroke.EARLY_MS < engine, (
        f"EARLY_MS ({_stroke.EARLY_MS}) is not below the engine's cap ({engine}): a command written that early would go out at the "
        f"engine's deadline, before its instant")
