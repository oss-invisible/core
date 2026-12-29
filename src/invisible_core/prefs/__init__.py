"""Translate an internal Profile into the Firefox prefs dict that the
patched Firefox binary expects.

The output dict keys map 1:1 to ``user.js`` preferences, which
``launch.write_user_js`` writes into the profile before the browser starts. The patched binary propagates them to all
content processes over IPC; C++ patches read the ``zoom.stealth.*``
namespace.

The translation is split into:

  * ``_BASELINE`` - global stealth policy (RFP off, WebRTC leaks blocked,
    Safe Browsing as in a Firefox but for the remote check of a download,
    debugger detach, …): the ``fixed`` prefs of each module's ``BASELINE``
    (``network``, ``privacy``, ``media``, ``gpu``, ``fonts``, ``product``, ``desktop``).
  * ``NODES`` - the prefs declared with what they read (``screen``, ``desktop``,
    ``privacy``, ``fonts``, ``media``, ``gpu``, ``navigator``, ``session``).
  * ``translate_profile_to_prefs`` - composes the nodes over the baseline, for
    the Profile and the user-supplied ``locale`` and ``timezone``, then the
    caller's overlay.
"""
from __future__ import annotations

import dataclasses
import sys
from operator import attrgetter
from typing import Any, Dict, Iterable, Mapping, NamedTuple, Optional, Sequence, Tuple, Union

from .._fpforge import Profile
from .._fpforge.declare import Pref, PrefBlock, registry
from .._locale import SessionLocale
from .._proxy import configure_proxy
from . import desktop, fonts, gpu, media, navigator, network, privacy, product, screen, session
from .screen import context_geometry
from .session import (
    DEFAULT_INVISIBLE_LIBRARIES,
    DEFAULT_SHOW_CURSOR,
    DISPLAY_CORE_OWNED_PREF,
    HUMANIZE_MAX_SECONDS,
    HUMANIZE_STEP_MS,
    IGNORE_OS_DEACTIVATION,
    INVISIBLE_LIBRARIES_PREF,
    OCCLUSION_TRACKING,
    Asked,
    humanize_max_seconds,
    humanize_prefs,
    invisible_libraries_prefs,
    show_cursor_prefs,
)


# ──────────────────────────────────────────────────────────────────────
#  The declared prefs
#
#  A pref is a node: its name, what it is made of (fields of the profile, or `asked.<field>` of the launch),
#  and the function of their values (`declare.pref`, `declare.fixed`). The modules of this package hold the
#  declarations; this one holds the composition and its order.
# ──────────────────────────────────────────────────────────────────────

def _declared(nodes: Iterable[Union[Pref, PrefBlock]]) -> Tuple[Union[Pref, PrefBlock], ...]:
    """`nodes`, checked: every name once per engine (two nodes may share a name only `on` different ones), every parent a field of the profile or of the launch, and every block with
    its prefixes."""
    fields = {f.key for f in registry(Profile).fields} | {"asked." + f.name for f in dataclasses.fields(Asked)}
    out = tuple(nodes)
    seen: Dict[str, set] = {}  # name: the engines of the nodes seen so far; None is both
    for node in out:
        label = "a block of prefs" if isinstance(node, PrefBlock) else f"pref {node.name!r}"
        if isinstance(node, PrefBlock) and not (node.names and all(node.names)):
            raise ValueError(f"{label}: it names no prefix for the prefs it writes")
        if isinstance(node, Pref):
            engines = seen.setdefault(node.name, set())
            if engines and (node.on is None or None in engines or node.on in engines):
                raise ValueError(f"{label} is declared twice")
            engines.add(node.on)
        for parent in node.parents:
            if parent not in fields:
                raise ValueError(f"{label}: its parent {parent!r} is not a field of the profile")
    return out


def _apart(nodes: Iterable[Union[Pref, PrefBlock]], baseline: Iterable[str]) -> None:
    """A pref has one home: a name that is both a node and a key of the baseline is refused."""
    both = sorted({node.name for node in nodes if isinstance(node, Pref)} & set(baseline))
    if both:
        raise ValueError(f"these prefs are declared by a node and by the baseline: {both}")


def compose(nodes: Iterable[Union[Pref, PrefBlock]], profile: Profile,
            taken: Iterable[str] = (), asked: Optional[Asked] = None) -> Dict[str, Any]:
    """{name: value} of `nodes` for `profile` and `asked`: each function receives the values of its parents and nothing else.

    A node `on` another engine is left out, and so is a pref whose value is None. A name that two nodes write is refused,
    and so is a name a block writes outside its prefixes, or one that is a node's or in `taken` (whatever the engine
    and the value of that node, so that no profile is the first to find out).
    """
    nodes = tuple(nodes)
    declared = {node.name for node in nodes if isinstance(node, Pref)} | set(taken)
    out: Dict[str, Any] = {}
    for node in nodes:
        if isinstance(node, Pref) and node.on is not None and not sys.platform.startswith(node.on):
            continue
        value = node.fn(*(attrgetter(parent[len("asked."):])(asked) if parent.startswith("asked.")
                          else attrgetter(parent)(profile) for parent in node.parents))
        written = value if isinstance(node, PrefBlock) else {node.name: value}
        for name, one in written.items():
            if isinstance(node, PrefBlock):
                if name in declared:
                    raise ValueError(f"pref {name!r} is written twice: a block writes it and it has a home already")
                if not name.startswith(node.names):
                    raise ValueError(f"a block writes {name!r} outside its prefixes {node.names}")
            if name in out:
                raise ValueError(f"pref {name!r} is written twice")
            if one is not None:
                out[name] = one
    return out


NODES = _declared(screen.NODES + desktop.NODES + privacy.NODES + fonts.NODES + gpu.NODES + media.NODES
                  + navigator.NODES + session.NODES)


# ──────────────────────────────────────────────────────────────────────
#  Baseline - applied to every session regardless of Profile: the `BASELINE`
#  of each module, a `fixed` pref with its source.
# ──────────────────────────────────────────────────────────────────────
# The traffic a retail Firefox makes is not suppressed: those prefs are not
# declared, so Gecko's default, which is retail's, holds. Do not re-declare
# them "to be safe": on the Juggler path Playwright writes no pref at all.
#
# Removed here: browser.safebrowsing.{malware,phishing,downloads}.enabled,
# toolkit.telemetry.{enabled,unified},
# datareporting.{healthreport.uploadEnabled,policy.dataSubmissionEnabled},
# app.{update.enabled,normandy.enabled,shield.optoutstudies.enabled},
# extensions.{update,systemAddon.update,getAddons.cache}.enabled,
# browser.{discovery.enabled,ping-centre.telemetry,search.update},
# network.{captive-portal-service,connectivity-service}.enabled,
# dom.push.connection.enabled, network.http.speculative-parallel-limit.
#
# The one Safe Browsing switch the baseline does set is in `privacy`.


def _values(nodes: Iterable[Pref]) -> Dict[str, Any]:
    """{name: value} of the fixed prefs `nodes`; a name declared twice is refused."""
    return {node.name: node.fn() for node in _declared(nodes)}


_BASELINE: Dict[str, Any] = _values(network.BASELINE + privacy.BASELINE + media.BASELINE + gpu.BASELINE + fonts.BASELINE
                                  + product.BASELINE + desktop.BASELINE)

_apart(NODES, _BASELINE)


def _readers(key: str) -> Tuple[Union[Pref, PrefBlock], ...]:
    """The nodes that read the field `key`: those that name it as a parent, and those of every field derived from it."""
    found = [node for node in NODES if key in node.parents]
    for f in registry(Profile).fields:
        if f.declared.kind == "derived" and key in f.declared.parents:
            found += _readers(f.key)
    return tuple(found)


def refuse_unread_pins(pin: Mapping[str, object]) -> None:
    """A ValueError for a pin whose field only another engine reads: it would change nothing and say nothing.

    The nodes declare which engine reads what (`Pref.on`), so no list of fields is kept here.
    """
    for key in pin:
        readers = _readers(key)
        if not readers or any(not isinstance(n, Pref) or n.on is None or sys.platform.startswith(n.on) for n in readers):
            continue
        engines = ", ".join(sorted({n.on for n in readers if isinstance(n, Pref) and n.on}))
        names = sorted({n.name for n in readers if isinstance(n, Pref)})
        why = [f"{n.name} is fixed there ({n.source})" for n in NODES
               if isinstance(n, Pref) and n.name in names and n.source and n.on and sys.platform.startswith(n.on)]
        raise ValueError(f"pin {key!r} changes nothing on {sys.platform}: only the {engines} engine reads it "
                         f"({', '.join(names)}). " + " ".join(why) + " Remove the pin.")


def _apply_caller_overlay(prefs: Dict[str, Any],
                          extra_prefs: Optional[Dict[str, Any]]) -> None:
    """LAST, so users can override anything we set.

    A value of None is a sentinel meaning "delete this pref entirely from the
    final dict" - useful for A/B harnesses that need to test what happens when
    an override is unset (vs set to empty string, which for some prefs like
    general.useragent.override means literally empty UA).
    """
    if extra_prefs:
        for k, v in extra_prefs.items():
            if v is None:
                prefs.pop(k, None)
            else:
                prefs[k] = v


def translate_profile_to_prefs(
    profile: Profile,
    *,
    locale: "SessionLocale | str | None" = "en-US",
    timezone: Optional[str] = None,
    extra_prefs: Optional[Dict[str, Any]] = None,
    virtual_display: bool = False,
) -> Dict[str, Any]:
    """Return a complete prefs dict ready for user.js (``launch.write_user_js``).

    Args:
        profile:         Bayesian-sampled fingerprint (from ``generate_profile``).
        locale:          The session language: the ``SessionLocale`` a launch
                         decided (``prepare_session_geo(...).locale``), or a
                         BCP-47 tag such as ``"en-US"``, which is decided
                         through ``decide_session_locale`` - the same
                         derivation, so both give identical prefs. None or ""
                         is en-US; "auto" is refused, since resolving it needs
                         the egress.
        timezone:        The session's IANA zone, e.g. ``"America/New_York"``:
                         the one ``prepare_session_geo(...).timezone``
                         decided from the exit, or one the caller chose.
                         REQUIRED: a missing zone is refused, never left to
                         the host (see ``session.asked``).
        extra_prefs:     Optional overlay applied LAST.
        virtual_display: Accepted so that callers need not change; it writes
                         no ``security.sandbox.*`` pref. The hidden desktop
                         is made to fit the browser's own sandbox
                         (``_headless``).

    The body is the ORDER, and the order is the contract: the caller overlay
    runs last so it can override or delete anything. Each step keeps the
    reasoning it was written with.
    """
    prefs: Dict[str, Any] = dict(_BASELINE)

    prefs.update(compose(NODES, profile, taken=_BASELINE, asked=session.asked(locale, timezone)))
    _apply_caller_overlay(prefs, extra_prefs)

    return prefs


# ──────────────────────────────────────────────────────────────────────
#  One composition, not three
# ──────────────────────────────────────────────────────────────────────
#
# `translate_profile_to_prefs` is the fingerprint. It is never the whole prefs
# dict a session runs with: a proxy, a humanize toggle and two crash prefs sit
# on top of it, and until 2026-08-01 each of the three entry points added its
# own subset in its own order.
#
#     build_launch_plan          proxy, crash prefs
#     _session.build_prefs       humanize                 (invisible-playwright)
#     get_default_stealth_prefs  humanize
#
# Measured consequence: a caller using `get_default_stealth_prefs` with a SOCKS
# proxy got no `network.proxy.*` pref at all, and at that time the routing and
# the authentication of a SOCKS proxy were such prefs, so they were simply
# absent. Today no scheme is routed by a pref (the road is the engine's
# `Browser.setBrowserProxy` command); the one proxy pref of the composed dict
# is `network.proxy.allow_bypass` false (`configure_proxy`, called by
# `compose_session_prefs`). Nothing compared the three dicts.
#
# The layers and their order are the union of what the three did, unchanged:
#
#   1. the fingerprint          translate_profile_to_prefs (extra_prefs last)
#   2. the proxy                configure_proxy, mutating
#   3. humanize                 update, so it wins over extra_prefs
#   4. surviving a hard kill    setdefault, so a caller can override
#
# A third layer, the window cloak (`zoom.stealth.cloak_windows`, setdefault),
# sat between 2 and 3 from 2026-06-11 to 2026-09-20. It is gone with the
# in-binary cloak: the hidden desktop needs no pref.
#
# setdefault vs update is not a detail: each one is the precedence the layer had
# before, and swapping either silently changes what a caller's extra_prefs can
# reach.

class ComposedPrefs(NamedTuple):
    """The prefs, and the proxy the engine still has to be told about.

    Two returns because `configure_proxy` has two outputs: it writes
    `network.proxy.allow_bypass` false (the only proxy pref, for every scheme)
    and hands back the validated endpoint dict, which goes to the engine in
    its `Browser.setBrowserProxy` command (the field keeps its old name,
    `playwright_proxy`). A composer that returned prefs alone would force every
    caller to run the proxy step a second time to recover it.
    """
    prefs: Dict[str, Any]
    playwright_proxy: Optional[Dict[str, str]]


def compose_session_prefs(
    profile: Profile,
    *,
    locale: "SessionLocale | str | None" = None,
    timezone: Optional[str] = None,
    extra_prefs: Optional[Dict[str, Any]] = None,
    virtual_display: bool = False,
    proxy: Optional[Dict[str, str]] = None,
    humanize: Any = None,
    show_cursor: Any = None,
    survive_hard_kill: bool = False,
    preload_newtab: Optional[bool] = None,
    invisible_libraries: bool = DEFAULT_INVISIBLE_LIBRARIES,
) -> ComposedPrefs:
    """Every pref a session runs with, in one place.

    Each layer above the fingerprint is a flag, and a flag left at its default
    means that layer is not applied - so a caller that wants only the
    fingerprint gets exactly what `translate_profile_to_prefs` returns.

    `humanize=None` is not the same as `humanize=False`: None leaves the two
    `stealthfox.humanize*` prefs untouched, which is what the direct-launch path
    has always done, and False writes the pref off. The distinction matters
    because the pref has a default compiled into the binary, and never writing
    it is not the same as writing it false.

    What each caller still owns is DELIVERY, which is the part that genuinely
    differs: the direct-launch path writes a `user.js` with `launch.write_user_js`,
    the client path hands the dict to the client of invisible-playwright, which
    writes it with the same function.

    `udp_stun_servers` (`"ip:port"` IPv4 and `"[ipv6]:port"` IPv6 literals; None = the defaults of the UDP measurement) is
    the list the core measures the exit of a SOCKS5 proxy from, and the same list is written as the pref
    `stealthfox.network.exit_stun_servers`, which is where the engine asks for its STUN observation of the exit. It is
    keyword-only and None is the convention of every other `udp_stun_servers` of the core, so a caller that does not name
    one gets the defaults it already measures with.
    """
    # Refused before anything is composed, so a wrong type never reaches the geo or the profile.
    libraries = invisible_libraries_prefs(invisible_libraries)
    prefs = translate_profile_to_prefs(
        profile,
        locale=locale,
        timezone=timezone,
        extra_prefs=extra_prefs,
        virtual_display=virtual_display,
    )
    # ⛔ NO routing pref leaves here, for any scheme: the road is the engine's
    # command, and whoever cannot send it gets no proxy. `delegates_auth` was
    # the switch of the third road and went away with it - see the `_proxy`
    # docstring.
    playwright_proxy = configure_proxy(proxy, prefs) if proxy else None

    # ⛔ UNCONDITIONAL, and the reason is REALNESS - not the launch bug it also
    # happens to fix. Windows' occlusion tracker can decide our chrome window is
    # occluded, and from that verdict the browser is treated as BACKGROUNDED. What
    # a page then reads, with no stealth override anywhere:
    #
    #   * `document.visibilityState === "hidden"` and `document.hidden === true`,
    #     plus a real `visibilitychange` event (`Document::ComputeVisibilityState`)
    #   * `requestAnimationFrame` throttled to 1 Hz (`layout.throttled_frame_rate`)
    #   * `setTimeout`/`setInterval` clamped to 1000 ms
    #     (`dom.min_background_timeout_value`)
    #   * `navigator.mediaDevices.enumerateDevices()` that NEVER RESOLVES
    #     (`MediaDevices.cpp` returns early when the BrowsingContext is inactive)
    #   * video suspended: `totalVideoFrames` frozen while `currentTime` advances
    #
    # Every one of those is a SUPPRESSED signal on a surface a detector reads, and
    # rule 12 says a suppressed signal is a FAIL, not a pass. An automated browser
    # must never be treated as backgrounded: nobody is looking at it, but the page
    # is.
    #
    # This lived in `CLOAK_PREFS` until 2026-08-14, i.e. applied only when the
    # in-binary cloak was on, which required `headless=True` - so the DEFAULT
    # headful path ran with the tracker on. Measured that day on the
    # persistent-relaunch path:
    # 14 relaunches out of 14 with this pref against 6 hangs out of 9 without.
    # The hang's own mechanism is NOT established (`70-known-bugs.md` [B150]);
    # this pref is justified by the observable list above, which does not depend
    # on it.
    #
    # ⛔ ONE DECISION, TWO ENGINE NAMES (B149, rule 7-ter). Windows reads
    # the upstream pref; GTK has no upstream switch, so the engine reads
    # `zoom.stealth.widget.occlusion_tracking.enabled` in
    # nsWindow::OnVisibilityNotifyEvent from firefox-41 on. Before it, a Linux
    # window that another one fully covered went `hidden` (4 times in 4 with
    # two sessions on one Xvfb) while the same page on Windows stayed visible.
    # Both names come from this one value, so the two builds cannot disagree.
    #
    # setdefault, so an explicit caller override still wins.
    for name in ("widget.windows.window_occlusion_tracking.enabled",
                 "zoom.stealth.widget.occlusion_tracking.enabled"):
        prefs.setdefault(name, OCCLUSION_TRACKING)

    # The focus, the other half of the same question (B149): a page reads
    # `document.hasFocus()` and `blur`, and another session's window or an
    # application on the host took them away. Measured on Windows, two
    # sessions on one hidden desktop: the first ended without focus 4 times in
    # 4, and 0 in 4 with this pref, with the same sequence of events a page
    # sees when the session itself opens another page. The engine reads it in
    # AppWindow::WindowDeactivated and WindowActivated from firefox-42 on.
    # setdefault, so an explicit caller override still wins.
    prefs.setdefault("zoom.stealth.focus.ignore_os_deactivation",
                     IGNORE_OS_DEACTIVATION)

    if humanize is not None:
        prefs.update(humanize_prefs(humanize))
    # ⛔ ALWAYS EMITTED, never left to the engine. `None` from a caller
    # means "did not say" and resolves to `DEFAULT_SHOW_CURSOR` here; it
    # does not mean "leave the pref out", which would hand the decision
    # back to a compiled fallback in the browser and give this package two
    # answers depending on which profile it happened to write.
    #
    # ⛔ Composed HERE and not layered by a caller. The comment on
    # `build_prefs` in the wrapper records what happens otherwise: three
    # separate places stacked layers in their own order and nothing
    # compared the results, so one of them silently skipped the proxy
    # entirely. One composer, one order.
    prefs.update(show_cursor_prefs(
        DEFAULT_SHOW_CURSOR if show_cursor is None else show_cursor))
    # ⛔ THE ONE DEFAULT THAT STAYS THE RETAIL'S. A retail Firefox keeps a New Tab page preloaded in a process of its own
    # (a privileged-about process, about 200 MB, and with it a Mozilla site's process): that is what a page's machine looks like,
    # so the core writes nothing by default. `preload_newtab=False` is a DECLARATION of the caller, asked for by name: it writes
    # `browser.newtab.preload` false and neither process is born. `True` says the retail's value out loud. A pref of the user's
    # own (`extra_prefs`) wins over both, as for every other layer.
    if preload_newtab is not None:
        prefs.setdefault("browser.newtab.preload", bool(preload_newtab))
    # ALWAYS WRITTEN, true or false: the engine is told, it never decides. A pref of the caller's own (`extra_prefs`) wins, as
    # for every other layer.
    for name, value in libraries.items():
        prefs.setdefault(name, value)
    # ALWAYS WRITTEN, on every platform, true exactly when `virtual_display` says the core started the display. Plain
    # assignment, not `setdefault`, and after the caller's overlay: this is a fact about the session, so `extra_prefs`
    # cannot change it.
    prefs[DISPLAY_CORE_OWNED_PREF] = bool(virtual_display)
    # A launch opens a window of its own (`connection.launch`), and into it Firefox would restore the tabs of a profile whose browser
    # was killed: their sites loaded, in pages no client is told of. No session restores them.
    prefs.setdefault("browser.sessionstore.resume_from_crash", False)
    if survive_hard_kill:
        # A persistent profile can be hard-killed - a manager Stop, or a kill
        # mid-startup on a rapid relaunch. Keep Firefox from counting that as a
        # startup crash (the "closed unexpectedly / Safe Mode" prompt).
        prefs.setdefault("toolkit.startup.max_resumed_crashes", -1)
    return ComposedPrefs(prefs, playwright_proxy)
