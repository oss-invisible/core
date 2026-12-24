"""A context made with no zone, language or position of its own has the session's, and follows the persona file.

The file of the persona must work without the wrapper too: invisible-selenium and invisible-puppeteer drive this core's
``Browser``. Their first context writes the zone, the language and the position of the launch, which makes the three the
context's own (``persona_file.follows``), so a change of the file never reaches it. For them to leave the three unwritten,
a context with none of the three must be born with the session's: the zone and the language are declared by the launch's
prefs, the position only by the command this core sends a context.
"""
from __future__ import annotations

import tempfile

import pytest

from invisible_core.juggler import instance as module
from invisible_core.juggler.instance import launch
from invisible_core.juggler.keyboard import KEYBOARD_LAYOUT_PREF
from invisible_core.persona_file import PERSONA_PREF, persona_pref

from test_persona_file import ROME, SEED, _Conn, _edit, _prefs

pytestmark = pytest.mark.unit

_POSITION = "Browser.setGeolocationOverride"


@pytest.fixture
def running(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    conn = _Conn()
    monkeypatch.setattr(module.connection, "launch", lambda *a, **kw: conn)
    prefs = _prefs()
    prefs[KEYBOARD_LAYOUT_PREF] = "0410:00000410"
    prefs[PERSONA_PREF] = persona_pref(SEED, None, ROME._asdict())
    browser = launch("x", prefs=prefs, env={}, exit=None, seed=SEED)
    browser._persona_watcher.stop()          # the test looks by hand: no look of the thread between two lines
    conn.sent.clear()
    yield browser, conn
    browser.close()


def test_a_context_with_no_position_of_its_own_is_born_with_the_sessions_and_follows_the_file(running):
    browser, conn = running
    browser.default_context({})
    born = [params["geolocation"] for method, params in conn.sent if method == _POSITION]
    assert [(p["latitude"], p["longitude"]) for p in born] == [(ROME.latitude, ROME.longitude)], (
        "the context was born with no position of the session: %r" % [m for m, _ in conn.sent])
    conn.sent.clear()
    _edit(browser, location=ROME._replace(latitude=45.4642, longitude=9.19))
    moved = [params["geolocation"] for method, params in conn.sent if method == _POSITION]
    assert [(p["latitude"], p["longitude"]) for p in moved] == [(45.4642, 9.19)]
