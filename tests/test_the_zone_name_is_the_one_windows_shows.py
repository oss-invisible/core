"""The zone a session declares is the name a retail Firefox on Windows gives it: the first name of the entry of ICU's
``windowsZones`` for the Windows zone and the region (``common/wintz.cpp``), never a name no Windows PC shows."""
from __future__ import annotations

import datetime
import hashlib
import importlib.resources
import importlib.util
import re
import types
import zoneinfo
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from invisible_core import _geo, _windows_zones, _zone_name
from invisible_core._locale import _zone_country
from invisible_core._zone_name import exit_zone_name, windows_zone_name
from invisible_core.juggler.instance import Browser
from invisible_core.prefs.session import asked

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
#: SHA-256 of js/src/tests/non262/Intl/DateTimeFormat/timeZone_links.js, the table SpiderMonkey's own test asserts ``Intl``
#: against (Firefox 162.0.2, tz database 2026f). The generator of the tables never reads it.
LINKS_PIN = "a6ea7798a8a8d01e01bfb8cb975383560d47a6c72627105f21d6743e1df22475"


@pytest.mark.parametrize("zone, country, name", [
    # the entry of the country is another name of the same Windows zone
    ("America/Detroit", "US", "America/New_York"),
    ("America/Indiana/Knox", "US", "America/Chicago"),
    ("Australia/Melbourne", "AU", "Australia/Sydney"),
    ("America/Monterrey", "MX", "America/Mexico_City"),
    # Windows lists a former name of the database, and ICU gives it as it is
    ("Asia/Ho_Chi_Minh", "VN", "Asia/Saigon"),
    ("Asia/Kolkata", "IN", "Asia/Calcutta"),
    ("Europe/Kyiv", "UA", "Europe/Kiev"),
    ("America/Argentina/Cordoba", "AR", "America/Buenos_Aires"),
    # the Windows zone of the record's zone has no entry for the country: the country's zone with the same offsets
    ("Asia/Bangkok", "VN", "Asia/Saigon"),
    # no Windows zone holds it
    ("Antarctica/Troll", "AQ", "Antarctica/Troll"),
    # a record with no country: the country of the zone itself
    ("Europe/Rome", None, "Europe/Rome"),
    # windowsZones writes a former name that ICU and the database link to different zones: ICU's is the one
    ("America/Atikokan", "CA", "America/Coral_Harbour"),
    ("Africa/Asmara", "ER", "Africa/Asmera"),
    ("Pacific/Chuuk", "FM", "Pacific/Truk"),
    ("Pacific/Pohnpei", "FM", "Pacific/Ponape"),
])
def test_the_name_of_a_zone_for_a_country_is_the_one_of_windows(zone, country, name):
    """Known-bad: the name of the GeoIP record declared as it is, which gives a PC of Michigan ``America/Detroit``."""
    assert windows_zone_name(zone, country) == name


def test_every_zone_of_the_database_gets_a_name_that_is_its_own_windows_name():
    """Known-bad: a name that is not a zone, or one that the same rule would rename again for the same country."""
    text = (importlib.resources.files("tzdata") / "zoneinfo" / "zone.tab").read_text(encoding="utf-8")
    pairs = [(row[2], row[0]) for row in (line.split("\t") for line in text.splitlines() if not line.startswith("#"))]
    wrong = []
    for zone, country in pairs:
        name = windows_zone_name(zone, country)
        ZoneInfo(name)
        again = windows_zone_name(name, country)
        if again != name:
            wrong.append((zone, country, name, again))
    assert len(pairs) > 400 and not wrong, wrong


@pytest.mark.parametrize("name, country", [
    ("America/Coral_Harbour", "CA"), ("Africa/Asmera", "ER"), ("Pacific/Truk", "FM"), ("Pacific/Ponape", "FM")])
def test_a_name_windows_writes_has_the_country_of_the_zone_icu_says_it_is(name, country):
    """Known-bad: the country of the zone the database has merged the name into, which gives a PC of Atikokan Panama's."""
    assert _zone_country(name) == country


def test_every_name_of_the_database_is_of_the_zone_firefox_says():
    """Known-bad: what zone a name is taken from the links of the database: ``Iceland`` is Reykjavik's and not Abidjan's,
    ``EST5EDT`` is New York's."""
    from invisible_core._zone_spellings import CURRENT_NAME, ZONE_NAMES

    table = (ROOT / "tests" / "data" / "timeZone_links.js").read_bytes()
    assert hashlib.sha256(table).hexdigest() == LINKS_PIN
    links = dict(re.findall(r'^    "([^"]+)": "([^"]+)",', table.decode(), re.M))
    assert len(links) == 152
    # the table writes "UTC" for the names of the two clocks the tz database keeps apart under Etc; "Factory" is no zone
    # (ICU says Etc/Unknown, and make_intl_data.py leaves it out of Firefox)
    said = {"Etc/GMT": "UTC", "Etc/UTC": "UTC"}
    ours = {name: CURRENT_NAME.get(name, name) for name in ZONE_NAMES - {"Factory"}}
    wrong = {name: (zone, links.get(name, name)) for name, zone in ours.items() if said.get(zone, zone) != links.get(name, name)}
    assert len(ours) > 590 and not wrong, wrong


def test_the_name_of_a_zone_is_the_same_in_every_year(monkeypatch):
    """Known-bad: two zones told apart only by the offsets of the current year: from 2027 Manitoba keeps -5 all year as Atikokan
    does, and an exit of Atikokan declares Etc/UTC."""
    text = (importlib.resources.files("tzdata") / "zoneinfo" / "zone.tab").read_text(encoding="utf-8")
    pairs = [(row[2], row[0]) for row in (line.split("\t") for line in text.splitlines() if not line.startswith("#"))]
    names = {pair: set() for pair in pairs}
    for year in range(2024, 2038):
        today = types.SimpleNamespace(today=lambda year=year: datetime.date(year, 1, 2))
        monkeypatch.setattr(_zone_name, "datetime",
                            types.SimpleNamespace(date=today, datetime=datetime.datetime, timedelta=datetime.timedelta))
        for zone, country in pairs:
            names[zone, country].add(exit_zone_name(zone, country))
    assert len(pairs) > 400
    assert not {pair: seen for pair, seen in names.items() if len(seen) > 1}


def test_the_offsets_that_choose_a_name_are_those_of_the_tzdata_package(tmp_path):
    """Known-bad: the offsets read from the machine's database, so that a host with other data declares another name: a PC of
    France with a record of Monaco, whose clock the machine here says is UTC."""
    (tmp_path / "Europe").mkdir()
    (tmp_path / "Europe" / "Monaco").write_bytes(
        (importlib.resources.files("tzdata") / "zoneinfo" / "Etc" / "UTC").read_bytes())
    before = zoneinfo.TZPATH
    zoneinfo.reset_tzpath(to=[str(tmp_path)])
    ZoneInfo.clear_cache()
    try:
        assert windows_zone_name("Europe/Monaco", "FR") == "Europe/Paris"
    finally:
        zoneinfo.reset_tzpath(to=before)
        ZoneInfo.clear_cache()


def test_the_tables_are_what_their_script_writes():
    """Known-bad: a name changed by hand in a generated table, or other source files than the pinned ones."""
    from invisible_core import _zone_spellings

    spec = importlib.util.spec_from_file_location("_gen_windows_zones", ROOT / "scripts" / "gen_windows_zones.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.render() == Path(_windows_zones.__file__).read_text(encoding="utf-8")
    assert script.render_spellings() == Path(_zone_spellings.__file__).read_text(encoding="utf-8")


def test_a_zone_of_a_newer_database_than_the_tables_is_refused_and_an_exit_in_it_declares_utc(tmp_path):
    """Known-bad: the generated names as the only ones there are, so that a zone the machine's database has and the table does
    not comes back from the caller as it was written."""
    from invisible_core import _zone_spellings
    from invisible_core._zone_name import given_zone

    new = "Mars/Olympus"
    (tmp_path / "Mars").mkdir()
    (tmp_path / "Mars" / "Olympus").write_bytes(
        (importlib.resources.files("tzdata") / "zoneinfo" / "Etc" / "UTC").read_bytes())
    before = zoneinfo.TZPATH
    zoneinfo.reset_tzpath(to=[str(tmp_path)])
    try:
        assert new not in _zone_spellings.ZONE_NAMES and ZoneInfo(new)
        with pytest.raises(ValueError, match="no Windows PC has a name for it, use another zone"):
            given_zone(new)
        assert exit_zone_name(new, None) == "Etc/UTC"
        assert exit_zone_name(new, "IT") == "Etc/UTC"  # the tzdata package has no such zone to tell the time of
    finally:
        zoneinfo.reset_tzpath(to=before)
        ZoneInfo.clear_cache(only_keys=[new])


@pytest.mark.parametrize("given, said", [
    ("America/Detroit", "America/New_York"),
    ("America/Indiana/Knox", "America/Chicago"),
    ("America/Argentina/Cordoba", "America/Buenos_Aires"),
    ("Antarctica/Troll", "no Windows PC"),
])
def test_a_zone_the_caller_gives_that_no_windows_shows_is_refused_with_its_name(given, said, monkeypatch):
    """Known-bad: the caller's zone declared as given. Refused where the launch takes it (before the exit is measured), where the
    prefs take it, and as the zone of a context."""
    def measured(*a, **k):
        raise AssertionError("the exit was measured for a zone that is refused")

    monkeypatch.setattr(_geo, "measure_exit", measured)
    for take in (lambda: asked("en-US", given),
                 lambda: _geo.prepare_session_geo(given, None),
                 lambda: Browser.apply_context_options(Browser.__new__(Browser), "c", {"timezoneId": given})):
        with pytest.raises(ValueError, match=said):
            take()


@pytest.mark.parametrize("given, declared", [
    ("America/New_York", "America/New_York"),
    ("Asia/Saigon", "Asia/Saigon"),
    ("Asia/Calcutta", "Asia/Calcutta"),
    # another name of a zone Windows shows: declared as windowsZones writes it
    ("Asia/Ho_Chi_Minh", "Asia/Saigon"),
    ("Asia/Kolkata", "Asia/Calcutta"),
    ("Europe/Kyiv", "Europe/Kiev"),
    ("US/Eastern", "America/New_York"),
    ("UTC", "Etc/UTC"),
    ("America/Atikokan", "America/Coral_Harbour"),
    # a name only the caller gives: ICU's alias says its zone, where the database has merged it into another country's
    ("Africa/Timbuktu", "Africa/Bamako"),
    ("America/Virgin", "America/St_Thomas"),
    ("Antarctica/South_Pole", "Antarctica/McMurdo"),
    ("Atlantic/Jan_Mayen", "Arctic/Longyearbyen"),
    ("Pacific/Yap", "Pacific/Truk"),
    # names of the database that ICU's alias gives a city (timezoneTypes.txt, intl/components/gtest/TestLegacyPOSIXTimeZone.cpp)
    ("Iceland", "Atlantic/Reykjavik"),
    ("EST5EDT", "America/New_York"),
    ("CST6CDT", "America/Chicago"),
    ("MST7MDT", "America/Denver"),
    ("PST8PDT", "America/Los_Angeles"),
])
def test_a_zone_the_caller_gives_is_declared_as_windows_writes_it(given, declared):
    """Known-bad: the caller's spelling declared, a name no Windows PC gives; or an alias of a Windows name refused."""
    sent = []
    browser = Browser.__new__(Browser)
    browser.context_send = lambda command, params: sent.append(params.get("timezoneId"))
    browser.live = None
    Browser.apply_context_options(browser, "c", {"timezoneId": given})
    assert (asked("en-US", given).zone, sent) == (declared, [declared])


def test_an_exit_whose_zone_no_windows_pc_has_declares_a_zone_its_network_picks_and_the_launch_goes_on(monkeypatch):
    """Known-bad: the name of the GeoIP record declared for an exit no Windows zone holds, which the prefs then refuse: a launch with
    ``timezone="auto"`` that fails for a name the caller never wrote; or Etc/UTC, with a language and a position of another place."""
    record = {"location": {"time_zone": "Antarctica/Troll"}, "country": {"iso_code": "AQ"}}
    monkeypatch.setattr(_geo, "_geo_record", lambda ip, mmdb: record)
    zone = _geo.ip_to_timezone("198.51.100.4", "x.mmdb")
    assert zone not in ("Etc/UTC", "Antarctica/Troll") and asked("en-US", zone).zone == zone
