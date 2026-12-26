"""The language of a session whose exit has no country (or no address) is the one of the declared timezone's country.

KNOWN-BAD: it was en-US, so `timezone="Europe/Rome"` behind a proxy whose echoes were blocked gave a page an Italian
clock and an American browser.
"""

from __future__ import annotations

import pytest

from invisible_core import _geo
from invisible_core._locale import _COUNTRY_FIREFOX_BUILDS, _language_list, decide_session_locale

from _exit_support import an_exit, fake_measure_exit

pytestmark = pytest.mark.unit

SOCKS = {"server": "socks5://127.0.0.1:1"}
IP = "203.0.113.7"


@pytest.fixture
def database(monkeypatch):
    """The geoip database: the country it has for the exit is what each test says (None: no country)."""
    answers = {"country": None, "zone": "Europe/Rome"}
    monkeypatch.setattr(_geo, "ensure_geoip_mmdb", lambda *a, **k: "db")
    monkeypatch.setattr(_geo, "ip_to_country", lambda ip, db: answers["country"])
    monkeypatch.setattr(_geo, "ip_to_timezone", lambda ip, db: answers["zone"])
    return answers


def _launch(monkeypatch, timezone, ip=IP):
    monkeypatch.setattr(_geo, "measure_exit", fake_measure_exit(ip))
    return _geo.prepare_session_geo(timezone, SOCKS, "auto")


def _most_run(country):
    return max(_COUNTRY_FIREFOX_BUILDS[country], key=lambda share: share[1])[0]


@pytest.mark.parametrize("timezone,declared,country", [
    ("Europe/Rome", "Europe/Rome", "IT"),
    ("Europe/Oslo", "Europe/Oslo", "NO"),      # in zone.tab, and a link to Europe/Berlin in tzdata: its own country
    ("Asia/Calcutta", "Asia/Calcutta", "IN"),    # a former name, linked
    ("US/Eastern", "America/New_York", "US"),   # no Windows PC shows it: declared as its zone
    ("Europe/Kiev", "Europe/Kiev", "UA"),
])
def test_an_address_with_no_country_takes_the_country_of_the_zone(monkeypatch, database, capsys, timezone, declared, country):
    geo = _launch(monkeypatch, timezone)
    database["country"] = country
    with_that_country = decide_session_locale("auto", egress_ip=IP, proxy=SOCKS)
    assert geo.locale == with_that_country
    assert geo.locale.region == country
    assert f"the country of the timezone {declared}" in capsys.readouterr().err


def test_the_zone_of_the_database_is_used_when_no_zone_was_asked(monkeypatch, database):
    geo = _launch(monkeypatch, "auto")
    database["country"] = "IT"
    assert geo.timezone == "Europe/Rome"
    assert geo.locale == decide_session_locale("auto", egress_ip=IP, proxy=SOCKS)


@pytest.mark.parametrize("country", ["IT", "CH", "BE"])
def test_no_address_takes_the_build_most_of_the_zones_country_runs(monkeypatch, database, country):
    zone = {"IT": "Europe/Rome", "CH": "Europe/Zurich", "BE": "Europe/Brussels"}[country]
    geo = _launch(monkeypatch, zone, ip=None)
    assert geo.locale.region == country
    assert geo.locale.languages == tuple(_language_list(_most_run(country)).split(", "))


def test_the_exit_country_still_wins_over_the_zone(monkeypatch, database):
    database["country"] = "FR"
    assert _launch(monkeypatch, "Europe/Rome").locale.region == "FR"


@pytest.mark.parametrize("timezone", ["UTC", "Etc/GMT+5"])
def test_a_zone_that_is_in_no_country_stays_en_us(monkeypatch, database, capsys, timezone):
    geo = _launch(monkeypatch, timezone)
    assert geo.locale == decide_session_locale("en-US")
    assert "falling back to en-US" in capsys.readouterr().err


@pytest.mark.parametrize("timezone, country", [("CET", "BE"), ("EST", "PA")])
def test_a_former_name_takes_the_country_of_the_zone_it_is_declared_as(monkeypatch, database, timezone, country):
    """The database links ``CET`` to ``Europe/Brussels`` and ``EST`` to ``America/Panama``, the names declared for them."""
    geo = _launch(monkeypatch, timezone, ip=None)
    assert geo.locale.region == country


def test_every_country_zone_of_the_tz_database_names_a_country():
    from invisible_core._locale import _zone_countries

    countries = _zone_countries()
    assert len(countries) > 500
    assert all(len(code) == 2 and code.isupper() for code in countries.values())
