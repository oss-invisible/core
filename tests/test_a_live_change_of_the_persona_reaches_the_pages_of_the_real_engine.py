r"""``Browser.applyPersonaLive`` against the real engine: what a change of the persona file sends is what a page reads afterwards.

Rule T90 (`.claude/rules/test.md`): every new surface of the binary has an e2e that calls it. The command is the one message that carries
the values of the persona that change while the browser runs (`persona_file.live_commands`): the time zone and the languages of the
contexts, and the prefs of a closed list (`persona_file.LIVE_PREFS`). `tests/test_every_juggler_entry_is_exercised_by_an_e2e.py` reads this
file for the call of `send("Browser.applyPersonaLive", ...)`.

WHAT THE REAL ENGINE IS ASKED, and a page is the one that answers (the reads are the page's own: `Intl`, `Date`, `navigator`):

* a message that names a context, its zone, its languages and a pref changes what the pages of THAT context read, and the pages of a
  context the message does not name read what they read before;
* a message with anything wrong in it is refused as a whole, with nothing written: a pref that is not on the closed list, a zone the
  engine does not open, a value out of the domain of its pref. The refusal comes with the engine's own text, and the valid parts of the same
  message (a zone, a language) have not reached the page either;
* the world of the caller (`page.evaluate`, where `evaluate_in_caller` runs) and the page's own world read the same zone and the same
  language after a message: the caller's sandbox is made once, at the birth of the frame, and a message that moved only the window's realm
  left the sandbox with the zone and the locale it was born with;
* a second launch on the profile of the browser that runs is refused by the lock the engine takes on its profile, before it writes a persona
  file that this browser would read as a person's edit and give to its pages.

Needs a firefox binary of the engine of the round, which knows the command: `INVPW_BINARY_PATH=<firefox>` (a binary that does not know it
answers every case with a protocol error, and that is the red of this file). No waits on a clock: the engine applies the message before it
answers, and the page is read after the answer.
"""
from __future__ import annotations

import json
import os
from urllib.parse import quote

import pytest

from invisible_core.juggler.connection import ProtocolError

pytestmark = [pytest.mark.e2e, pytest.mark.usefixtures("_the_key_of_the_tests")]

SEED = 20261221
#: The zone the message asks for, with the offset of the 15th of January 2026 (`Date.getTimezoneOffset`, in minutes) a page reads for it.
#: Neither has a change of the clock in January.
ZONES = {"Asia/Tokyo": -540, "America/Sao_Paulo": 180}
#: The language tag a page reads first, with the list the persona file carries for it.
LANGUAGES = {"de-DE": "de-DE, de, en-US, en", "fr-FR": "fr-FR, fr, en-US, en"}
#: The prefs of the closed list the cases write, and the values they ask for.
CORES = (6, 8)
CORES_PREF = "zoom.stealth.hw_concurrency"

READ = ("JSON.stringify({zone: Intl.DateTimeFormat().resolvedOptions().timeZone,"
        " offset: new Date(Date.UTC(2026, 0, 15, 12)).getTimezoneOffset(),"
        " language: navigator.language, languages: navigator.languages,"
        " cores: navigator.hardwareConcurrency})")


def _binary() -> str:
    path = os.environ.get("INVPW_BINARY_PATH", "")
    if not path or not os.path.isfile(path):
        pytest.skip("INVPW_BINARY_PATH names no firefox binary")
    return path


def _launch(profile_dir: str, timezone: str):
    """The real engine, launched the way the core launches it for a session with a seed (so the session has a persona file)."""
    from invisible_core import build_launch_env
    from invisible_core._fpforge import generate_profile
    from invisible_core.juggler.instance import launch
    from invisible_core.prefs import compose_session_prefs

    binary = _binary()
    prefs = dict(compose_session_prefs(generate_profile(seed=SEED), locale="en-US", timezone=timezone).prefs)
    return launch(binary, prefs=prefs, profile_dir=profile_dir, env=build_launch_env(prefs, exit_has_no_ipv4=False),
                  headless=True, seed=SEED, exit=None)


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    launched = _launch(str(tmp_path_factory.mktemp("persona_live") / "p"), "America/New_York")
    try:
        yield launched
    finally:
        launched.close()


class Pages:
    """Two contexts with a page each: the one a message names and the one it does not."""

    def __init__(self, browser) -> None:
        self.browser = browser
        self.named = browser.new_context()
        self.other = browser.new_context()
        self.named_page = self.named.new_page()
        self.other_page = self.other.new_page()

    def read(self, which: str) -> dict:
        page = self.named_page if which == "named" else self.other_page
        return json.loads(page.injected.evaluate_in_caller(page.main_frame_id, READ))

    def close(self) -> None:
        for context in (self.named, self.other):
            try:
                context.close()
            except Exception:
                pass


@pytest.fixture
def pages(browser):
    made = Pages(browser)
    try:
        yield made
    finally:
        made.close()


def apply(browser, params: dict):
    """The command, as the core's client sends it for a change of the persona file."""
    return browser.conn.send("Browser.applyPersonaLive", params)


def _other_than(taken, choices):
    return next(choice for choice in choices if choice != taken)


def test_a_message_changes_what_the_pages_of_the_context_it_names_read(browser, pages):
    before_named, before_other = pages.read("named"), pages.read("other")
    zone = _other_than(before_named["zone"], ZONES)
    tag = _other_than(before_named["language"], LANGUAGES)
    cores = _other_than(before_named["cores"], CORES)

    apply(browser, {"contexts": [{"browserContextId": pages.named.context_id, "timezoneId": zone, "locale": LANGUAGES[tag]}],
                    "prefs": {CORES_PREF: cores}})

    after = pages.read("named")
    assert after["zone"] == zone and after["offset"] == ZONES[zone], \
        "the zone the page reads is not the one of the message: %r" % (after,)
    assert after["language"] == tag and after["languages"][0] == tag, \
        "the languages the page reads are not the ones of the message: %r" % (after,)
    assert after["cores"] == cores, "the processors the page reads are not the ones of the message: %r" % (after,)

    other = pages.read("other")
    assert other["zone"] == before_other["zone"] and other["offset"] == before_other["offset"], \
        "a context the message does not name changed its zone: %r -> %r" % (before_other, other)
    assert other["language"] == before_other["language"] and other["languages"] == before_other["languages"], \
        "a context the message does not name changed its languages: %r -> %r" % (before_other, other)
    # The pref is the session's, not a context's: the page of the other context reads it too.
    assert other["cores"] == cores, "a pref of the message did not reach the page of the other context: %r" % (other,)


REFUSED = {
    "pref-off-the-closed-list": ({"network.proxy.type": 1}, "is not one of the values that change while the browser runs"),
    "pref-out-of-its-domain": ({CORES_PREF: 0}, "must be between"),
    "zone-the-engine-does-not-open": (None, "is not a time zone the engine opens"),
}


@pytest.mark.parametrize("name", list(REFUSED))
def test_a_message_with_anything_wrong_in_it_is_refused_and_nothing_reaches_the_page(browser, pages, name):
    prefs, text = REFUSED[name]
    before = pages.read("named")
    zone = _other_than(before["zone"], ZONES)
    tag = _other_than(before["language"], LANGUAGES)
    entry = {"browserContextId": pages.named.context_id, "locale": LANGUAGES[tag]}
    if prefs is None:
        entry["timezoneId"] = "Mars/Olympus"
        prefs = {CORES_PREF: _other_than(before["cores"], CORES)}
    else:
        entry["timezoneId"] = zone

    with pytest.raises(ProtocolError) as refusal:
        apply(browser, {"contexts": [entry], "prefs": prefs})
    assert "Browser.applyPersonaLive" in str(refusal.value) and text in str(refusal.value), \
        "the refusal does not say what the engine says: %s" % (refusal.value,)
    assert pages.read("named") == before, "a refused message changed what the page reads"


#: A page that carries a script of its own: the function runs in the page's own realm, and the caller reaches it through `window` (the
#: page's additions are what the caller's world sees). `Intl` and `Date` in it are the page's.
TIME_READ = ("JSON.stringify({zone: Intl.DateTimeFormat().resolvedOptions().timeZone,"
             " offset: new Date(Date.UTC(2026, 0, 15, 12)).getTimezoneOffset(),"
             " locale: Intl.DateTimeFormat().resolvedOptions().locale})")
PAGE_WITH_ITS_OWN_READ = "data:text/html," + quote("<script>window.readTime = () => %s;</script><p>reads its own time</p>" % TIME_READ)


def _two_worlds(page) -> dict:
    """The same page read twice: by the page's own function (its realm) and by the caller's own code (the caller's sandbox)."""
    frame = page.main_frame_id
    return {"the page's own world": json.loads(page.injected.evaluate_in_caller(frame, "window.readTime()")),
            "the caller's world": json.loads(page.injected.evaluate_in_caller(frame, TIME_READ))}


def test_the_callers_world_reads_the_zone_and_the_language_the_page_reads_after_a_message(browser, pages):
    page = pages.named_page
    page.lifecycle.goto(PAGE_WITH_ITS_OWN_READ, until="load")
    # The caller's sandbox of this frame is made by this first read, before the message: what it holds then is what a message must move.
    before = _two_worlds(page)
    assert before["the page's own world"] == before["the caller's world"], "the two worlds differ before any message: %r" % (before,)
    was = before["the page's own world"]
    zone = _other_than(was["zone"], ZONES)
    tag = _other_than(was["locale"], LANGUAGES)

    apply(browser, {"contexts": [{"browserContextId": pages.named.context_id, "timezoneId": zone, "locale": LANGUAGES[tag]}], "prefs": {}})

    after = _two_worlds(page)
    for world, read in after.items():
        assert read == {"zone": zone, "offset": ZONES[zone], "locale": tag}, \
            "%s did not follow the message (zone %s, language %s): it reads %r" % (world, zone, tag, read)


def test_a_second_launch_on_the_profile_of_this_browser_is_refused_and_its_pages_read_what_they_read(browser, pages):
    """The lock that says the profile is in use is the engine's own, and only the engine can say that the core asks for the right one
    (`tests/test_a_launch_on_a_profile_in_use_writes_nothing.py` has every road of a launch, with a stand-in for the browser)."""
    before = pages.read("named")
    assert before["zone"] not in ZONES, "the session already reads the zone the second launch asks for: %r" % (before,)

    with pytest.raises(RuntimeError, match="already running on the profile"):
        _launch(browser._files.profile, next(iter(ZONES)))

    assert browser._persona_watcher.poll() is None, "the browser that runs found a change in its persona file"
    assert pages.read("named") == before, "the second launch changed what the page of the first browser reads"
