"""The zone a retail Firefox shows on a Windows PC of a country, against the name the core declares for it.

    python scripts/retail/zone_names_on_windows.py --install DIR --out DIR [--part i/N]

For each case it sets the time zone (``tzutil``) and the region (``Set-WinHomeLocation``) of the machine to the ones the
core's name belongs to, starts the official build plain (scripts/retail/run_retail_capture.py) and reads the zone from a
page. SpiderMonkey shows the current name of a former one (``Asia/Saigon`` as ``Asia/Ho_Chi_Minh``), so the page is
compared with the current name of the declared one. It changes the machine it runs on: a GitHub runner only.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_retail_capture  # noqa: E402

from invisible_core import _zone_name  # noqa: E402
from invisible_core._windows_zones import WINDOWS_ZONES  # noqa: E402

PAGE = Path(__file__).resolve().parents[2] / "captures" / "pages" / "zone-name.html"
#: (zone of the GeoIP database, country, GeoID of the country). The ten changes of name that concern the most
#: addresses (invisible_Geolocation, geoip-country-vs-zone), then two names Windows keeps in their former form.
CASES = (
    ("America/Detroit", "US", 244),
    ("Australia/Melbourne", "AU", 12),
    ("Asia/Bangkok", "VN", 251),
    ("America/Monterrey", "MX", 166),
    ("Asia/Almaty", "KZ", 137),
    ("America/Argentina/Cordoba", "AR", 11),
    ("America/Boise", "US", 244),
    ("America/Kentucky/Louisville", "US", 244),
    ("America/Moncton", "CA", 39),
    ("America/Recife", "BR", 32),
    ("Asia/Kolkata", "IN", 113),
    ("Europe/Kyiv", "UA", 241),
)


def share(part: str) -> list[tuple[int, tuple]]:
    """The cases of part ``i/N``, each with its index in CASES: every N-th case from the i-th, so the N parts hold every case once."""
    number, of = (int(x) for x in part.split("/"))
    if not 1 <= number <= of <= len(CASES):
        raise SystemExit(f"no part {part} of {len(CASES)} cases")
    return list(enumerate(CASES))[number - 1::of]


def windows_zone_of(name: str, country: str) -> str:
    """The Windows time zone a PC of ``country`` is in when its first name is ``name``."""
    for windows, entries in WINDOWS_ZONES.items():
        if country in entries and entries[country][0] == name:
            return windows
    for windows, entries in WINDOWS_ZONES.items():
        if entries["001"][0] == name:
            return windows
    raise SystemExit(f"no Windows time zone of {country} is named {name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--part", default="1/1", help="i/N: run one share of the cases")
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("this changes the time zone and the region of the machine: a GitHub runner only")
    wrong = []
    for index, (zone, country, geoid) in share(args.part):
        declared = _zone_name.windows_zone_name(zone, country)
        windows = windows_zone_of(declared, country)
        subprocess.run(["tzutil", "/s", windows], check=True, timeout=60)
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", f"Set-WinHomeLocation -GeoId {geoid}"],
                       check=True, timeout=120)
        out = args.out / f"{index:02d}-{country}"
        summary = run_retail_capture.run(args.install.resolve(), out, ["1"], 120.0, page=PAGE)
        if not run_retail_capture.succeeded(summary):
            sys.exit(f"{zone} {country}: no reading, {summary}")
        read = json.loads((out / "dpr1.json").read_text(encoding="utf-8"))
        expected = _zone_name._canonical(declared)
        print(f"{zone} {country}: declared {declared}, Windows '{windows}', expected {expected}, page {read}")
        if read["intl"] != expected or read["temporal"] not in (None, expected):
            wrong.append((zone, country, declared, expected, read))
    for case in wrong:
        print("WRONG", case)
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
