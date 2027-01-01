"""The regional format a session declares (``juggler.locale.regional``) is one Windows has: the language of the session in the
country of its exit, else in the country Windows gives the language.

Firefox takes its numbers, dates, hours and collation from the Windows regional settings when their language is the
application's (``LocaleService::GetRegionalPrefsLocales``). Known-bad: a session that declared ``ja``, ``de`` or ``ar`` took the
format of the language alone, which no Windows has (``ar`` alone gave Latin digits, where a Saudi Windows gives Arabic-Indic ones).

The formats and the country of each language are read from Windows by ``scripts/retail/windows_regional_formats.py``.
"""
import importlib.util
from pathlib import Path

import pytest

from _exit_support import an_exit
from invisible_core import _geo
from invisible_core._fpforge import generate_profile
from invisible_core._locale import SessionLocale, decide_session_locale
from invisible_core.launch import write_user_js
from invisible_core.persona_file import persona_path, values_from_declaration, write_persona
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
IP = "203.0.113.7"


def test_the_module_is_the_one_its_script_writes():
    """Known-bad: a row changed by hand in the generated module, or another source file than the pinned one."""
    from invisible_core import _windows_regional_formats

    spec = importlib.util.spec_from_file_location("_gen_windows_regional_formats", ROOT / "scripts" / "gen_windows_regional_formats.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.render() == Path(_windows_regional_formats.__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize("language, regional", [("ar", "ar-SA"), ("ja", "ja-JP"), ("de", "de-DE")])
def test_a_language_without_a_country_declares_a_format_windows_has(language, regional):
    prefs = translate_profile_to_prefs(generate_profile(7), locale=decide_session_locale(language), timezone="Europe/Rome")
    assert prefs.get("juggler.locale.regional") == regional


@pytest.mark.parametrize("tag, country, regional", [
    ("de", "AT", "de-AT"),                      # the language in the country of the exit, a format Windows has
    ("de", "US", "de-DE"),                      # Windows has no German of the United States: the country it gives German
    ("fr", "BE", "fr-BE"),
    ("ar", None, "ar-SA"),                      # Windows' own, not the CLDR's (ar-EG)
    ("ar", "EG", "ar-EG"),
    ("ja", "US", "ja-JP"),
    ("ca-valencia", "ES", "ca-ES-valencia"),    # the variant stays at the end
    ("tl", "PH", "tl"),                         # a language Windows has no format for keeps itself
    ("es-419", None, "es-419"),
    ("de-JP", "DE", "de-JP"),                   # a region the caller wrote is the caller's
    ("it-IT", "FR", "it-IT"),
    ("en-US", "IT", "en-US"),
])
def test_the_regional_format_is_the_language_in_a_country_windows_has(tag, country, regional):
    assert SessionLocale((tag, "en-US"), country=country).regional == regional


@pytest.mark.parametrize("language", ["it-IT", "en-US", "pt-BR", "zh-CN"])
def test_a_language_with_its_country_is_its_own_format(language):
    """Known-bad: the new pref changing a session that already declared its country."""
    locale = decide_session_locale(language)
    prefs = translate_profile_to_prefs(generate_profile(7), locale=locale, timezone="Europe/Rome")
    assert locale.regional == locale.primary and "juggler.locale.regional" not in prefs


@pytest.mark.parametrize("language", ["it-IT", "en-US"])
def test_the_profile_of_a_language_with_its_country_holds_nothing_about_the_regional_format(tmp_path, monkeypatch, language):
    """Behind an exit of another country too: what the browser is given is what it was given before the regional format was declared."""
    _database(monkeypatch, "AT")
    locale = _geo.session_geo_of(an_exit(IP), "Europe/Vienna", None, language).locale
    prefs = translate_profile_to_prefs(generate_profile(7), locale=locale, timezone="Europe/Vienna")
    written = write_user_js(tmp_path, prefs).read_text(encoding="utf-8")
    assert "juggler.locale.regional" not in written and "invisible.server.exit_country" not in written


def _database(monkeypatch, country):
    monkeypatch.setattr(_geo, "ensure_geoip_mmdb", lambda *a, **kw: "fake.mmdb")
    monkeypatch.setattr(_geo, "ip_to_country", lambda ip, mmdb: country)
    monkeypatch.setattr(_geo, "ip_to_coordinates", lambda ip, mmdb: (48.2, 16.4))


@pytest.mark.parametrize("zone", ["Europe/Vienna", "Asia/Tokyo"])
def test_a_language_without_a_country_takes_the_country_of_the_exit(monkeypatch, tmp_path, zone):
    """Also when the zone the caller wrote is another country's: the exit is where the network says the machine is."""
    _database(monkeypatch, "AT")
    locale = _geo.session_geo_of(an_exit(IP), zone, None, "de").locale
    assert (locale.primary, locale.country, locale.regional) == ("de", "AT", "de-AT")
    prefs = translate_profile_to_prefs(generate_profile(7), locale=locale, timezone=zone)
    assert (prefs["juggler.locale.regional"], prefs["invisible.server.exit_country"]) == ("de-AT", "AT")
    assert "invisible.server.exit_country" not in write_user_js(tmp_path, prefs).read_text(encoding="utf-8")


def test_the_country_of_the_exit_is_written_in_no_file_of_a_profile(monkeypatch, tmp_path):
    """The two writers of a launch, `user.js` and the persona file, and every byte of what they leave in the profile."""
    _database(monkeypatch, "AT")
    locale = _geo.session_geo_of(an_exit(IP), "Europe/Vienna", None, "de").locale
    prefs = translate_profile_to_prefs(generate_profile(7), locale=locale, timezone="Europe/Vienna")
    assert prefs["invisible.server.exit_country"] == "AT"  # the launch declares it
    write_user_js(tmp_path, prefs)
    write_persona(tmp_path, values_from_declaration(prefs, None, seed=7))
    written = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert {"user.js", persona_path(tmp_path).name} <= {path.name for path in written}
    assert [path.name for path in written if b"exit_country" in path.read_bytes()] == []


@pytest.mark.parametrize("zone, regional", [("Europe/Vienna", "de-AT"), ("Asia/Tokyo", "de-DE")])
def test_without_the_database_the_country_of_the_zone_stands_in(monkeypatch, zone, regional):
    def cannot_be_obtained(*a, **kw):
        raise OSError("no database")

    monkeypatch.setattr(_geo, "ensure_geoip_mmdb", cannot_be_obtained)
    assert _geo.session_geo_of(an_exit(IP), zone, None, "de").locale.regional == regional


@pytest.mark.parametrize("country, ip, language, regional", [
    ("JP", "198.51.100.1", "ja", "ja-JP"),
    ("DE", "198.51.100.1", "de", "de-DE"),
    ("FR", "198.51.100.1", "fr", "fr-FR"),
    ("SA", "198.51.100.2", "ar", "ar-SA"),
    ("SA", "198.51.100.1", "en-US", "en-US"),   # most Saudi networks run the English build: its format is its own
])
def test_auto_declares_the_format_of_the_country_for_every_seed(monkeypatch, country, ip, language, regional):
    """The builds of these countries name no region: the format comes from the exit, never from the seed."""
    _database(monkeypatch, country)
    locale = decide_session_locale("auto", egress_ip=ip)
    assert locale.primary == language
    for seed in (7, 42, 1234):
        prefs = translate_profile_to_prefs(generate_profile(seed), locale=locale, timezone="Europe/Rome")
        assert prefs.get("juggler.locale.regional", locale.primary) == regional, seed
