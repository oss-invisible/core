"""A launch writes none of the state a stock browser keeps in its profile, and none of the prefs that stand for it.

A new profile of ours is a profile at its first second. The state a stock browser writes into it by itself (the enrolment store of
its experiments, the databases and timestamps of its services, the telemetry folder, the identifiers and the region it decides
once) is the browser's to make or not make; the core writes none of it: not as a file, and not as a pref of ``user.js`` or
``prefs.js``. This is the guard of that rule, from the outside, on both launches of the core: the launch plan
(``build_launch_plan``) and the Juggler launch (``instance.launch``, with the connection replaced by a stop, so no browser runs).
The profile folder is read after the core has prepared it: no ``ExperimentStoreData.json``, no ``*.sqlite``, no ``times.json``,
no ``datareporting/``, and no pref in the families below.

It uses only what the old code also has (the two launches, the seams of the exit, the files of the profile), so a launch that does
write such state fails by an assertion that names the file or the pref, never by an import.
"""
from __future__ import annotations

import json
import re

import pytest

from _exit_support import fake_measure_exit
from invisible_core import _fpforge, _geo, build_launch_plan, prefs

pytestmark = pytest.mark.unit

#: The names of the prefs that stand for state a browser stores by itself: an exact name, or a prefix ending in "*".
FORBIDDEN_PREFS = (
    "nimbus.*",
    "toolkit.profiles.storeID",
    "browser.search.region",
    "doh-rollout.home-region",
    "browser.region.update.updated",
    "doh-rollout.doneFirstRun",
    "app.normandy.user_id",
    "toolkit.telemetry.cached*",
    "datareporting.dau.cached*",
)
FORBIDDEN_FILES = ("ExperimentStoreData.json", "times.json")
EXIT = "203.0.113.7"


class _Stop(Exception):
    """Raised where the browser would be started."""


def _stop(*args, **kwargs):
    raise _Stop


def _forbidden(name):
    return any(name.startswith(p[:-1]) if p.endswith("*") else name == p for p in FORBIDDEN_PREFS)


def _what_the_profile_holds(profile):
    """The state the folder holds that a launch must not have written, as a list of readable lines (empty: none)."""
    found = []
    for path in sorted(profile.rglob("*")):
        rel = path.relative_to(profile).as_posix()
        if path.is_file() and (path.name in FORBIDDEN_FILES or ".sqlite" in path.name):
            found.append("file %s" % rel)
        if path.is_dir() and path.name == "datareporting":
            found.append("folder %s/" % rel)
    for js in ("user.js", "prefs.js"):
        if not (profile / js).is_file():
            continue
        for line in (profile / js).read_text(encoding="utf-8").splitlines():
            m = re.match(r'(?:user_)?pref\(("(?:[^"\\]|\\.)*"),', line)
            if m and _forbidden(json.loads(m.group(1))):
                found.append("pref %s in %s" % (json.loads(m.group(1)), js))
    return found


def _assert_no_state(profile):
    found = _what_the_profile_holds(profile)
    assert not found, "a launch wrote state of the profile: " + "; ".join(found)


def _the_exit_is_in_italy(monkeypatch):
    """An exit the (faked) database places in Italy: a launch that writes the region of its exit has one to write."""
    monkeypatch.setattr(_geo, "measure_exit", fake_measure_exit(EXIT))
    # The country is read through one of two seams, by version of the core: `ip_to_country`, or the record of the database it
    # reads (`_geo_record`); both are replaced, so that the exit has a country whichever way the launch asks for it.
    monkeypatch.setattr(_geo, "ip_to_country", lambda ip, mmdb: "IT")
    monkeypatch.setattr(_geo, "_geo_record", lambda ip, mmdb: {"country": {"iso_code": "IT"}})
    monkeypatch.setattr(_geo, "ip_to_timezone", lambda ip, mmdb: "Europe/Rome")
    monkeypatch.setattr(_geo, "ip_to_coordinates", lambda ip, mmdb: (45.0, 9.0))


def test_the_launch_plan_into_a_new_profile_writes_no_state(monkeypatch, tmp_path):
    _the_exit_is_in_italy(monkeypatch)
    profile = tmp_path / "plan"
    build_launch_plan(777, profile_dir=profile, binary_path="firefox", timezone="auto", locale="en-US")
    assert (profile / "user.js").is_file(), "the launch plan wrote no user.js: the guard read nothing"
    _assert_no_state(profile)


def test_the_juggler_launch_into_a_new_profile_writes_no_state(monkeypatch, tmp_path):
    from invisible_core.juggler import instance

    _the_exit_is_in_italy(monkeypatch)
    monkeypatch.setattr(instance.connection, "launch", _stop)
    geo = _geo.prepare_session_geo("auto", None, "en-US", seed=777)
    composed = prefs.compose_session_prefs(_fpforge.generate_profile(seed=777), locale=geo.locale, timezone=geo.timezone).prefs
    profile = tmp_path / "juggler"
    with pytest.raises(_Stop):
        instance.launch("firefox", prefs=dict(composed), profile_dir=str(profile))
    assert (profile / "user.js").is_file(), "the Juggler launch wrote no user.js: the guard read nothing"
    _assert_no_state(profile)


def test_the_guard_sees_what_it_looks_for(tmp_path):
    """The reader finds each kind of state it forbids, so a quiet profile is not quiet because the reader is blind."""
    (tmp_path / "datareporting").mkdir()
    (tmp_path / "ExperimentStoreData.json").write_text("{}", encoding="utf-8")
    (tmp_path / "times.json").write_text("{}", encoding="utf-8")
    (tmp_path / "storage").mkdir()
    (tmp_path / "storage" / "x.sqlite").write_bytes(b"")
    lines = ['user_pref("%s", 1);' % n.replace("*", "x") for n in FORBIDDEN_PREFS] + ['user_pref("a.b", 1);']
    (tmp_path / "user.js").write_text("\n".join(lines) + "\n", encoding="utf-8")
    found = _what_the_profile_holds(tmp_path)
    assert len(found) == 4 + len(FORBIDDEN_PREFS), found
    assert not any("a.b" in line for line in found)
