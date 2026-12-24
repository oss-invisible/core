"""Public helpers for building a Firefox launch without using ``InvisiblePlaywright``.

Use these when you start our patched binary yourself instead of using the
``InvisiblePlaywright`` context manager.

The engine refuses preferences sent by a client (``firefox_user_prefs`` of the
official Playwright client), because they have to be in the profile before the
browser starts. They reach it as the profile's ``user.js``, which
``invisible_core.launch.write_user_js`` writes, and ``build_launch_plan`` calls
it for you::

    from playwright.async_api import async_playwright
    from invisible_core import build_launch_plan
    from invisible_playwright import ensure_binary

    plan = build_launch_plan(42, profile_dir="invisible-profile",
                             binary_path=str(ensure_binary()))
    async with async_playwright() as p:
        context = await p.firefox.launch_persistent_context(
            str(plan.profile_dir), executable_path=plan.binary,
            headless=False, no_viewport=True, env=plan.env)

For everyday Python usage the ``InvisiblePlaywright`` context manager is
still the recommended entry point; these helpers expose the same internals
without the lifecycle ownership.

.. note::
   When launching yourself, pass ``headless=False`` and manage the display
   hiding (Xvfb on Linux, hidden desktop on Windows) externally. Passing
   ``headless=True`` directly to Playwright puts Firefox in true headless
   mode, which skips the real rendering pipeline and breaks canvas / audio /
   WebGL fingerprint coherence. The ``InvisiblePlaywright`` context manager
   does this translation automatically; the public helpers leave it to the
   caller.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Union

from ._fpforge import generate_profile
from ._geo import prepare_session_geo
from .session_seed import resolve_session_seed
from .persona_file import MACHINE_PREF, machine_pref
from .prefs import compose_session_prefs, invisible_libraries_prefs


def get_default_stealth_prefs(
    seed: Optional[int] = None,
    *,
    pin: Optional[Dict[str, Any]] = None,
    locale: Any = "auto",
    timezone: str = "auto",
    extra_prefs: Optional[Dict[str, Any]] = None,
    humanize: Union[bool, float] = True,
    virtual_display: bool = False,
    proxy: Optional[Dict[str, str]] = None,
    show_cursor: Optional[bool] = None,
    invisible_libraries: bool = True,
    udp_stun_servers: Optional[List[str]] = None,
    viewport: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    """Build the complete prefs dict of a launch, for ``user.js``.

    Same prefs that ``InvisiblePlaywright(seed=..., locale=..., timezone=...,
    extra_prefs=..., humanize=...)`` would use. Use this when you write the
    profile yourself: ``invisible_core.launch.write_user_js(profile_dir, prefs)``
    writes them into its ``user.js``.

    Args:
        seed: The seed of the profile, an int in ``0 .. 2**31 - 1``
            (anything else is a ``ValueError``). Same seed produces the
            same fingerprint. ``None`` generates a fresh random one
            (matches ``InvisiblePlaywright`` default).
        pin: Optional dict forcing specific fingerprint fields while the
            rest stays seed-derived. See ``docs/pinning.md``.
        viewport: ``{"width": int, "height": int}``, the page size in CSS pixels
            the caller will ask its client for (``new_context(viewport=...)``).
            The screen is drawn among the ones whose content area holds it, as
            ``generate_profile`` does; ``None`` (the default) draws the screen
            from the seed alone.
        locale: ``"auto"`` (the default), a BCP-47 tag (e.g. ``"en-US"``)
            or a ``SessionLocale``. Drives ``Accept-Language`` and
            ``navigator.language``. ``"auto"`` is the language of the exit's
            country, decided the way a launch decides it.
        timezone: ``"auto"`` (the default) or an IANA zone (e.g.
            ``"America/New_York"``). ``"auto"`` is the zone of the exit: the
            ``proxy`` below when one is given, the host's public address
            otherwise, and it raises when that cannot be resolved.

            ⛔ THE DEFAULTS ASK THE NETWORK, ONCE, and that is the point.
            Until 49.46.0 they were ``"en-US"`` and ``""``, and the empty zone
            left the browser on the host operating system's: a caller who
            passed nothing got the machine's zone beside a persona that
            declares everything else. The language, the zone and the position
            now come from the exit, with a proxy or without one, as they do
            for a launch (``prepare_session_geo``, the owner's rule of
            2026-10-17). Passing both explicitly asks the network for the
            exit's position only.
        extra_prefs: Optional dict overlaid LAST onto the generated prefs.
        humanize: When True (default), every mouse move is expanded into
            a Bezier trajectory BY THE PATCHED BINARY. A float caps the
            motion in seconds. False disables the behavior.

            READ THIS BEFORE RELYING ON IT. The binary's generator builds
            every stroke from constants compiled into it: a fixed knot-box
            padding, exactly two control knots, one easing, one step-count
            law, one jitter probability. Constants are shared by every
            install, so the shape is the same for every movement of every
            session of every user - which makes it an identity rather than a
            detail. Measured over 1.94M points: the across-travel jitter mean
            is +0.4976 px with EVERY path biased, and the along-travel
            residual's distinct-value set is literally {0.0}, so four events
            solve the control polygon in closed form.

            For a single account that is imperfect realism. For a fleet it is
            a LINKAGE KEY: it does not say "an automation", it says "that
            automation, and these accounts are one operator".

            ``invisible-playwright`` no longer uses this path - since 0.4.0 it
            generates the motion itself, per session seed, and sets this pref
            to False. That option is not available to a caller driving the
            binary with their own Playwright, which is who this function is
            for. The default is kept at True because changing it would
            silently change behaviour for existing integrations; the choice
            between a shared-shape trajectory and no trajectory at all is
            yours, and it is a real one.
        virtual_display: Whether the browser will run on the display the core
            started for headless=True (the Linux Xvfb, the Windows private
            desktop). This function starts none, so the default is False.
            When True it declares ``zoom.stealth.display.core_owned`` true. It
            writes no ``security.sandbox.*`` pref (the hidden desktop is made
            to fit the browser's own sandbox, see ``_headless``).
        proxy: Optional endpoint dict. No scheme writes a ``network.proxy.*``
            routing or authentication pref: ``configure_proxy`` validates the
            endpoint and writes ``network.proxy.allow_bypass`` false, and
            that is the one proxy pref of the dict. The zone, the language
            and the position of the session are those of the exit measured
            through the proxy (``prepare_session_geo``). The routing is the
            engine's ``Browser.setBrowserProxy`` command, the same for every
            scheme and the first command a launch of this package sends
            (``_udp_exit.launch_proxy_command``, with the road of the exit);
            the credentials travel only on the Juggler pipe. This function
            returns the prefs and sends nothing, so whoever starts the binary
            with this dict has to send that command. Added 2026-08-01: before
            it, this function returned a prefs dict with no proxy preference
            whatever endpoint you were about to use.
        udp_stun_servers: Where a SOCKS5 proxy's UDP exit is measured from: a
            list of ``"ip:port"`` IPv4 and ``"[ipv6]:port"`` IPv6 literals,
            ``None`` for the public defaults. A name or a bad port raises
            ``ValueError`` naming the parameter. The same list is written as
            the pref ``stealthfox.network.exit_stun_servers``, the servers the
            engine asks for its STUN observation of the exit.
        show_cursor: Draw the pointer where the automation is, in the
            browser's own chrome window: the Windows arrow with the package
            logo's green halo around it. None means "not specified" and
            resolves to `invisible_core.prefs.DEFAULT_SHOW_CURSOR`, which is
            True; pass False for a session with nothing drawn. It is a demo
            and debugging switch, not a stealth one - the page cannot reach
            the node, so no detector sees a difference - while a person
            watching the monitor sees a pointer moving with nobody touching
            the mouse, which is the trade the default makes.

            ⛔ It is DECLARED either way, false included, on both core paths.
            The engine does carry a compiled `false` as the last resort, but
            relying on it would be a second place that knows the answer, and
            the two can then disagree without anything noticing.
        invisible_libraries: Whether the engine uses the libraries this project
            rebuilt. True (the default) or False, declared either way as the
            pref ``zoom.stealth.libraries.enabled``; anything that is not a
            bool raises ``TypeError``. In this release nothing a page reads
            depends on it: only the engine's own gtest does.

    Returns:
        Dict ready for ``launch.write_user_js``, which writes it into the
        profile's ``user.js`` before the browser starts.
        Keep it whole: one key, ``invisible.server.machine``, names the seed,
        the pin and the viewport the prefs were made from, and the server of
        ``invisible-playwright`` composes the rest of that machine from it (no
        page reads it). Prefs without that key, or changed where the machine
        is and not through ``extra_prefs``, are refused by that server.
    """
    # Refused before the seed, the profile or the network are touched.
    invisible_libraries_prefs(invisible_libraries)
    resolved_seed = resolve_session_seed(seed)
    profile = generate_profile(resolved_seed, pin=pin, viewport=viewport)
    # The same decision a launch makes, from the same exit: one call for the
    # zone, the language and the address, so the three cannot disagree.
    geo = prepare_session_geo(timezone, proxy, locale, seed=resolved_seed,
                               udp_stun_servers=udp_stun_servers)
    # One composition for all three entry points (prefs.py). Two things this
    # function did NOT do before 2026-08-01 and now does, both by taking the
    # shared layers rather than rebuilding them:
    #   * `proxy=` reaches configure_proxy, which validates the endpoint and
    #     writes `network.proxy.allow_bypass` false for every scheme (no
    #     network.proxy.* routing or auth pref: the road is the engine's
    #     Browser.setBrowserProxy command, see `proxy` above). Without it a
    #     caller driving Playwright themselves got a prefs dict with no proxy
    #     preference at all;
    #   * humanize accepts any value the way the wrapper always has. `float()`
    #     bare raised ValueError on humanize="fast", out of a pref builder, and
    #     wrote maxTime = "-1.0" for humanize=-1.
    prefs = compose_session_prefs(
        profile,
        locale=geo.locale,
        timezone=geo.timezone,
        extra_prefs=extra_prefs,
        virtual_display=virtual_display,
        proxy=proxy,
        humanize=humanize,
        show_cursor=show_cursor,
        invisible_libraries=invisible_libraries,
        udp_stun_servers=udp_stun_servers,
    ).prefs
    # What made the machine, beside its prefs: a server of this package that is given them composes the rest of the SAME
    # machine (``persona_file.take_machine``). The other parameters are not the machine: the zone, the language and the STUN
    # list are in the prefs, and the rest is how this session is driven.
    prefs[MACHINE_PREF] = machine_pref(resolved_seed, pin, viewport, extra_prefs)
    return prefs


def get_default_args() -> List[str]:
    """Return the default Firefox CLI args to pass via ``args=``.

    Currently empty list, since all our stealth configuration is delivered
    as preferences in ``user.js`` (``launch.write_user_js``) rather than CLI flags. Exposed for parity
    with the ``cloakbrowser.config.get_default_stealth_args`` pattern and
    to future-proof integrations that already wire ``args=[*existing,
    *get_default_args()]``.
    """
    return []
