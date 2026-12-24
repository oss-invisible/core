"""The zone a session declares is the name a retail Firefox on Windows gives it: the first name of the entry of ICU's
``windowsZones`` for the Windows zone and the region (``common/wintz.cpp``), never a name no Windows PC shows."""
from __future__ import annotations

import importlib.resources
import importlib.util
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from invisible_core import _geo, _windows_zones
from invisible_core._zone_name import windows_zone_name
from invisible_core.juggler.instance import Browser
from invisible_core.prefs.session import asked

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]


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


def test_the_table_is_what_its_script_writes():
    """Known-bad: a name changed by hand in the generated table, or another ``windowsZones.txt`` than the pinned one."""
    spec = importlib.util.spec_from_file_location("_gen_windows_zones", ROOT / "scripts" / "gen_windows_zones.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.render() == Path(_windows_zones.__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize("given, said", [
    ("America/Detroit", "America/New_York"),
    ("America/Indiana/Knox", "America/Chicago"),
    ("America/Argentina/Cordoba", "America/Buenos_Aires"),
    ("EST5EDT", "America/New_York|no Windows PC"),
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
    # another name of a zone Windows shows: declared as windowsZones writes it
    ("Asia/Ho_Chi_Minh", "Asia/Saigon"),
    ("Asia/Kolkata", "Asia/Calcutta"),
    ("Europe/Kyiv", "Europe/Kiev"),
    ("US/Eastern", "America/New_York"),
    ("UTC", "Etc/UTC"),
])
def test_a_zone_the_caller_gives_is_declared_as_windows_writes_it(given, declared):
    """Known-bad: the caller's spelling declared, a name no Windows PC gives; or an alias of a Windows name refused."""
    sent = []
    browser = Browser.__new__(Browser)
    browser.context_send = lambda command, params: sent.append(params.get("timezoneId"))
    browser.live = None
    Browser.apply_context_options(browser, "c", {"timezoneId": given})
    assert (asked("en-US", given).zone, sent) == (declared, [declared])


def test_an_exit_whose_zone_no_windows_pc_has_declares_utc_and_the_launch_goes_on(monkeypatch):
    """Known-bad: the name of the GeoIP record declared for an exit no Windows zone holds, which the prefs then refuse: a launch with
    ``timezone="auto"`` that fails for a name the caller never wrote."""
    record = {"location": {"time_zone": "Antarctica/Troll"}, "country": {"iso_code": "AQ"}}
    monkeypatch.setattr(_geo, "_geo_record", lambda ip, mmdb: record)
    zone = _geo.ip_to_timezone("198.51.100.4", "x.mmdb")
    assert (zone, asked("en-US", zone).zone) == ("Etc/UTC", "Etc/UTC")
