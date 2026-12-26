"""An exit whose record says no place takes the one the network of the exit picks: zone, language and position agree, the same
network gives the same place and the persona seed has no say in the zone or the language."""
from __future__ import annotations

import collections
import importlib.util
import json
import math
import re
from pathlib import Path

import pytest

from _exit_support import an_exit
from invisible_core import _geo
from invisible_core._geoposition import position_to_declare
from invisible_core._locale import _COUNTRY_FIREFOX_BUILDS, _from_country, _from_tag
from invisible_core._zone_name import exit_zone_name
from invisible_core._zone_spellings import CURRENT_NAME

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SEED = 7
PROXY = {"server": "http://h:8080"}
ONE = "2001:db8:1:1::1"


def _record(country, zone, latitude=1.0, longitude=2.0):
    return {"location": {"time_zone": zone, "latitude": latitude, "longitude": longitude}, "country": {"iso_code": country}}


#: The three records of the database that say no place: a zone no Windows PC shows, and a fixed offset of a country with no zone.
TROLL = _record("AQ", "Antarctica/Troll", -72.01, 2.53)
HEARD = _record("HM", "Etc/GMT-5", -53.1, 73.5)
BOUVET = _record("BV", "Etc/GMT", -54.4, 3.4)


def _script(path):
    spec = importlib.util.spec_from_file_location("_loaded_" + Path(path).stem, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _zone_places():
    """``{country: [(zone, latitude, longitude)]}`` of the pinned zone.tab (ISO 6709: two digits of latitude degrees, three of
    longitude)."""
    generator = _script("scripts/gen_windows_zones.py")

    def degrees(text, width):
        digits = text[1:]
        value = int(digits[:width]) + (int(digits[width:width + 2]) * 60 + int(digits[width + 2:] or 0)) / 3600
        return round(-value if text[0] == "-" else value, 4)

    places = {}
    for line in generator.pinned("zone.tab", generator.ZONE_TAB_PIN).decode("utf-8").splitlines():
        if line and not line.startswith("#"):
            country, point, zone = line.split("\t")[:3]
            latitude, longitude = re.fullmatch(r"([+-]\d+)([+-]\d+)", point).groups()
            places.setdefault(country, []).append((zone, degrees(latitude, 2), degrees(longitude, 3)))
    return places


def _figures():
    return json.loads((ROOT / "scripts" / "tables" / "sources" / "hidden-location.json").read_text(encoding="utf-8"))


def _says(monkeypatch, record):
    monkeypatch.setattr(_geo, "ensure_geoip_mmdb", lambda *a, **k: "x.mmdb")
    monkeypatch.setattr(_geo, "_geo_record", lambda ip, mmdb: record)


def _network(n):
    return "2001:db8:%x::1" % n


def _session(ip, timezone="auto", locale="auto", seed=SEED):
    return _geo.session_geo_of(an_exit(ip, v6=ip if ":" in ip else None), timezone, PROXY, locale, seed=seed)


def _position(value):
    return None if value is None or value.latitude is None else (value.latitude, value.longitude, value.accuracy)


def _shares_hold(drawn, weights, draws):
    """Every name drawn has a weight, and each of the eight heaviest comes out in its share, within four standard deviations."""
    assert set(drawn) <= {name for name, weight in weights.items() if weight}, sorted(drawn)
    total = sum(weights.values())
    for name, weight in sorted(weights.items(), key=lambda item: -item[1])[:8]:
        share = weight / total
        assert abs(drawn[name] - draws * share) <= 4 * math.sqrt(draws * share * (1 - share)), (name, drawn[name], draws * share)


@pytest.mark.parametrize("record", [TROLL, HEARD, BOUVET], ids=["troll", "heard", "bouvet"])
def test_zone_language_and_position_of_a_hidden_exit_are_those_of_one_country(monkeypatch, record):
    """Known-bad: Etc/UTC, or a zone of another part of the world, with the language and the position of the record."""
    _says(monkeypatch, record)
    places = _zone_places()
    for n in range(200):
        ip = _network(n)
        geo = _session(ip)
        country = _geo.ip_to_country(ip, "x.mmdb")
        assert country in _COUNTRY_FIREFOX_BUILDS and country in places, country
        assert geo.locale == _from_country(country, ip), (country, geo.locale)
        points = [(latitude, longitude) for zone, latitude, longitude in places[country]
                  if exit_zone_name(zone, country) == geo.timezone]
        assert points, (country, geo.timezone)
        assert _position(geo) in [_position(position_to_declare(SEED, *point)) for point in points]
        assert _geo.ip_to_timezone(ip, "x.mmdb") == geo.timezone
        assert _geo.ip_to_coordinates(ip, "x.mmdb") in points


def test_the_same_network_gives_the_same_place_and_other_networks_other_places(monkeypatch):
    """Known-bad: a place drawn again at every launch, or one place for every hidden exit."""
    _says(monkeypatch, TROLL)
    first, again = _session("2001:db8:1:1::1"), _session("2001:db8:1:1:ffff::2")
    assert (first.timezone, first.locale, _position(first)) == (again.timezone, again.locale, _position(again))
    assert len({_session(_network(n)).timezone for n in range(50)}) > 1


def test_the_persona_seed_has_no_say_in_the_zone_or_the_language(monkeypatch):
    """Known-bad: the place drawn with the seed, so one network is in another country for every profile."""
    _says(monkeypatch, TROLL)
    for n in range(20):
        one, other = _session(_network(n), seed=1), _session(_network(n), seed=2)
        assert (one.timezone, one.locale) == (other.timezone, other.locale)


def test_a_thousand_networks_take_the_countries_in_the_shares_of_their_page_loads(monkeypatch):
    """Known-bad: a country taken in equal parts, or one that Firefox has no build or no page load for."""
    _says(monkeypatch, TROLL)
    figures, places = _figures(), _zone_places()
    loads = {country: figures["loads"][country] for country in _COUNTRY_FIREFOX_BUILDS
             if figures["loads"].get(country) and country in places}
    assert "AQ" not in loads
    drawn = collections.Counter(_geo.ip_to_country(_network(n), "x.mmdb") for n in range(1000))
    _shares_hold(drawn, loads, 1000)


def test_a_language_with_a_region_gives_the_country_and_the_network_picks_its_zone(monkeypatch):
    """Known-bad: a zone of another country than the region of the language, or one zone for a country with many."""
    _says(monkeypatch, TROLL)
    places = _zone_places()
    zones_of_us = {zone for zone, _, _ in places["US"]}
    weights = collections.Counter()
    for zone, addresses in _figures()["addresses"]["US"].items():
        if CURRENT_NAME.get(zone, zone) in zones_of_us:
            weights[exit_zone_name(CURRENT_NAME.get(zone, zone), "US")] += addresses
    drawn = collections.Counter(_session(_network(n), locale="en-US").timezone for n in range(1000))
    _shares_hold(drawn, weights, 1000)
    swiss = {exit_zone_name(zone, "CH") for zone, _, _ in places["CH"]}
    for n in range(20):
        geo = _session(_network(n), locale="de-CH")
        assert geo.timezone in swiss and geo.locale == _from_tag("de-CH")


@pytest.mark.parametrize("zone, country", [("Europe/Rome", "IT"), ("Asia/Tokyo", "JP"), ("America/Chicago", "US")])
def test_a_zone_the_caller_gives_keeps_its_say_and_the_language_and_position_follow_it(monkeypatch, zone, country):
    """Known-bad: the language or the position of the record next to the zone the caller gave."""
    _says(monkeypatch, TROLL)
    geo = _session(ONE, timezone=zone)
    point = next((latitude, longitude) for name, latitude, longitude in _zone_places()[country] if name == zone)
    assert (geo.timezone, geo.locale) == (zone, _from_country(country, ONE))
    assert _position(geo) == _position(position_to_declare(SEED, *point))


def test_a_zone_of_no_country_given_for_a_hidden_exit_speaks_en_us_and_has_no_position(monkeypatch):
    """Known-bad: the position of the record next to a zone that is nowhere."""
    _says(monkeypatch, TROLL)
    geo = _session(ONE, timezone="UTC")
    assert (geo.timezone, geo.locale, geo.latitude, geo.longitude) == ("Etc/UTC", _from_tag("en-US"), None, None)


@pytest.mark.parametrize("offset, country, zone", [
    ("Etc/GMT-5", "IO", "Indian/Chagos"),
    ("Etc/GMT-4", "TF", "Indian/Kerguelen"),
    ("Etc/GMT+10", "KI", "Pacific/Kiritimati"),
    ("Etc/GMT+5", "KY", "America/Cayman"),
])
def test_a_fixed_offset_in_a_country_with_zones_is_the_zone_of_that_country(monkeypatch, offset, country, zone):
    """Known-bad: the Windows zone of the offset declared, which gave the British Indian Ocean Territory Asia/Tashkent."""
    _says(monkeypatch, _record(country, offset))
    assert (_geo.ip_to_timezone("198.51.100.4", "x.mmdb"), _geo.ip_to_country("198.51.100.4", "x.mmdb")) == (zone, country)


@pytest.mark.parametrize("country, zone, hidden", [
    ("AQ", "Antarctica/Troll", True), ("HM", "Etc/GMT-5", True), ("BV", "Etc/GMT", True),
    ("AQ", "Antarctica/McMurdo", False), ("AQ", "Australia/Perth", False), ("IO", "Etc/GMT-5", False),
    ("TF", "Etc/GMT-4", False), ("KI", "Etc/GMT+10", False), ("AS", "Etc/GMT+11", False), ("GS", "Etc/GMT+2", False),
    ("PF", "Etc/GMT+9", False), ("TV", "Etc/GMT-12", False), ("UM", "Etc/GMT+11", False), ("KY", "Etc/GMT+5", False),
])
def test_only_a_record_that_says_no_place_loses_its_point(monkeypatch, country, zone, hidden):
    """Known-bad: an inhabited place moved to another country, or an empty record kept."""
    _says(monkeypatch, _record(country, zone))
    assert (_geo.ip_to_coordinates("198.51.100.4", "x.mmdb") != (1.0, 2.0)) is hidden


def test_of_the_zones_of_zone_tab_only_troll_hides_the_place():
    """Known-bad: a zone of a country that an exit would no longer keep."""
    from invisible_core._exit_place import hides_the_place

    assert [(country, zone) for country, zones in _zone_places().items() for zone, _, _ in zones
            if hides_the_place(zone, country)] == [("AQ", "Antarctica/Troll")]


def test_an_exit_that_says_its_place_keeps_it(monkeypatch):
    """Known-bad: the zone, the language or the position of a normal exit changed."""
    _says(monkeypatch, _record("IT", "Europe/Rome", 45.46, 9.19))
    geo = _session("203.0.113.7")
    assert (geo.timezone, geo.locale) == ("Europe/Rome", _from_country("IT", "203.0.113.7"))
    assert _position(geo) == _position(position_to_declare(SEED, 45.46, 9.19))


def test_the_script_of_the_table_refuses_a_window_with_a_day_missing_or_thin():
    """Known-bad: a table written from days the collection lost, which gives some countries too few page loads."""
    script = _script("scripts/tables/hidden_location.py")
    days = {"2026-01-%02d" % n: 100 for n in range(1, 11)}
    source = {"_meta": {"loads": {"first": "2026-01-01", "last": "2026-01-10"}}, "daily_loads": days}
    script.check_window(source)
    script.check_window({**source, "daily_loads": {**days, "2026-01-07": 50}})
    with pytest.raises(ValueError, match="have no loads, the first 2026-01-04"):
        script.check_window({**source, "daily_loads": {day: n for day, n in days.items() if day != "2026-01-04"}})
    with pytest.raises(ValueError, match="under half of the median day's loads, the first 2026-01-07"):
        script.check_window({**source, "daily_loads": {**days, "2026-01-07": 49}})
