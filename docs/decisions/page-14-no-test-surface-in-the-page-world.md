# page-14: no test surface in the page world, the Playwright API unchanged

**Rule.** Nothing of the automation is visible to a page, and the public contracts stay the ones of Playwright.
- `isUnderTest` is always `False`. The injected script does not plant `window.builtins` or `window.__injectedScript`. `window.playwright` is not installed, and no code reads `PWTEST_UNDER_TEST` or `PWDEBUG`.
- The injected script installs nothing on the window, emits no `CustomEvent` on the DOM and does not listen in capture. The product ships no JavaScript into the main world.
- The public contracts are identical to Playwright's: every divergence is closed, or declared as not closable with its reason. A user changes only the import to run existing code.
- The Juggler is loaded from `resource://gre/modules/juggler/`, not from a chrome package, because a page can probe a chrome package by name.
- The name "JUGGLER <id>" in the address bar stays as it is. It is a decision of the product owner and changes only with a new decision.
- `GetShadowRootForBindings` returns a closed shadow root only to the expanded principal (the isolated world), and only with `StealthEngineActive` on. For the page, for a UA widget and for the caller world it returns `nullptr`. The order of its checks is fixed, so the read cost for content stays the one of retail.

**Enforced by.** `tests/test_injected_page_surface.py::test_the_bundle_does_not_touch_the_page` fails when the injected bundle touches the window or the document of the page in any phase, and `::test_the_gate_catches_a_listener_planted_in_the_constructor`, `::test_the_gate_catches_a_listener_planted_in_the_hit_target_check` and `::test_the_gate_catches_a_probe_dispatched_on_the_page` fail when that gate stops seeing a planted touch. `tests/test_the_callers_world.py::test_the_callers_code_never_runs_in_the_pages_own_context` fails when the caller's code runs in the context of the page. `firefox_antidetect_patch: automation/juggler/src/juggler/tests/not_a_chrome_package.test.mjs` fails when the Juggler is loaded from a chrome package.

**Why.** What decides detection is whether any code runs in the page world, not how much code there is. The import change alone must be enough to run the code a user already has.

**Files.** `src/invisible_core/juggler/injected.py`, `src/invisible_core/juggler/injected.js`, `src/invisible_core/seal.py`, `tests/gates/injected_page_surface.js`, `invisible_playwright: src/invisible_playwright/_pw/sync_api/_generated.py`, `invisible_playwright: src/invisible_playwright/_pw/async_api/_generated.py`, `firefox_antidetect_patch: automation/shadow-root/FEATURE.md`, `firefox_antidetect_patch: automation/juggler/src/juggler/TargetRegistry.js`.

**Don't.**
- Turn `isUnderTest` on, install `window.playwright`, or add a listener, a property or an event on the window or on the DOM of the page.
- Change the signature or the public behaviour of the API for internal convenience.
- Change the order of the checks in `GetShadowRootForBindings`.
- Load the Juggler from a chrome package.
- Change the "JUGGLER <id>" name without a new decision.
