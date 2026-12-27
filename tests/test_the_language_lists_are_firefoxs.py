"""The builds of Firefox and the lists the core answers for them are read from Firefox's own source, not copied by hand.

`scripts/gen_firefox_locales.py` writes `_firefox_locales.py` from the files of the Firefox source kept in `scripts/tables/sources/`;
this file compares the module with the script, the core with the files, and both with the tree of the engine the core ships.

Known-bad: the tables of the core copied by hand from Firefox 151, which nothing compared with any later Firefox.
"""
import importlib.util
from pathlib import Path

import pytest

from _engine_source import EngineSource
from invisible_core import _firefox_locales, _locale

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "scripts" / "tables" / "sources"

#: The engine the core ships, read at its commit (`tests/_engine_source.py`); the step of the job with that tree fails on a skip.
_SOURCE = EngineSource.pinned()
_NEEDS_ENGINE = pytest.mark.skipif(_SOURCE.unavailable() is not None, reason=_SOURCE.unavailable() or "")


def _script():
    spec = importlib.util.spec_from_file_location("_gen_firefox_locales", ROOT / "scripts" / "gen_firefox_locales.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def test_the_module_is_the_one_its_script_writes():
    """Known-bad: a row changed by hand in the generated module, or other source files than the pinned ones."""
    assert _script().render() == Path(_firefox_locales.__file__).read_text(encoding="utf-8")


def test_the_builds_are_every_line_of_shipped_locales_but_the_macos_one():
    shipped = (SOURCES / "shipped-locales").read_text(encoding="utf-8").split()
    assert "ja-JP-mac" in shipped
    assert _locale._FIREFOX_BUILDS == set(shipped) - {"ja-JP-mac"}


def test_a_tag_whose_country_does_not_choose_takes_the_build_most_users_run(monkeypatch):
    """Known-bad: a second table, written by hand, that said which build a language takes."""
    monkeypatch.setattr(_locale, "_COUNTRY_FIREFOX_BUILDS",
                        {"BR": (("pt-BR", 10.0),), "PT": (("pt-PT", 6.0),), "AO": (("pt-PT", 5.0),)})
    assert _locale._build_of("pt") == "pt-PT"


@_NEEDS_ENGINE
def test_the_engine_ships_these_builds():
    text = _SOURCE.show("browser/locales/shipped-locales")
    assert text is not None, f"browser/locales/shipped-locales is not in {_SOURCE.commit}"
    assert frozenset(_script().builds(text)) == _locale._FIREFOX_BUILDS
