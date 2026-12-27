"""The language "auto" refuses when the geoip database cannot be obtained or read, as the timezone does.

KNOWN-BAD: with ``locale="auto"`` and a known exit, `_egress_country` swallowed every failure of the database into the
en-US fallback (a warning on stderr, then `navigator.languages` and `Accept-Language` said en-US) while the timezone, from
the same database, refused with ``geoip_unavailable`` or ``geoip_unreadable``. A language declared without the database is
made up, and next to an exit that is not in the United States it is a value a page reads that no real Firefox there has.

What stays a fallback is the absence of an address (no exit seen) and an address the database has no country for: those
cases are in `test_geo_budget.py` and `test_geo.py`.
"""
import pytest

from _exit_support import an_exit
from invisible_core import _geo
from invisible_core._locale import decide_session_locale

pytestmark = pytest.mark.unit

IP = "203.0.113.7"
SOCKS = {"server": "socks5://gw.example:1080"}
PROXIES = pytest.mark.parametrize("proxy", [None, SOCKS], ids=["direct", "proxied"])


def _the_database_cannot_be_obtained(monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("the download failed")

    monkeypatch.setattr(_geo, "ensure_geoip_mmdb", refuse)


def _the_database_is_a_damaged_file(monkeypatch, tmp_path):
    damaged = tmp_path / "GeoLite2-City.mmdb"
    damaged.write_bytes(b"this is not a MaxMind database")
    monkeypatch.setattr(_geo, "ensure_geoip_mmdb", lambda *args, **kwargs: damaged)


def _said_the_remedy(error, kind, proxied):
    assert error.value.kind == kind
    assert _geo._remedy(kind, proxied) in str(error.value)


@PROXIES
def test_auto_without_the_database_refuses_and_declares_no_language(monkeypatch, capsys, proxy):
    _the_database_cannot_be_obtained(monkeypatch)

    with pytest.raises(_geo.GeoTimezoneError) as error:
        decide_session_locale("auto", egress_ip=IP, proxy=proxy)

    _said_the_remedy(error, "geoip_unavailable", proxy is not None)
    assert IP in str(error.value), "the message must say the exit was known"
    assert "falling back to en-US" not in capsys.readouterr().err, "a refusal declares no en-US"


@PROXIES
def test_auto_with_an_unreadable_database_refuses_and_declares_no_language(monkeypatch, tmp_path, capsys, proxy):
    _the_database_is_a_damaged_file(monkeypatch, tmp_path)

    with pytest.raises(_geo.GeoTimezoneError) as error:
        decide_session_locale("auto", egress_ip=IP, proxy=proxy)

    _said_the_remedy(error, "geoip_unreadable", False)
    assert "falling back to en-US" not in capsys.readouterr().err, "a refusal declares no en-US"


@PROXIES
def test_an_explicit_timezone_with_auto_language_refuses_without_the_database(monkeypatch, capsys, proxy):
    """The road a launch takes with ``timezone="Asia/Tokyo"`` and the default language: the exit is measured once, and the
    language is decided from it by the same decision."""
    _the_database_cannot_be_obtained(monkeypatch)

    with pytest.raises(_geo.GeoTimezoneError) as error:
        _geo.session_geo_of(an_exit(IP), "Asia/Tokyo", proxy, "auto")

    _said_the_remedy(error, "geoip_unavailable", proxy is not None)
    assert "falling back to en-US" not in capsys.readouterr().err


def test_an_explicit_language_needs_no_database(monkeypatch):
    """The language of an explicit tag needs no database, so a launch with it is not refused for its absence: the country of the
    exit, read for the regional format, is best-effort and the zone's country stands in for it."""
    _the_database_cannot_be_obtained(monkeypatch)

    assert _geo.session_geo_of(an_exit(IP), "Asia/Tokyo", None, "it-IT").locale.primary == "it-IT"
