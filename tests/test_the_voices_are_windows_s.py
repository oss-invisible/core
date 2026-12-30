"""The voices a session declares (``zoom.stealth.voices.list``) are those of a Windows of its language: an image installed in
that language, or one of those with the voices Microsoft ships for a language that has no image, in the order SAPI enumerates
them (per category, OneCore then SAPI, the order of the token names, the default voice swapped with the first).

Known-bad: every language but Italian declared the five American voices, so a ``de-DE`` page read ``getVoices()`` with no
German voice in it, which no German Windows gives (F557).

The voices are read from Windows (`scripts/tables/sources/windows-voices.json`, `scripts/gen_windows_voices.py`). The six
languages of ``MEASURED`` are what retail Firefox 162 lists on a Windows Server 2025 and a Windows 11 arm64 runner with that
language's voices added (workflow run 52783847760): the two machines list the same.
"""
import dataclasses
import importlib.util
import json
from pathlib import Path

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.profile import VOICES, voices_for
from invisible_core._locale import SessionLocale, decide_session_locale
from invisible_core.persona_file import parse_persona, persona_path, values_from_declaration, write_persona
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "scripts" / "tables" / "sources" / "windows-voices.json"
PREF = "zoom.stealth.voices.list"

_US = "Microsoft Zira Desktop - English (United States)|en-US"
MEASURED = {
    "ar-SA": ["Microsoft Naayf - Arabic (Saudi)|ar-SA", "Microsoft Hoda - Arabic (Egypt)|ar-EG", _US],
    "de-DE": ["Microsoft Hedda - German (Germany)|de-DE", "Microsoft Katja - German (Germany)|de-DE",
              "Microsoft Stefan - German (Germany)|de-DE", "Microsoft Hedda Desktop - German|de-DE", _US],
    "it-IT": ["Microsoft Cosimo - Italian (Italy)|it-IT", "Microsoft Elsa - Italian (Italy)|it-IT",
              "Microsoft Elsa Desktop - Italian (Italy)|it-IT", _US],
    "ja-JP": ["Microsoft Ayumi - Japanese (Japan)|ja-JP", "Microsoft Haruka - Japanese (Japan)|ja-JP",
              "Microsoft Ichiro - Japanese (Japan)|ja-JP", "Microsoft Sayaka - Japanese (Japan)|ja-JP",
              "Microsoft Haruka Desktop - Japanese|ja-JP", _US],
    "zh-CN": ["Microsoft Huihui - Chinese (Simplified, PRC)|zh-CN", "Microsoft Kangkang - Chinese (Simplified, PRC)|zh-CN",
              "Microsoft Yaoyao - Chinese (Simplified, PRC)|zh-CN", "Microsoft Huihui Desktop - Chinese (Simplified)|zh-CN", _US],
    "zh-TW": ["Microsoft Hanhan - Chinese (Traditional, Taiwan)|zh-TW",
              "Microsoft Tracy - Chinese (Traditional, Hong Kong S.A.R.)|zh-HK",
              "Microsoft Danny - Chinese (Traditional, Hong Kong S.A.R.)|zh-HK",
              "Microsoft Yating - Chinese (Traditional, Taiwan)|zh-TW", "Microsoft Zhiwei - Chinese (Traditional, Taiwan)|zh-TW",
              "Microsoft Hanhan Desktop - Chinese (Taiwan)|zh-TW",
              "Microsoft Tracy Desktop - Chinese(Traditional, HongKong SAR)|zh-HK", _US],
}


def _source():
    return json.loads(SOURCE.read_text(encoding="utf-8"))


def _records(value):
    from invisible_core._fpforge.profile import voice_records

    return voice_records(value)


def _names(voices):
    return [r.split("|")[0].split(" - ")[0].replace("Microsoft ", "") for r in _records(voices)]


def _rows():
    from invisible_core._windows_voices import ROWS

    return ROWS


@pytest.mark.parametrize("tag", MEASURED)
def test_a_language_declares_what_firefox_lists_on_its_windows(tag):
    assert voices_for(tag) == ",".join(voice + "|0|1" for voice in MEASURED[tag])


def test_the_module_is_the_one_its_script_writes():
    """Known-bad: a row changed by hand in the generated module, or another source file than the pinned one."""
    from invisible_core import _windows_voices

    spec = importlib.util.spec_from_file_location("_gen_windows_voices", ROOT / "scripts" / "gen_windows_voices.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.render() == Path(_windows_voices.__file__).read_text(encoding="utf-8")


def test_every_language_windows_is_installed_in_declares_the_voices_of_its_image():
    """The 38 images: the same voices as the tokens of the image, no more and no less."""
    source = _source()
    assert len(source["images"]) == 38
    for tag, image in source["images"].items():
        tokens = ["%s|%s|0|1" % (name, source["tags"]["%x" % int(lcid.split(";")[0], 16)])
                  for category in ("onecore", "sapi") for _, name, lcid in image[category]]
        assert sorted(_records(voices_for(tag))) == sorted(tokens), tag


#: {tag: the short names, in order} for the rows that are not an image, and for the images whose order the rule changes.
ROWS_BY_NAME = {
    "es-ES": ["Helena", "Laura", "Pablo", "Helena Desktop", "Zira Desktop"],
    "eu-ES": ["Helena", "Laura", "Pablo", "Zira Desktop", "Helena Desktop"],
    "gl-ES": ["Helena", "Laura", "Pablo", "Zira Desktop", "Helena Desktop"],
    "nn-NO": ["Jon", "Zira Desktop"],
}


@pytest.mark.parametrize("tag", ROWS_BY_NAME)
def test_the_default_voice_takes_the_first_place(tag):
    """Known-bad: the registry order; the interface language of es-ES puts its Desktop voice first in the second category, one
    of eu-ES (no voice of its language) leaves the order of the token names."""
    assert _names(voices_for(tag)) == ROWS_BY_NAME[tag]


@pytest.mark.parametrize("tag, row", [
    ("es-AR", "es-MX"), ("es-CL", "es-MX"), ("es-US", "es-MX"), ("es-419", "es-MX"), ("es-GQ", "es-ES"), ("es-PH", "es-ES"),
    ("es", "es-ES"), ("en", "en-US"), ("en-NZ", "en-US"), ("fr-CA", "fr-CA"), ("fr-CI", "fr-FR"), ("de-LU", "de-DE"),
    ("pt-AO", "pt-BR"), ("ca", "ca-ES"), ("ca-es-valencia", "ca-ES-valencia"), ("sr-Cyrl-RS", "sr-Latn-RS"),
    ("nb", "nb-NO"), ("sv-FI", "sv-SE"), ("sw-KE", "en-US"), ("tl", "en-US"),
])
def test_a_tag_gets_the_row_of_its_windows(tag, row):
    assert voices_for(tag) == ",".join(_rows()[row])


def test_no_voice_of_a_row_is_listed_twice_and_every_record_is_four_fields():
    for tag, records in _rows().items():
        fields = [record.split("|") for record in records]
        assert all(len(f) == 4 and f[0] and f[2:] == ["0", "1"] for f in fields), tag
        assert len({(f[0], f[1]) for f in fields}) == len(records), tag
        assert _records(",".join(records)) == list(records), tag


def test_the_english_row_is_the_retail_table():
    """R36: the five voices a retail Firefox lists on an English (United States) Windows."""
    assert voices_for("en-US") == VOICES


@pytest.mark.parametrize("value, records", [
    ("A|en-US|0|1,B, C|de-DE|0|1", ["A|en-US|0|1", "B, C|de-DE|0|1"]),
    (" A|en-US|0|1 ,,B|en-US|0|1,", ["A|en-US|0|1", "B|en-US|0|1"]),
    ("A|en-US|0|1,,Huihui - Chinese (Simplified, PRC)|zh-CN|0|1",
     ["A|en-US|0|1", "Huihui - Chinese (Simplified, PRC)|zh-CN|0|1"]),
    ("", []),
])
def test_a_record_ends_at_the_first_comma_after_its_name(value, records):
    assert _records(value) == records


#: {(the tag asked, the country of the exit): the row}. A tag with no country takes the exit's, as the regional format does;
#: Chinese takes the row of its script, which is that of its build.
SESSIONS = {
    ("fr", "CA"): "fr-CA", ("fr", "FR"): "fr-FR", ("fr", "BE"): "fr-FR", ("de", "AT"): "de-AT", ("de", "CH"): "de-CH",
    ("de", "DE"): "de-DE", ("nl", "BE"): "nl-BE", ("es-AR", "AR"): "es-MX", ("es-CL", "CL"): "es-MX",
    ("ca-valencia", "ES"): "ca-ES-valencia", ("be", "BY"): "be-BY", ("en-CA", "CA"): "en-CA",
    ("zh-Hant-TW", "TW"): "zh-TW", ("zh-Hant-HK", "HK"): "zh-TW", ("zh-Hant", "SG"): "zh-TW", ("zh-HK", "HK"): "zh-TW",
    ("zh-Hans-HK", "HK"): "zh-CN", ("zh-SG", "SG"): "zh-CN", ("zh", "TW"): "zh-CN",
}


@pytest.mark.parametrize("tag, country", SESSIONS)
def test_a_session_declares_the_row_of_its_language_and_of_its_exit(tag, country):
    locale = dataclasses.replace(decide_session_locale(tag), country=country)
    prefs = translate_profile_to_prefs(generate_profile(7), locale=locale, timezone="Europe/Rome")
    assert prefs[PREF] == ",".join(_rows()[SESSIONS[tag, country]])


def _persona_round_trip(tmp_path, pin, tag):
    prefs = translate_profile_to_prefs(generate_profile(7, pin=pin), locale=SessionLocale.of(tag), timezone="Europe/Rome")
    values = values_from_declaration(prefs, {"seed": 7, "pin": pin, "location": None}, seed=7)
    write_persona(tmp_path, values)
    return parse_persona(persona_path(tmp_path).read_bytes())


@pytest.mark.parametrize("row", ["it-IT", "zh-TW", "en-US"])
def test_a_file_that_pinned_the_voices_of_a_row_is_read(tmp_path, row):
    """A name of a row holds a comma (``Chinese (Traditional, Taiwan)``): the pin and the file take it whole."""
    voices = ",".join(_rows()[row])
    assert _persona_round_trip(tmp_path, {"hardware.voices": voices}, "it-IT").voices == voices


#: The eight voices release 79 declared for Italian: an English (United States) Windows with Italian added.
RELEASE_79_ITALIAN = ["David", "Mark", "Zira", "Cosimo", "Elsa", "David Desktop", "Zira Desktop", "Elsa Desktop"]


def test_the_italian_list_of_release_79_stays_admitted_and_no_session_gets_it(tmp_path):
    from invisible_core._fpforge.profile import admitted_voices
    from invisible_core._windows_voices import ITALIAN_ADDED

    voices = ",".join(ITALIAN_ADDED)
    assert _names(voices) == RELEASE_79_ITALIAN
    assert voices in admitted_voices() and voices not in {",".join(records) for records in _rows().values()}
    assert _persona_round_trip(tmp_path, {"hardware.voices": voices}, "it-IT").voices == voices


def test_a_session_without_a_country_in_its_tag_and_no_exit_takes_the_language_s_own():
    prefs = translate_profile_to_prefs(generate_profile(7), locale="de", timezone="UTC")
    assert prefs[PREF] == voices_for("de-DE")
