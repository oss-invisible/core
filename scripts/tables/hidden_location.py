"""The table of the place of a session whose exit hides where it is.

    python scripts/tables/hidden_location.py fetch <first> <last> --mmdb <file> --release <tag> [--from <file>]
    python scripts/tables/hidden_location.py                                                        write the table

The geo database answers some exits with no place: a zone no Windows PC shows, or a fixed offset for a country with
no zone of its own. Such a session takes the place the network of its exit picks (`_exit_place.py`) from this table:

  * the country, by the page loads of Firefox release on Windows per country in Mozilla's public
    telemetry_derived.ssl_ratios over the days <first>..<last>, among the countries the language table covers;
  * the zone of a country with several, by the IPv4 addresses the geo database gives each zone of zone.tab there;
  * the point, the one zone.tab writes for the zone.

`fetch` writes sources/hidden-location.json: the figures, with the sha256 of the whole telemetry file and of the
database. The table is written from that file, the pinned zone.tab and the countries of the language table. A window
with a day missing, or with a day whose loads are under half of the median day, is refused.
"""
from __future__ import annotations

import collections
import datetime
import hashlib
import importlib.util
import json
import re
import statistics
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "data" / "exit"
EXTRACT = Path(__file__).resolve().parent / "sources" / "hidden-location.json"
SCRIPT = "scripts/tables/hidden_location.py"
URL = ("https://public-data.telemetry.mozilla.org/api/v1/tables/telemetry_derived/ssl_ratios/v1/files/"
       "000000000000.json")
NOTE = ("the page loads are a 1% sample (sample_id 42, release channel), and the collection fell after mid September "
        "2026: a later window can be too thin, and the script refuses one with a day under half of the median day")
SOURCE_TEXT = ("the page loads of Firefox release on Windows per country (Mozilla public telemetry, "
               "telemetry_derived.ssl_ratios) and the IPv4 addresses per zone of the geo database, kept in "
               "sources/hidden-location.json; the zones of a country and their points are those of zone.tab")
_ROW = re.compile(rb"\{[^{}]*\}")
#: A point of zone.tab, ISO 6709: +-DDMM+-DDDMM or +-DDMMSS+-DDDMMSS.
_POINT = re.compile(r"([+-])(\d{2})(\d{2})(\d{2})?([+-])(\d{3})(\d{2})(\d{2})?")


def _sha256(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rows(path):
    """The rows of the telemetry file, one at a time: a flat JSON object each, of a file of hundreds of MB."""
    with open(path, "rb") as stream:
        tail = b""
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            buffer, end = tail + chunk, 0
            for found in _ROW.finditer(buffer):
                end = found.end()
                yield json.loads(found.group())
            tail = buffer[end:]


def check_window(source: dict) -> None:
    """Every day of the window has its loads, and none is under half of the median day."""
    meta, daily = source["_meta"]["loads"], source["daily_loads"]
    first, last = (datetime.date.fromisoformat(meta[edge]) for edge in ("first", "last"))
    days = [(first + datetime.timedelta(n)).isoformat() for n in range((last - first).days + 1)]
    missing = [day for day in days if not daily.get(day)]
    if missing:
        raise ValueError(f"{len(missing)} days of the window have no loads, the first {missing[0]}")
    median = statistics.median(daily[day] for day in days)
    thin = [day for day in days if daily[day] * 2 < median]
    if thin:
        raise ValueError(f"{len(thin)} days of the window have under half of the median day's loads, "
                         f"the first {thin[0]}")


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def fetch(first: str, last: str, mmdb: str, release: str, path: str = "") -> None:
    """Keep the figures of the window and of the database (the telemetry file downloaded, or read from `path`)."""
    import maxminddb

    with tempfile.TemporaryDirectory() as folder:
        if not path:
            path = str(Path(folder) / "ssl_ratios.json")
            urllib.request.urlretrieve(URL, path)
        daily, loads = collections.Counter(), collections.Counter()
        for row in _rows(path):
            if row.get("os") != "Windows_NT" or not first <= row["submission_date"] <= last:
                continue
            count = int(row.get("ssl_loads") or 0) + int(row.get("non_ssl_loads") or 0)
            daily[row["submission_date"]] += count
            if row.get("country"):
                loads[row["country"]] += count
        telemetry = {"url": URL, "sha256": _sha256(path), "bytes": Path(path).stat().st_size, "os": "Windows_NT",
                     "first": first, "last": last}

    addresses: dict = {}
    with maxminddb.open_database(mmdb, mode=maxminddb.MODE_MMAP) as reader:
        built = reader.metadata().build_epoch
        for network, record in reader:
            # the IPv4 networks only: the aliases the database keeps of them are IPv6 networks
            if network.version != 4:
                continue
            country = ((record.get("country") or {}).get("iso_code") or "").upper()
            zone = (record.get("location") or {}).get("time_zone")
            if country and zone:
                addresses.setdefault(country, collections.Counter())[zone] += network.num_addresses

    kept = {"_meta": {"loads": telemetry,
                      "geoip": {"release": release, "sha256": _sha256(mmdb), "build_epoch": built},
                      "note": NOTE},
            "daily_loads": dict(sorted(daily.items())), "loads": dict(sorted(loads.items())),
            "addresses": {country: dict(sorted(zones.items())) for country, zones in sorted(addresses.items())}}
    check_window(kept)
    _write_json(EXTRACT, kept)


def _zone_tab_generator():
    """gen_windows_zones.py of this checkout: it holds the pin of zone.tab and reads it."""
    spec = importlib.util.spec_from_file_location("_tables_zone_tab", ROOT / "scripts" / "gen_windows_zones.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _degrees(sign: str, degrees: str, minutes: str, seconds) -> float:
    value = round(int(degrees) + (int(minutes) * 60 + int(seconds or 0)) / 3600, 4)
    return -value if sign == "-" else value


def zone_places(tab: str) -> dict:
    """``{country: [[zone, latitude, longitude], ...]}`` of zone.tab, the zones in its order."""
    places: dict = {}
    for line in tab.splitlines():
        if not line or line.startswith("#"):
            continue
        country, point, zone = line.split("\t")[:3]
        found = _POINT.fullmatch(point).groups()
        places.setdefault(country, []).append([zone, _degrees(*found[:4]), _degrees(*found[4:])])
    return {country: places[country] for country in sorted(places)}


def table() -> dict:
    from invisible_core._locale import _COUNTRY_FIREFOX_BUILDS
    from invisible_core._zone_spellings import CURRENT_NAME

    raw = EXTRACT.read_bytes()
    source = json.loads(raw)
    check_window(source)
    generator = _zone_tab_generator()
    places = zone_places(generator.pinned("zone.tab", generator.ZONE_TAB_PIN).decode("utf-8"))

    network = {}
    for country in sorted(_COUNTRY_FIREFOX_BUILDS):
        loads = source["loads"].get(country, 0)
        if not loads or country not in places:
            continue
        weights = dict.fromkeys((zone for zone, _, _ in places[country]), 0)
        if len(weights) == 1:
            weights = dict.fromkeys(weights, 1)
        else:
            for zone, count in source["addresses"].get(country, {}).items():
                name = CURRENT_NAME.get(zone, zone)
                if name in weights:
                    weights[name] += count
            if not any(weights.values()):
                raise ValueError(f"the database gives no address to any zone of {country}")
        network[country] = {"loads": loads,
                            "zones": {zone: weight for zone, weight in sorted(weights.items()) if weight}}

    return {"_meta": {"source": SOURCE_TEXT, "note": NOTE, "sha256": hashlib.sha256(raw).hexdigest(),
                      "zone_tab_sha256": generator.ZONE_TAB_PIN, "script": SCRIPT},
            "zones": places, "network": network}


def write(out: Path = DATA) -> None:
    _write_json(out / "hidden_location.json", table())


def main(args: list) -> None:
    if args[:1] == ["fetch"] and len(args) in (7, 9):
        options = dict(zip(args[3::2], args[4::2]))
        if set(options) - {"--mmdb", "--release", "--from"} or not {"--mmdb", "--release"} <= set(options):
            sys.exit(__doc__)
        fetch(args[1], args[2], options["--mmdb"], options["--release"], options.get("--from", ""))
    elif not args:
        write()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))
    main(sys.argv[1:])
