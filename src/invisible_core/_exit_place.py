"""Where a session is when the record of its exit does not say: an exit that hides its place.

The geo database answers some exits with no place. A zone no Windows PC shows (``Antarctica/Troll``), or a fixed offset
(``Etc/GMT-5``) for a country with no zone of its own, was declared as ``Etc/UTC`` or as a zone of another part of the
world, with the language and the position of the record: a machine that does not exist. Such a session takes the place
the NETWORK of its exit picks, as the language build is picked: the place is a fact of the exit, the same network gives
the same place, and the persona seed has no say:

* the country, by the Windows page loads of Firefox per country, and the zone of a country with several, by the
  addresses the geo database gives each (``data/exit/hidden_location.json``, written by
  ``scripts/tables/hidden_location.py`` from a 1% sample of the loads);
* the language and the accept-languages of that country, and the point zone.tab writes for the zone.

What the caller says wins: a timezone given gives the place its country and its point (no point and en-US for a zone
of no country), and a language given with a region the table has gives the country, the network picking the zone.

A fixed offset in a country that has zones is not hidden: it is the zone of that country with that offset
(:func:`zone_of_record`).
"""
from __future__ import annotations

import datetime
import hashlib
from typing import Mapping, NamedTuple, Optional, Tuple

from . import data
from ._exit import network_identity
from ._locale import _zone_country
from ._zone_name import _canonical, _offsets, exit_zone_name
from ._zone_spellings import ZONE_NAMES

#: ``zones``: the zones of zone.tab of every country, with their points. ``network``: per country its page loads and the
#: weight of each of its zones.
_TABLE = data.read("hidden_location", data.EXIT)

#: What the draws of this module are keyed with, so they are independent of the draw of the language build, which
#: hashes the network identity alone.
_LABEL = "hidden-location:"


class Place(NamedTuple):
    """The place of a session whose exit hides it. ``country`` is None, and ``point`` too, for a timezone the caller gave
    that is in no country."""

    country: Optional[str]
    timezone: str
    point: Optional[Tuple[float, float]]


def _clock(zone: str, year: int) -> tuple:
    """The times of day the clock of ``zone`` shows through ``year``: its offsets, modulo a day."""
    return tuple(offset % datetime.timedelta(days=1) for offset in _offsets(zone, year))


def zone_of_record(zone: str, country: Optional[str]) -> str:
    """``zone``; for a fixed offset (``Etc/...``) in a country that has zones, the zone of zone.tab it stands for: the
    only one of the country, else the one whose clock shows the same time all year, else ``zone`` as it is."""
    if not zone.startswith("Etc/"):
        return zone
    zones = [name for name, _, _ in _TABLE["zones"].get(country or "", ())]
    if len(zones) == 1:
        return zones[0]
    year = datetime.date.today().year
    return next((name for name in zones if _clock(name, year) == _clock(zone, year)), zone)


def declared_zone(zone: str, country: Optional[str]) -> str:
    """The name declared for the record of an exit that does not hide its place."""
    return exit_zone_name(zone_of_record(zone, country), country)


def hides_the_place(zone: str, country: Optional[str]) -> bool:
    """Whether a record with this zone and country says no place: a fixed offset for a country with no zone, or a zone no
    Windows PC has a name for. A zone newer than the tables of this core is not known to be either."""
    if zone.startswith("Etc/") and not _TABLE["zones"].get(country or ""):
        return True
    stands_for = zone_of_record(zone, country)
    return stands_for in ZONE_NAMES and exit_zone_name(stands_for, country) == "Etc/UTC"


def _draw(weights: Mapping[str, int], random_bytes: bytes) -> str:
    """One name of ``weights``, in its share, from 8 bytes: integers only, the same on every Python."""
    point = int.from_bytes(random_bytes, "big") * sum(weights.values()) >> 64
    for name, weight in weights.items():
        point -= weight
        if point < 0:
            return name
    raise AssertionError("unreachable: the point is below the sum of the weights")


def _point(country: Optional[str], zone: str) -> Optional[Tuple[float, float]]:
    wanted = _canonical(zone)
    return next(((latitude, longitude) for name, latitude, longitude in _TABLE["zones"].get(country or "", ())
                 if name == wanted), None)


def hidden_place(address: str, *, zone: Optional[str] = None, region: Optional[str] = None) -> Place:
    """The place of a session whose exit at ``address`` hides it. ``zone`` is the timezone the caller gave (declared
    name), ``region`` the region of the language the caller gave."""
    if zone:
        country = _zone_country(zone)
        return Place(country, zone, _point(country, zone))
    network = _TABLE["network"]
    digest = hashlib.sha256((_LABEL + network_identity(address)).encode("ascii")).digest()
    if region not in network:
        region = _draw({country: entry["loads"] for country, entry in network.items()}, digest[:8])
    chosen = _draw(network[region]["zones"], digest[8:16])
    return Place(region, exit_zone_name(chosen, region), _point(region, chosen))
