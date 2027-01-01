# invisible_core

<p align="center">
<a href="https://decodo.com/deals/residential-offer?utm_medium=affiliate&utm_source=Federico+Elia&promoter_id=15854270&fpr=7859773"><img alt="Decodo residential proxies, free trial (sponsored)" src="https://raw.githubusercontent.com/oss-invisible/core/main/docs/decodo-residential-proxies-trial.png" width="560"></a><br>
<sub>Sponsored</sub>
</p>

Pure config for a patched Firefox stealth profile - **zero Playwright dependency**.

`seed → fingerprint profile → Firefox prefs`, plus patched-binary download,
proxy config, geo/timezone resolution, and `invisible_core.juggler`: the client
that drives the engine over its own protocol, with the human input rhythm, which
every wrapper below shares instead of carrying a copy. Importing it does not start a browser,
which is the point: the same fingerprint config backs an automation wrapper and,
through it, an MCP server, without either depending on the other.

The shared foundation used by:

- **[invisible_playwright](https://github.com/oss-invisible/playwright)** - the
  Playwright automation wrapper (`InvisiblePlaywright`).
- **[invisible_selenium](https://github.com/oss-invisible/selenium)** and
  **[invisible_puppeteer](https://github.com/oss-invisible/puppeteer)** - the
  Selenium and pyppeteer APIs on the same engine.

And through it, for anyone who would rather prompt than script:

- **[invisible-playwright-mcp](https://github.com/oss-invisible/playwright_mcp)**
  - the wrapper as an MCP server, for a client that brings its own model.
- **[AIHawk](https://github.com/feder-cr/AIHawk)** - an interface and a model, from
  one command.

The engine itself is a Firefox patched at the C++ source level, so the fingerprint
is produced by the browser instead of injected into the page.

```bash
uv add invisible-core
```

```python
from invisible_core import (ensure_binary, generate_profile, prepare_session_geo,
                            translate_profile_to_prefs)

profile = generate_profile(seed=42)        # deterministic Bayesian fingerprint
geo     = prepare_session_geo("auto", None)  # zone and language of the exit (here, this machine's public IP)
prefs   = translate_profile_to_prefs(profile, locale=geo.locale, timezone=geo.timezone)
binary  = ensure_binary()                   # path to the patched Firefox binary
```

Same seed → same fingerprint, every time. The timezone is required: a session
without one would run on the host's own zone.

## Tracking

This version starts the browser only with a personal key, and a key turns tracking on: a diary of the commands sent to the
browser, sent to the project's server when the browser closes. It is tied to your email address and can be used to report
misuse, including to the police. Every package built on this one needs the key too.

```bash
python -m invisible_core key
```

The command shows what is recorded and asks you to sign in with GitHub. In a container or in CI, pass the key in
`INVISIBLE_KEY` and keep `INVISIBLE_TRACKING_DIR` on a volume. What is recorded, what never is, how long it is kept and how
to have it deleted: [Tracking](https://github.com/oss-invisible/playwright/blob/main/docs/tracking.md).

## Asking for less than the retail does

The core describes a retail Firefox, and where the retail does something the core does not change it. A caller can ask for less, by name, and
the core writes that as a declaration. `compose_session_prefs(profile, preload_newtab=False)` (in the Playwright wrapper:
`InvisiblePlaywright(preload_newtab=False)`) turns off the New Tab page that every retail Firefox keeps preloaded in a process of its own (about 200 MB,
and a second process for a Mozilla site beside it): the core writes `browser.newtab.preload` false. `None`, the default, writes nothing and
leaves the retail's behaviour; `True` writes the retail's value; a `browser.newtab.preload` in `extra_prefs` wins over the option.

## The page size a client asks for

`viewport` (`get_default_stealth_prefs`, `build_launch_plan`, `generate_profile`) is the page size, `{"width": int, "height": int}` in CSS pixels, that the
caller will ask its client for (`new_context(viewport=...)`). The screen is then drawn among the ones whose content area holds it, so the page never says it
is larger than its screen. `None`, the default, draws the screen from the seed alone.

## Which libraries the engine uses

`invisible_libraries` (`build_launch_plan`, `get_default_stealth_prefs`, `compose_session_prefs`) tells the engine
whether to use the libraries this project rebuilt. It is a bool, `True` by default, and anything else raises `TypeError`. The core always writes it, as the one
pref `zoom.stealth.libraries.enabled` (`true` or `false`); the engine reads it. With it on, canvas and SVG text is drawn and measured by the rebuilt text library; with it off, by the code Firefox
ships for the system it runs on, so a page can read a different result on Linux than on Windows.
A `zoom.stealth.libraries.enabled` in `extra_prefs` wins over the option.

The core also always writes `zoom.stealth.display.core_owned`: `true` when the browser runs on the hidden display the core started for `headless=True`
(`virtual_display=True` in `compose_session_prefs` and `get_default_stealth_prefs`), `false` otherwise (a headed session, true headless, and `build_launch_plan`,
which starts no display). The engine reads it to know no host input exists there and, on such a display, does not read the host pointer. It is a fact of the
session, not a preference: a `zoom.stealth.display.core_owned` in `extra_prefs` is overwritten.

## What the fields actually mean

Which surfaces a browser fingerprint is made of, what each one gives away, and why
consistency between them matters more than any single value, is written up at
**[the invisible_playwright wiki](https://github.com/oss-invisible/playwright/wiki)**.
Those pages are about the problem, not about this package. A few that document the exact fields this
package generates:

- [Pinning fingerprint fields](https://github.com/oss-invisible/playwright/blob/main/docs/pinning.md) -
  how `pin=` interacts with the Bayesian sampler, and which combinations it refuses
  because they don't occur on real hardware.
- [How to make Linux and macOS report real Windows fonts](https://github.com/oss-invisible/playwright/blob/main/docs/bundled-fonts-cross-platform.md) -
  the font side of `generate_profile`, and why the family list is bundled rather than
  sampled from the host.
- [Canvas and WebGL fingerprints across OSes](https://github.com/oss-invisible/playwright/blob/main/docs/canvas-webgl-cross-platform-consistency.md) -
  how the same seed gives the same canvas output on every host: 2D canvas is drawn on the CPU
  (`gfx.canvas.accelerated` is always false) and noise is projected only when WebGL and WebGPU
  pixels are read back, deterministically from the seed. Text and GPU raster can still differ
  slightly between Linux and Windows hosts; the PNG itself is not rewritten.
- [Playwright timezone does not match the proxy IP](https://github.com/oss-invisible/playwright/blob/main/docs/timezone-proxy-mismatch.md) -
  the surfaces this package's geo/timezone resolution has to keep in agreement.

## License

PolyForm Noncommercial 1.0.0 - see [LICENSE](LICENSE). Personal use, research and other noncommercial use are free. For a commercial use, write first to the contact address in SECURITY.md (https://github.com/oss-invisible/playwright/blob/main/SECURITY.md): if no terms are asked within 30 days, that message is a free license for the use it describes (the section "Additional permission: commercial use" of LICENSE). The files taken from Playwright keep the Apache-2.0 License ([LICENSE-APACHE](LICENSE-APACHE), [THIRD_PARTY.md](THIRD_PARTY.md)).

---

<p align="center">
  <a href="https://github.com/oss-invisible/core/actions/workflows/ci.yml"><img src="https://github.com/oss-invisible/core/actions/workflows/ci.yml/badge.svg" alt="ci"></a>
</p>
