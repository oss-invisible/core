"""The prefs of one session: what the launch asks (language, zone), the branding, and the launch's own switches.

A value the launch asks and no seed draws is a field of :class:`Asked`; a node names it `asked.<field>` among its parents.
"""
from __future__ import annotations

# At import, not inside _iana_zones: zoneinfo reads the stdlib's build data for
# its search path (sysconfig TZPATH) the first time it is imported, keyed by
# sys.platform. Imported lazily, it read it under whatever platform a caller had
# set by then - a test persona of win32 on a Linux runner asked sysconfig for
# win32's build data and raised ModuleNotFoundError.
import zoneinfo
from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Union

from .._fpforge.declare import fixed, pref, pref_block
from .._fpforge.profile import branding_archive, voices_for
from .._locale import SessionLocale
from .._udp_exit import server_text, stun_servers
from .._zone_name import given_zone


def _iana_zones() -> frozenset:
    return frozenset(zoneinfo.available_timezones())


def _zone_of(timezone: Optional[str]) -> str:
    """The session's zone, which every session declares.

    A missing zone is refused, not skipped: an undeclared one is answered by the engine from the host's operating
    system (core-13: the zone, the language and the position come from the exit, never from the host). And a zone the
    engine cannot open is refused too: SpiderMonkey resolves a realm override that ICU does not know to the machine's
    zone, in silence (js/src/vm/DateTime.cpp, DateTimeInfo::timeZone), and ICU's lookup is exact, so
    "america/phoenix" names no zone.
    """
    zone = (timezone or "").strip()
    if not zone or zone.lower() == "auto":
        raise ValueError(
            "the session's timezone is missing (%r): every session declares "
            "one, and an undeclared zone is the host's. Pass the zone that "
            "prepare_session_geo(timezone, proxy, locale).timezone decided "
            "from the exit, or an IANA name such as America/New_York"
            % (timezone,))
    if zone not in _iana_zones():
        spelled = {z.lower(): z for z in _iana_zones()}.get(zone.lower())
        raise ValueError(
            "the session's timezone %r is not an IANA zone%s: the engine cannot "
            "open it, and a zone it cannot open is the host's"
            % (zone, " (did you mean %r?)" % spelled if spelled else ""))
    return given_zone(zone)


@dataclass(frozen=True)
class Asked:
    """What the launch asks of a session, decided and checked: the parents `asked.<field>` of a node."""

    locale: SessionLocale
    zone: str


def asked(locale: "SessionLocale | str | None", timezone: Optional[str]) -> Asked:
    """The launch's values: the language decided once (a tag goes through the same derivation a launch uses), the zone
    checked."""
    return Asked(SessionLocale.of(locale), _zone_of(timezone))


def _keyboard(locale: SessionLocale) -> Dict[str, str]:
    """The input profiles Windows installs with this language in this country (German in Switzerland types on the Swiss
    keyboard; Russian has English US too), in Windows' own form: one declaration, read by every client's keyboard."""
    from ..juggler.keyboard import KEYBOARD_LAYOUT_PREF, profiles_pref
    return {KEYBOARD_LAYOUT_PREF: profiles_pref(list(locale.languages), locale.region)}


NODES = (
    # The zip archive with the branding a page reads, wherever this package is installed: the engine serves it as jar:,
    # the channel class the retail serves its branding with (netwerk/protocol/res/StealthBranding.h), and its
    # declaration gate refuses a launch without it.
    pref("zoom.stealth.branding.archive", ("branding",), lambda branding: branding_archive(branding).as_uri()),
    # Seeds the BrowsingContext LanguageOverride in the parent (BrowsingContext::Attach), which drives both
    # navigator.languages (the full list) and the realm's Intl default locale (its first tag).
    pref("juggler.locale.override", ("asked.locale",), lambda locale: locale.accept_languages, live="languages"),
    # ONE decision, two shapes: a pref shaped like one tag gets `primary`, a pref shaped like a list gets the whole
    # list; neither is derived from the tag the caller asked for. Firefox derives Accept-Language and
    # navigator.languages from intl.accept_languages, so there is no second copy of the header.
    pref("intl.accept_languages", ("asked.locale",), lambda locale: locale.accept_languages, live="languages"),
    pref_block(("asked.locale",), _keyboard, names=("invisible.server.",)),
    pref("intl.locale.requested", ("asked.locale",), lambda locale: locale.firefox_language or locale.primary,
         live="firefox_language"),
    fixed("privacy.spoof_english", 0, source="retail: the session's language is the declared one"),
    # The sole source of the session's zone: every realm, worker and worklet whose context declares none, and
    # document.lastModified and EXSLT's date (intl/locale/StealthSessionPrefs.h). The launch writes no TZ.
    pref("juggler.timezone.override", ("asked.zone",), live="timezone"),
    # The speechSynthesis voices, for the session's language: a machine that browses in a language has its voices; a
    # `hardware.voices` pin wins. Never empty: the engine's declaration gate refuses an empty list.
    pref("zoom.stealth.voices.list", ("hardware.voices", "asked.locale"),
         lambda pinned, locale: pinned or voices_for(locale.languages[0]), live="voices"),
)


# ──────────────────────────────────────────────────────────────────────
#  The switches of a launch: layers of compose_session_prefs, over the fingerprint
# ──────────────────────────────────────────────────────────────────────

#: Cap on a binary-drawn mouse path when `humanize=True`, in seconds.
HUMANIZE_MAX_SECONDS = 1.5


def humanize_max_seconds(humanize: Any) -> float:
    """The motion cap implied by a `humanize=` value, for any value.

    Anything unusable falls back to the default rather than raising or being
    written through. `get_default_stealth_prefs` used to do `float(humanize)`
    bare: `humanize="fast"` raised ValueError out of a pref builder, and
    `humanize=-1` wrote `stealthfox.humanize.maxTime = "-1.0"` into the profile.
    The wrapper's own copy of this function had been robust since 0.4.0; this is
    that behaviour, in the one place both now read.
    """
    if humanize is True:
        return HUMANIZE_MAX_SECONDS
    try:
        value = float(humanize)
    except (TypeError, ValueError):
        return HUMANIZE_MAX_SECONDS
    return value if value > 0 else HUMANIZE_MAX_SECONDS


#: Milliseconds between two consecutive `mousemove`s, the MEAN of a gaussian (a
#: fixed step was itself a tell, and the engine already blurs it).
#:
#: The value is not a matter of taste: it is what the wrapper's Python generator
#: - the DEFAULT path, and therefore the reference - actually produces. Measured
#: 2026-08-24 on the same move, reading the `dt`s from the page: mean 31.9 ms,
#: median 31.5, minimum 16, and only 5% below 16.7 ms.
#:
#: The binary's own engine, which is the FALLBACK when the Python generator is
#: missing, ran instead on the compiled default of 10 ms and gave a mean of
#: 14.2 ms with a minimum of 2 ms: **79 dt out of 115 tighter than a real 60 Hz
#: can deliver**, because Firefox coalesces mousemoves at the refresh rate. Two
#: paths for the same thing behaving differently, and the faster one was the one
#: no hardware can produce.
#:
#: An INTEGER of necessity: Juggler reads it with `getIntPref`, and a pref of the
#: wrong type arrives under the right name and is never read.
HUMANIZE_STEP_MS = 32


def humanize_prefs(humanize: Any) -> Dict[str, Any]:
    """The `stealthfox.*` prefs implied by a `humanize=` value.

    Falsy turns the binary's own path expansion OFF and writes no cap, which is
    what a caller drawing its own trajectories needs: with both generators live
    the browser expands a path between each pair of the caller's waypoints.
    """
    if not humanize:
        return {"stealthfox.humanize": False}
    return {
        "stealthfox.humanize": True,
        "stealthfox.humanize.maxTime": str(humanize_max_seconds(humanize)),
        # Declared here rather than left to the engine's compiled default: it
        # was the only one of the three `stealthfox.humanize*` siblings the core
        # did not name, so the binary decided it on its own.
        "stealthfox.humanize.stepMs": HUMANIZE_STEP_MS,
    }


#: Whether the pointer overlay is drawn when the caller does not say.
#:
#: ⛔ ONE LITERAL, AND IT USED TO BE SEVEN. The value lived in six Python
#: signatures - `config`, `launch`, the launcher, both API front doors and the
#: session - plus the engine's own `getBoolPref` fallback, and nothing compared
#: them: flipping the switch meant finding all six, and a missed one would give
#: the sync API a different default from the async one with every test still
#: green. The signatures now default to None, meaning "the caller did not say",
#: and this is the only place that decides what that means.
#:
#: ⛔ THE ENGINE'S FALLBACK IS NOT A SECOND SOURCE. `StealthCursor.js` reads
#: `getBoolPref(PREF_ENABLED, false)`, which answers the different question
#: "nobody declared it at all" - a profile this package did not write. Since
#: the pref is now always emitted, that branch is never the one taken here.
#:
#: Owner decision 2026-08-28: ON by default. What it trades is recorded below
#: rather than deleted, because the trade did not stop being true.
DEFAULT_SHOW_CURSOR = True

#: Whether a window that another one fully covers is treated as occluded,
#: its pages `hidden` and inactive. False on both engines: an automated
#: browser must never be treated as backgrounded (what a page then reads is
#: listed where the prefs are emitted, in the occlusion block).
OCCLUSION_TRACKING = False

#: Whether a window keeps its activation when the SYSTEM takes it - another
#: application, another session's window on the same display - and gives it
#: up only to this session's own windows. True: the focus a page reads follows
#: the session, not the desktop (B149; read by the engine from firefox-42 on).
IGNORE_OS_DEACTIVATION = True


def show_cursor_prefs(show_cursor: Any) -> Dict[str, Any]:
    """The `stealthfox.*` prefs implied by a `show_cursor=` value.

    ⛔ IT IS A DEMO SWITCH, NOT A STEALTH ONE, and the default does not change
    that: the overlay draws in the browser's own chrome document, which the
    page cannot reach, so a site learns nothing either way. What it changes is
    what a PERSON watching the monitor sees - a pointer gliding across a window
    with nobody touching the mouse reads as "this is a bot" to anyone glancing
    at the screen. That was the argument for shipping it off, it is still the
    argument, and the owner decided on 2026-08-28 to ship it ON anyway, the way
    other hardened Firefox builds do. A caller who wants the old behaviour passes
    `show_cursor=False` and gets it.

    ⛔ AND IT IS DECLARED HERE, like every other engine switch, so the browser
    reads and never decides. The pref is written into the profile before the
    browser starts, so it is in force from the first window rather than from
    the second launch.
    """
    return {"stealthfox.showcursor": bool(show_cursor)}


#: Whether the engine uses the libraries this project rebuilt, when the caller does not say. The engine reads the pref
#: below; in this release nothing a page reads depends on it (only the engine's own gtest does).
DEFAULT_INVISIBLE_LIBRARIES = True

#: The one pref that carries the choice, declared here and nowhere else.
INVISIBLE_LIBRARIES_PREF = "zoom.stealth.libraries.enabled"


def invisible_libraries_prefs(invisible_libraries: Any) -> Dict[str, Any]:
    """The pref implied by an ``invisible_libraries=`` value: always written, true unless the caller says False.

    Only a bool is accepted. ``0``, ``"false"`` or ``None`` would be written as the truth of a different question, so
    each is refused here, at the launch entry point, naming the parameter.
    """
    if not isinstance(invisible_libraries, bool):
        raise TypeError("invisible_libraries must be a bool (True or False), not %s"
                        % type(invisible_libraries).__name__)
    return {INVISIBLE_LIBRARIES_PREF: invisible_libraries}


#: Whether the display the engine runs on is the core's own: the hidden display the core starts for headless=True (the
#: Linux Xvfb, the Windows private desktop). No host input exists on it, so the engine reads this pref to know that and,
#: on such a display, does not read the host pointer. The core states a fact here, not a preference: it is always
#: written, and it is plain assignment, so a caller's `extra_prefs` cannot override it.
DISPLAY_CORE_OWNED_PREF = "zoom.stealth.display.core_owned"

#: The STUN servers the engine asks for its STUN observation of the exit (``StealthExitStun.cpp``): ``ip:port`` entries
#: separated by commas, an IPv6 literal between brackets (``[2606:4700:49::]:3478``); the engine uses the IPv6 literals and
#: ignores the IPv4 ones, and an empty list is no binding. The core writes it at every launch from the SAME list as its UDP
#: measurement of the exit (:func:`exit_stun_servers_pref`), so there is ONE list and ONE place that turns it into text.
EXIT_STUN_SERVERS_PREF = "stealthfox.network.exit_stun_servers"


def exit_stun_servers_pref(udp_stun_servers: Optional[Sequence[str]] = None) -> str:
    """The value of :data:`EXIT_STUN_SERVERS_PREF` for ``udp_stun_servers``: the list the UDP measurement asks
    (:func:`invisible_core._udp_exit.stun_servers`: ``None`` is :data:`invisible_core._udp_exit.DEFAULT_STUN_SERVERS`, a name,
    an unbracketed IPv6 literal, a bad port or an empty list is a ``ValueError`` naming ``udp_stun_servers``), each server in
    its text form, joined with commas. The one place that computes it."""
    return ",".join(server_text(server) for server in stun_servers(udp_stun_servers))
