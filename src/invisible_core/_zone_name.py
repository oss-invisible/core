"""The zone name a Windows PC of a country shows for a zone of the database.

A retail Firefox on Windows takes the Windows time zone and the region of the system and names it from ICU's ``windowsZones``
(``intl/icu/source/common/wintz.cpp``): the first name of the entry of the region, else the entry ``001``. So a PC of Michigan shows
``America/New_York``, never ``America/Detroit``, and one of Vietnam ``Asia/Saigon`` (which SpiderMonkey then shows as
``Asia/Ho_Chi_Minh``, as it does in retail). The core declares that name for the pair (Windows zone of the record's zone, country):

1. the Windows zone that holds the record's zone and has an entry for the country;
2. else the only Windows zone of the country with the same offsets all year;
3. else the ``001`` entry of the Windows zone of the record's zone.

A zone no Windows entry holds, with no such country zone, keeps its name; :func:`exit_zone_name` gives ``Etc/UTC`` for it,
and an exit whose record says such a zone takes the place its network picks (:mod:`invisible_core._exit_place`).

A zone the CALLER gives (:func:`given_zone`) is declared only under a name windowsZones writes: that name, or another name of the database
for the same zone. Any other zone is refused.

The names of the database (which exist, the current name of a former one, the country of each) and those Windows shows
come from the generated ``_zone_spellings.py``, written from the tz database pinned in ``scripts/tables/sources/``, and are not read
from the database of the machine at a launch. What zone a name stands for is what ICU says there (``timezoneTypes.txt``), never a link of
the database: the database has merged ``America/Coral_Harbour`` (Atikokan) into ``America/Panama``."""

from __future__ import annotations

import datetime
import functools
import importlib.resources
from typing import Optional
from zoneinfo import ZoneInfo, available_timezones

from ._windows_zones import WINDOWS_ZONES
from ._zone_spellings import COUNTRY, CURRENT_NAME, SHOWN_NAMES, ZONE_NAMES


def _canonical(name: str) -> str:
    """``name``, or the name it is a former one of."""
    return CURRENT_NAME.get(name, name)


def _offsets(name: str, year: int) -> tuple:
    """The offsets of ``name`` through ``year`` as the ``tzdata`` package has them, never the system's zoneinfo: they choose a
    declared name. None for a zone the package does not have (newer than it is)."""
    data = importlib.resources.files("tzdata") / "zoneinfo" / name
    if not data.is_file():
        return ()
    with data.open("rb") as stream:
        zone = ZoneInfo.from_file(stream)
    days = (datetime.datetime(year, 1, 1, 12, tzinfo=zone) + datetime.timedelta(d) for d in range(365))
    return tuple(day.utcoffset() for day in days)


def windows_zone_name(zone: str, country: Optional[str]) -> str:
    """The name a Windows PC of ``country`` (ISO 3166, upper case) shows for ``zone``. With no country the one of the zone."""
    wanted = _canonical(zone)
    country = country or COUNTRY.get(wanted)
    holding = [w for w, entries in WINDOWS_ZONES.items()
               if any(_canonical(n) == wanted for names in entries.values() for n in names)]
    for windows in holding:
        if country in WINDOWS_ZONES[windows]:
            return WINDOWS_ZONES[windows][country][0]
    year = datetime.date.today().year
    offsets = functools.partial(_offsets, year=year)
    same = [w for w, entries in WINDOWS_ZONES.items() if country in entries and offsets(entries[country][0]) == offsets(zone)]
    if len(same) == 1:
        return WINDOWS_ZONES[same[0]][country][0]
    return WINDOWS_ZONES[holding[0]]["001"][0] if holding else zone


def exit_zone_name(zone: str, country: Optional[str]) -> str:
    """The zone declared for an exit whose record says ``zone``: :func:`windows_zone_name`, and ``Etc/UTC`` where no Windows PC has a
    name for it (``Antarctica/Troll``). A launch with ``timezone="auto"`` never fails for the name."""
    name = windows_zone_name(zone, country)
    return name if name in SHOWN_NAMES else "Etc/UTC"


def _opens(zone: str) -> bool:
    """Whether ``zone`` is a zone of the database of this machine: for a name the table does not have (a newer database)."""
    try:
        ZoneInfo(zone)
    except (KeyError, ValueError, OSError):
        return False
    # ZoneInfo also opens what is no name of the database (another case of one on a file system that ignores it)
    return zone in available_timezones()


def given_zone(zone: str) -> str:
    """The name declared for a zone the caller gives; ``ValueError`` for one no Windows PC shows, with the name to give instead.
    What is not a zone of the database (``"auto"``, a misspelling) comes back as it is, for the caller's own check."""
    if zone not in ZONE_NAMES and not _opens(zone):
        return zone
    if zone in SHOWN_NAMES:
        return zone
    for shown in sorted(SHOWN_NAMES):
        if _canonical(shown) == _canonical(zone):
            return shown
    instead = windows_zone_name(zone, None)
    raise ValueError("no Windows PC shows the timezone %r: %s"
                     % (zone, "use %r" % instead if instead in SHOWN_NAMES else "no Windows PC has a name for it, use another zone"))
