"""The closed list of prefs a change of the persona file may send (`LIVE_PREFS` of the core) is the closed list of the engine (`LIVE_PREFS` of `juggler/PersonaLive.js`).

`Browser.applyPersonaLive` carries the prefs of a change. The engine takes only the names of its own table and REFUSES any other, with nothing
written, so a name the core sends and the engine does not know is a change that is lost, and a name the engine accepts and the core never sends is
a value a person can change in the file and a session never sees. The two lists exist twice (the core cannot import the engine), and each is read by
a test that knows only its own side: `test_persona_file.py` writes the thirteen names once more, as the core's copy of what the engine says. This is
the one that reads the engine.

The engine is read the way the other tests that compare the core with it read it (`tests/_engine_source.py`): the Firefox tree the seal pins, at its
commit, with `STEALTH_FIREFOX_SRC` (and `STEALTH_FIREFOX_COMMIT=HEAD` for the engine's own tree). Where there is no tree, or the engine of the seal
predates the persona file (it has no `juggler/PersonaLive.js`), the comparison with the real file SKIPS and says why: a skip is not a pass. The
comparison itself, and the proof that it sees a name in one list and not in the other, run everywhere on a copy of the engine's file in memory.
"""
from __future__ import annotations

import re
from typing import List, Tuple

import pytest

from invisible_core.persona_file import LIVE_PREFS

from _engine_source import EngineSource

pytestmark = pytest.mark.unit

ENGINE_FILE = "juggler/PersonaLive.js"

#: The table as the engine's file writes it: one `[name, { rule }]` pair per line, inside `export const LIVE_PREFS = [ ... ];`. A copy of the
#: shape (not of the values) so the reader below is proved without the engine's tree.
ENGINE_TEXT = """\
// THE CLOSED TABLE. Name -> type and domain, in LIVE_PREFS. Any other name is refused, with nothing written.
//  - ui.notInTheTable  a name that appears in a comment and is not a row
export const LIVE_PREFS = [
%s];

const NAME = 'Browser.applyPersonaLive';
"""


def engine_text(names) -> str:
    rows = "".join("  ['%s', { type: 'int', min: 0, max: 1 }],\n" % name for name in names)
    return ENGINE_TEXT % rows


def engine_live_prefs(text: str) -> List[str]:
    """The names of the table `LIVE_PREFS` of the engine's `PersonaLive.js`, in the order it writes them. An empty table, or none, is an error:
    a reader that finds nothing must not agree with a list that is empty too."""
    start = re.search(r"^export const LIVE_PREFS = \[\s*$", text, re.M)
    assert start, "no `export const LIVE_PREFS = [` in %s: the reader of this test does not know the file any more" % ENGINE_FILE
    end = text.find("\n];", start.end())
    assert end >= 0, "the table LIVE_PREFS of %s does not end in `];`" % ENGINE_FILE
    names = re.findall(r"^\s*\[\s*'([^']+)'\s*,", text[start.end():end], re.M)
    assert names, "the table LIVE_PREFS of %s holds no row" % ENGINE_FILE
    return names


def drift(core_names, engine_names) -> Tuple[List[str], List[str], List[str]]:
    """(names only the core sends, names only the engine accepts, names a list repeats)."""
    core, engine = list(core_names), list(engine_names)
    repeated = sorted({n for n in core if core.count(n) > 1} | {n for n in engine if engine.count(n) > 1})
    return sorted(set(core) - set(engine)), sorted(set(engine) - set(core)), repeated


def test_the_core_list_and_the_list_of_the_engine_of_the_seal_are_the_same_names():
    source = EngineSource.pinned()
    if source.unavailable() is not None:
        pytest.skip(source.unavailable())
    text = source.show(ENGINE_FILE)
    if text is None:
        pytest.skip("the engine at %s has no %s: it predates the persona file, so there is no list of the engine to compare with" %
                    (source.commit, ENGINE_FILE))
    only_core, only_engine, repeated = drift(LIVE_PREFS, engine_live_prefs(text))
    assert not only_core, "the core sends %r and the engine refuses them (LIVE_PREFS of %s): the change is lost" % (only_core, ENGINE_FILE)
    assert not only_engine, "the engine accepts %r and the core never sends them (`persona_file.FIELDS`): a person changes the file and nothing moves" % only_engine
    assert not repeated, "a name is in a list twice: %r" % repeated


def test_the_reader_of_the_engine_file_reads_the_table_and_not_its_comments():
    assert engine_live_prefs(engine_text(["a.one", "b.two"])) == ["a.one", "b.two"]
    with pytest.raises(AssertionError, match="holds no row"):
        engine_live_prefs(engine_text([]))
    with pytest.raises(AssertionError, match="no `export const LIVE_PREFS"):
        engine_live_prefs("const LIVE_PREFS_OTHER = [];\n")


def test_the_lists_that_are_the_same_names_are_not_a_drift():
    assert drift(LIVE_PREFS, engine_live_prefs(engine_text(reversed(LIVE_PREFS)))) == ([], [], []), "the order is not part of the list"


def test_a_pref_added_to_one_list_and_not_to_the_other_is_seen():
    """The proof that the comparison is red: a copy of the engine's file in memory with one name more, then the core's list with one name more
    (the files are not touched)."""
    extra = "zoom.stealth.invented.pref"
    only_core, only_engine, _ = drift(LIVE_PREFS, engine_live_prefs(engine_text(list(LIVE_PREFS) + [extra])))
    assert (only_core, only_engine) == ([], [extra]), "the engine accepts a name the core never sends and the comparison did not see it"
    only_core, only_engine, _ = drift(list(LIVE_PREFS) + [extra], engine_live_prefs(engine_text(LIVE_PREFS)))
    assert (only_core, only_engine) == ([extra], []), "the core sends a name the engine refuses and the comparison did not see it"
    # a name that one list changed: it is two drifts, one on each side
    renamed = [extra if n == LIVE_PREFS[0] else n for n in LIVE_PREFS]
    assert drift(renamed, engine_live_prefs(engine_text(LIVE_PREFS))) == ([extra], [LIVE_PREFS[0]], [])
    assert drift(LIVE_PREFS, engine_live_prefs(engine_text(list(LIVE_PREFS) + [LIVE_PREFS[0]])))[2] == [LIVE_PREFS[0]]
