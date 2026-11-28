# page-10: navigator, hardware and theme come from the persona

**Rule.** The platform (`Win32`), `oscpu` and the User-Agent are declared by pref, so a page sees Windows whatever the host is.
- The User-Agent is derived from `FIREFOX_UPSTREAM_VERSION` and is the same on Windows and Linux. Four built-in overrides fix `general.useragent.override`, `general.platform.override`, `general.oscpu.override` and `general.appversion.override`. The build ID stays the one compiled into the engine.
- Only surfaces a page can read are declared. Surfaces Gecko already closes by itself, and values equal to stock (for example media features such as `color-gamut`, `dynamic-range` and `overflow-block`), are not declared.
- `hardwareConcurrency` comes from `zoom.stealth.hw_concurrency`, in workers too. The `navigator.storage.estimate` quota comes from the profile (`storage_quota_mb`, 10 GiB, the cap Firefox itself applies). Eviction follows Mozilla's limits and is not masked.
- Touch is one declaration for three surfaces. `zoom.stealth.max_touch_points`, `dom.w3c_touch_events.enabled` (never `2`, which asks the host) and the `pointer` and `any-pointer` pair (`zoom.stealth.pointer.primary` and `.all`) are written together, from the touch point count. `zoom.stealth.max_touch_points` applies only to non-system content, with the engine on.
- `webgl.msaa-samples` is `4` and `webgl.msaa-force` is true on both platforms. The count is never sampled by GPU class.
- The theme is declared. `_palette_prefs` writes `ui.<name>` from the light record and `ui.<name>.dark` from the dark record, for every persona and both colour schemes. The theme also writes `ui.systemUsesDarkTheme` and `layout.css.prefers-color-scheme.content-override`. Every line of `desktop.palette` has the form `ui.<name>|light|dark`, with the dark part optional. A line of another form is refused.

**Enforced by.** `tests/test_profile.py::test_the_windows_claim_has_exactly_one_source_each` fails when the platform, `oscpu` or User-Agent comes from a second source. `tests/test_prefs.py::test_the_three_touch_surfaces_come_from_one_declaration` fails when the three touch surfaces disagree. `tests/test_prefs.py::test_the_storage_quota_is_a_value_firefox_can_actually_report` fails when the quota is a value Firefox cannot report. `tests/test_prefs.py::test_msaa_is_4_and_not_pinnable` and `::test_msaa_on_linux_is_what_windows_emits` fail when the MSAA count is not `4` on both platforms. `tests/test_prefs.py::test_the_palette_of_both_schemes_is_declared_for_every_persona` and `::test_every_dark_name_overrides_a_light_one` fail when a persona lacks a palette for a scheme. `tests/test_the_desktop_is_declared.py::test_a_malformed_palette_record_is_refused` fails when a `desktop.palette` line of another form is accepted. `tests/test_prefs_sections.py::test_the_theme_moves_the_os_flag_and_not_the_palette` fails when the theme writes the wrong prefs. `tests/test_prefs_surface.py::test_the_undeclared_screen_prefs_stay_out` fails when a pref the engine does not read is emitted.

**Why.** A page must see one Windows platform that is the same on every machine. Three touch surfaces that disagree are a signal. The quota cap is Mozilla's, so the disk size never reaches the page. Without a dark record the engine would show the host's colours in the dark scheme.

**Files.** `src/invisible_core/prefs.py` (`_NAVIGATOR_OVERRIDES`, `_apply_hardware`, `_apply_theme`, `_palette_prefs`), `src/invisible_core/constants.py` (`USER_AGENT`, `PLATFORM_OVERRIDE`, `OSCPU_OVERRIDE`, `APPVERSION_OVERRIDE`), `src/invisible_core/_fpforge/profile.py`, `firefox_antidetect_patch: fingerprint/hardware/profile/FEATURE.md`, `firefox_antidetect_patch: fingerprint/hardware/storage-quota/FEATURE.md`.

**Don't.**
- Rewrite the User-Agent by hand, derive the platform or `oscpu` from the machine, or override the build ID.
- Write only one of the three touch surfaces, mask eviction, or sample MSAA by GPU class.
- Declare `-moz-platform`, the build ID, a surface Gecko already closes, or a feature identical to stock.
- Accept a `desktop.palette` line of another form.
