# core-07: prefs are written to user.js before the start, from one composition

**Rule.** The prefs of a session are written once, as a file, before the engine starts, by one writer and one composer.
- `write_user_js` in `launch.py` is the only writer. It writes `user.js` in bytes, with pure LF, no header, in dict order, rewritten from scratch at every launch.
- The allowed types are bool, int and str. A float is written as a quoted string by `_pref_literal`. Any other type is refused.
- `compose_session_prefs` in `prefs.py` is the only composition. `get_default_stealth_prefs` and the wrapper with `headless=False` both use it. The order is: proxy; then occlusion, focus and usage ping with `setdefault`; then humanize with `update`, which wins over `extra_prefs`; then `show_cursor`, always written.
- `translate_profile_to_prefs` writes only the fingerprint, not the whole session.
- The base prefs are in `_BASELINE` and are applied first.
- On headless Windows the dicts of the helper and of the wrapper differ by `_WIN_VIRT_DESKTOP_WORKAROUNDS`; this is intended. Hiding the surface belongs to the caller.

**Enforced by.** `tests/test_launch.py::test_write_user_js_float_is_quoted`, `::test_write_user_js_writes_lf_bytes_in_insertion_order`, `::test_write_user_js_refuses_a_type_firefox_has_no_pref_for` and `::test_write_user_js_creates_dir_and_overwrites` fail when the file format, the key order, the type rule or the rewrite changes. `tests/test_prefs.py::test_no_pref_is_emitted_as_a_python_float` fails when a bare float reaches the prefs. `tests/test_prefs_composition.py::test_the_two_core_paths_compose_the_same_prefs` fails when the direct launch and the public helper compose different prefs. `tests/test_prefs_composition.py::test_extra_prefs_beat_the_crash_prefs_and_humanize_beats_extra_prefs` and `tests/test_prefs_sections.py::test_the_pipeline_runs_the_overlay_last` fail when the order of the layers changes. `tests/test_prefs_sections.py::test_the_platform_workarounds_never_take_a_choice_away` fails when a workaround overwrites a value an earlier layer chose. `tests/test_pref_types.py::test_every_declared_pref_has_the_type_the_engine_reads_and_a_reader` fails when a declared pref has a type the engine does not read.

**Why.** Prefs set at run time give different results from one launch to the next, and `Browser.enable` does not accept prefs. The direct launch and the wrapper must produce the same prefs, and several layers write the same keys. A fixed order and one composer make the final value of each key deterministic, and the profile identical and checkable byte for byte at every launch.

**Files.** `src/invisible_core/launch.py`, `src/invisible_core/prefs.py`, `src/invisible_core/_headless.py`.

**Don't.**
- Pass `userPrefs` to `Browser.enable`, write bare floats, sort the keys, or set a pref at run time.
- Add a second composer, declare a pref again to win over the order, or write the whole session in `translate_profile_to_prefs`.
