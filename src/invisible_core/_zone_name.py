"""The zone name a Windows PC of a country shows for a zone of the database.

A retail Firefox on Windows takes the Windows time zone and the region of the system and names it from ICU's ``windowsZones``
(``intl/icu/source/common/wintz.cpp``): the first name of the entry of the region, else the entry ``001``. So a PC of Michigan shows
``America/New_York``, never ``America/Detroit``, and one of Vietnam ``Asia/Saigon`` (which SpiderMonkey then shows as
``Asia/Ho_Chi_Minh``, as it does in retail). The core declares that name for the pair (Windows zone of the record's zone, country):

1. the Windows zone that holds the record's zone and has an entry for the country;
2. else the only Windows zone of the country with the same offsets all year;
3. else the ``001`` entry of the Windows zone of the record's zone.

A zone no Windows entry holds, with no such country zone, keeps its name; an exit in such a zone declares ``Etc/UTC``
(:func:`exit_zone_name`).

A zone the CALLER gives (:func:`given_zone`) is declared only under a name windowsZones writes: that name, or another name of the database
for the same zone. Any other zone is refused."""

from __future__ import annotations

import datetime
import functools
import importlib.resources
from typing import Optional
from zoneinfo import ZoneInfo, available_timezones

from ._windows_zones import WINDOWS_ZONES


@functools.cache
def _links() -> "dict[str, str]":
    """The former names of the database: ``{link: target}`` (``tzdata.zi``, the file ``zoneinfo`` reads)."""
    text = (importlib.resources.files("tzdata") / "zoneinfo" / "tzdata.zi").read_text(encoding="utf-8")
    return {p[2]: p[1] for p in (line.split() for line in text.splitlines()) if len(p) == 3 and p[0] == "L"}


@functools.cache
def _zone_tab() -> "dict[str, str]":
    """``{name: country}`` of the current names of the database (``zone.tab``)."""
    text = (importlib.resources.files("tzdata") / "zoneinfo" / "zone.tab").read_text(encoding="utf-8")
    rows = (line.split("\t") for line in text.splitlines() if line and not line.startswith("#"))
    return {row[2]: row[0] for row in rows}


def _canonical(name: str, links: "dict[str, str]", current: "dict[str, str]") -> str:
    """``name``, or the name it is a former one of. A name of ``zone.tab`` is current even where the database links it."""
    seen = set()
    while name not in current and name in links and name not in seen:
        seen.add(name)
        name = links[name]
    return name


def _offsets(name: str, year: int) -> tuple:
    zone = ZoneInfo(name)
    days = (datetime.datetime(year, 1, 1, 12, tzinfo=zone) + datetime.timedelta(d) for d in range(365))
    return tuple(day.utcoffset() for day in days)


def windows_zone_name(zone: str, country: Optional[str]) -> str:
    """The name a Windows PC of ``country`` (ISO 3166, upper case) shows for ``zone``. With no country the one of the zone."""
    links, current = _links(), _zone_tab()
    wanted = _canonical(zone, links, current)
    country = country or current.get(wanted)
    holding = [w for w, entries in WINDOWS_ZONES.items()
               if any(_canonical(n, links, current) == wanted for names in entries.values() for n in names)]
    for windows in holding:
        if country in WINDOWS_ZONES[windows]:
            return WINDOWS_ZONES[windows][country][0]
    year = datetime.date.today().year
    offsets = functools.partial(_offsets, year=year)
    same = [w for w, entries in WINDOWS_ZONES.items() if country in entries and offsets(entries[country][0]) == offsets(zone)]
    if len(same) == 1:
        return WINDOWS_ZONES[same[0]][country][0]
    return WINDOWS_ZONES[holding[0]]["001"][0] if holding else zone


@functools.cache
def _spellings() -> "tuple[frozenset, dict[str, str]]":
    """The names a Windows PC shows (the first of each entry), and ``{another name of the database: the one of them it is}``."""
    links, current = _links(), _zone_tab()
    shown = frozenset(names[0] for entries in WINDOWS_ZONES.values() for names in entries.values())
    of_zone = {_canonical(name, links, current): name for name in sorted(shown)}
    of_zone.update((name, name) for name in shown if name in of_zone)
    others = {}
    for name in available_timezones() - shown:
        spelled = of_zone.get(_canonical(name, links, current))
        if spelled:
            others[name] = spelled
    return shown, others


def exit_zone_name(zone: str, country: Optional[str]) -> str:
    """The zone declared for an exit whose record says ``zone``: :func:`windows_zone_name`, and ``Etc/UTC`` where no Windows PC has a
    name for it (``Antarctica/Troll``). A launch with ``timezone="auto"`` never fails for the name."""
    name = windows_zone_name(zone, country)
    return name if name in _spellings()[0] else "Etc/UTC"


def given_zone(zone: str) -> str:
    """The name declared for a zone the caller gives; ``ValueError`` for one no Windows PC shows, with the name to give instead.
    What is not a zone of the database (``"auto"``, a misspelling) comes back as it is, for the caller's own check."""
    if zone not in available_timezones():
        return zone
    shown, others = _spellings()
    if zone in shown:
        return zone
    if zone in others:
        return others[zone]
    instead = windows_zone_name(zone, None)
    raise ValueError("no Windows PC shows the timezone %r: %s"
                     % (zone, "use %r" % instead if instead in shown else "no Windows PC has a name for it, use another zone"))
