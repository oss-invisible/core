# core-08: the product baseline and the session baseline are declared by the core

**Rule.** What a user who already started the browser has is declared in `user.js` before the first window exists, and it is the same for every session.
- Product baseline: `browser.preonboarding.enabled` is false, `termsofuse.acceptedVersion` is 4, and the acceptance date is fixed. The launch accepts the Terms of Use as a real user does.
- Safe Browsing stays on, with the key of Mozilla declared by the pref `zoom.stealth.apikey.google_safebrowsing`. Of the `browser.safebrowsing.*.enabled` prefs the core writes only `browser.safebrowsing.downloads.remote.enabled`, as False. The others are not set, so the engine keeps retail's default.
- Session baseline: `compose_session_prefs` sets `toolkit.startup.max_resumed_crashes` to -1 and `browser.sessionstore.resume_from_crash` to false, only if absent and only with `survive_hard_kill` (`build_launch_plan` turns it on).
- `widget.windows.window_occlusion_tracking.enabled` and `zoom.stealth.widget.occlusion_tracking.enabled` are False in every session, and `zoom.stealth.focus.ignore_os_deactivation` is set. All use `setdefault`: an explicit value of the caller wins.
- `dom.file.createInChild` stays True and `browser.translations.enable` is False. The cursor follows `DEFAULT_SHOW_CURSOR`.

**Enforced by.** `tests/test_first_run_is_declared.py::test_always_emitted_and_equal_on_win32_and_linux`, `::test_declared_in_the_baseline_not_by_a_platform_table` and `::test_the_acceptance_is_still_valid_for_the_engines_firefox` fail when the first-run declaration is missing, differs by platform or is not valid for the engine's Firefox. `tests/test_launch.py::test_build_launch_plan_writes_userjs_env_and_argv` fails when the hard-kill prefs are not written by a plan. `tests/test_prefs_composition.py::test_the_hard_kill_prefs_can_be_overridden_by_the_caller` and `::test_extra_prefs_beat_the_crash_prefs_and_humanize_beats_extra_prefs` fail when a caller's value stops winning. `tests/test_headless.py::test_occlusion_tracking_is_off_for_every_session` and `::test_occlusion_is_one_decision_for_both_engines` fail when the occlusion prefs change. `tests/test_prefs_sections.py::test_uploading_a_real_file_is_allowed_by_the_parent_process` fails when `dom.file.createInChild` is not True. `tests/test_pref_types.py::test_every_declared_pref_has_the_type_the_engine_reads_and_a_reader` fails when a baseline pref has a wrong type. In the patch series, `firefox_antidetect_patch: tools/tests/test_first_run_is_the_cores.py` fails when a hook patch touches these prefs.

**Why.** Terms of Use, data reporting and Safe Browsing are decisions of the product, not of the engine, and they show on the first window. This is the permanent baseline of a user who is already set up, and retail uses the same service. A forced close does not show the Safe Mode dialog, an automated browser does not read as hidden, and uploads and the page keep working. The start-up cost of the acceptance is realistic.

**Files.** `src/invisible_core/prefs.py`, `src/invisible_core/launch.py`, `firefox_antidetect_patch: tools/tests/test_first_run_is_the_cores.py`, `firefox_antidetect_patch: stillborn/api-keys/src/toolkit/components/urlformatter/StealthApiKeys.sys.mjs`.

**Don't.**
- Touch these prefs in `hooks.patch`, skip the acceptance to lower the start-up CPU, leave the key empty, or turn Safe Browsing off.
- Count a forced close as a crash, turn the occlusion tracker on by default, set `createInChild` to False, or overwrite an explicit value of the caller.
- Expect this to fix the stall of `enumerateDevices()`: it reduces the loss of focus between sessions and nothing more.
