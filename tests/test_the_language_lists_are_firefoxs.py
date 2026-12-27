"""The builds of Firefox and the lists the core answers for them are read from Firefox's own source, not copied by hand.

`scripts/gen_firefox_locales.py` writes `_firefox_locales.py` from the files of the Firefox source kept in `scripts/tables/sources/`;
this file compares the module with the script, the core with the files, and both with the tree of the engine the core ships.

Known-bad: the tables of the core copied by hand from Firefox 151, which nothing compared with any later Firefox:
Lithuanian went on answering a list Firefox no longer answers.
"""
import importlib.util
import json
import re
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


def _function() -> str:
    """The function in the pinned file, without its comments: for a reading that is not the script's."""
    text = (SOURCES / "locale_service_glue.rs").read_text(encoding="utf-8")
    start = text.index("fn locale_service_default_accept_languages(")
    return re.sub(r"//[^\n]*", "", text[start:text.index("\n}\n", start)])


def test_every_arm_of_the_function_is_the_list_the_core_answers():
    """The arms of `match lang.as_str()` are found by their indentation, not by the script's forms."""
    body = _function()
    names = re.findall(r'^ {16}"([a-z]+)"', body, re.M)
    rows = re.findall(r'^ {16}"([a-z]+)"( if [^\n]+?)? => (\{\s+add_en_us = false;\s+)?"([^"\n]*)"', body, re.M)
    assert sorted([key for key, _, _, _ in rows] + ["en"]) == sorted(names)
    for key, guard, alone, answer in rows:
        tag = {"ca": "ca-ES-valencia", "zh": "zh-CN"}[key] if guard else key
        assert _locale._language_list(tag) == (answer if alone else f"{answer}, en-US, en"), tag
    assert {key for key, guard, _, _ in rows if not guard} == (
        set(_locale._ACCEPT_LANG_TABLE) | set(_locale._ACCEPT_LANG_NO_EN))


def test_english_answers_by_region_and_without_the_tail():
    body = _function()
    regions = re.findall(r'^ {28}"([A-Z]{2})" => "([^"]*)",', body, re.M)
    others = set(re.findall(r'_ => "([^"]*)",', body))
    assert regions and len(others) == 1
    for region, answer in regions:
        assert _locale._language_list(f"en-{region}") == answer
    for tag in ("en", "en-US", "en-AU"):
        assert _locale._language_list(tag) in others


@pytest.mark.parametrize("old,new", [
    ('"ja" => "ja", // Also catches ja-JP-mac', '"ja" if langid.script.is_some() => "ja",'),
    ('"my" => {', '"my" => { add_en_us = true;'),
    ('"ro" => {', '"sl" => {'),
    ('format!("{langs}, en-US, en")', 'format!("{langs}, en-US")'),
])
def test_the_script_refuses_a_function_it_does_not_read_whole(old, new):
    """Known-bad: an arm of a new form, a second arm of a language or another tail, skipped or read as the old one."""
    text = (SOURCES / "locale_service_glue.rs").read_text(encoding="utf-8")
    assert text.count(old) == 1
    with pytest.raises(SystemExit):
        _script().accept_languages(text.replace(old, new))


@_NEEDS_ENGINE
def test_the_engine_answers_these_lists():
    path = "intl/locale/rust/locale_service_glue/src/lib.rs"
    text = _SOURCE.show(path)
    assert text is not None, f"{path} is not in {_SOURCE.commit}"
    lists = _script().accept_languages(text)
    assert lists == {name: getattr(_firefox_locales, name) for name in lists}


@_NEEDS_ENGINE
def test_the_engine_ships_these_builds():
    text = _SOURCE.show("browser/locales/shipped-locales")
    assert text is not None, f"browser/locales/shipped-locales is not in {_SOURCE.commit}"
    assert frozenset(_script().builds(text)) == _locale._FIREFOX_BUILDS


@_NEEDS_ENGINE
def test_the_package_of_the_engine_holds_the_language_of_every_build():
    """Known-bad: an engine packaged with English only, and a core that declares the other builds.

    The series mounts on the package the official language packs listed in `scripts/ci/language_packs.json`, each pinned by
    its SHA-256; a build the core declares and that list lacks would show a page the browser's texts in English."""
    for script in ("scripts/ci/package_win.sh", "scripts/ci/package_linux.sh"):
        text = _SOURCE.show(script)
        assert text is not None and "language_packs.py mount" in text, f"{script} of {_SOURCE.commit} mounts no language"
    packs = _SOURCE.show("scripts/ci/language_packs.json")
    assert packs is not None, f"scripts/ci/language_packs.json is not in {_SOURCE.commit}"
    missing = _locale._FIREFOX_BUILDS - {"en-US"} - set(json.loads(packs)["sha256"])
    assert not missing, f"builds the core declares and the engine's package lacks: {sorted(missing)}"
