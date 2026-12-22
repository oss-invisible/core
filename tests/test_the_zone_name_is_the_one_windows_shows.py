"""The zone a session declares is the name a retail Firefox on Windows gives it: the first name of the entry of ICU's
``windowsZones`` for the Windows zone and the region (``common/wintz.cpp``), never a name no Windows PC shows."""
from __future__ import annotations

import importlib.resources
import importlib.util
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from invisible_core import _windows_zones
from invisible_core._zone_name import windows_zone_name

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
