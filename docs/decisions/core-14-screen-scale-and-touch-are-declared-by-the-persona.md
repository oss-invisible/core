# core-14: screen, scale and DPR are declared by the persona, with coherent touch

**Rule.** The screen, the scale and the touch story of a session are values of the persona, declared once. None comes from the machine.
- `zoom.stealth.screen.*` (width, height, frame_border, maximized_ui, popup_ui, popup_position, `avail_device_*`, `device_*`) and `zoom.stealth.screen.color_depth` are declared.
- The DPR comes from `screen.dpr` of the persona. The core writes it as `layout.css.devPixelsPerPx` from the persona and from nothing else. The engine refuses a CSS scale that differs from the declared one, and a missing one.
- The screen width for a scale equals the width of the work area in device pixels, within one pixel.
- `zoom.stealth.hw_concurrency` and `layout.frame_rate` (from `screen.refresh_hz`) follow the same rule.
- Touch: `zoom.stealth.max_touch_points` drives three surfaces together: `navigator.maxTouchPoints`, the Touch interfaces (`dom.w3c_touch_events.enabled`, 1 or 0, never 2) and `any-pointer: coarse` (`zoom.stealth.pointer.all`). 0 is a desktop with a mouse; above 0 is a touch laptop on all three.
- `HardwareProfile.max_touch_points` is sampled by `derive_max_touch_points(gpu_class, seed)`, from a pool weighted by GPU class, with its own RNG stream named `max_touch_points:<seed>`. It does not move the draws of the following fields. A touch persona is a change of the data file only, with no rebuild of the engine.

**Enforced by.** `tests/test_screen_dpr_pool.py::test_every_sampled_scale_has_its_frame_and_prefs` fails when a sampled scale does not translate into the DPR pref and the screen width of its persona. `tests/test_screen_dpr_pool.py::test_1080p_panels_follow_the_fleet_scale_mix` fails when the scale mix of the pool changes. `tests/test_prefs.py::test_the_three_touch_surfaces_come_from_one_declaration` fails when one of the three touch surfaces is declared apart. `tests/test_prefs.py::test_a_touch_persona_ships_from_the_data_file_with_no_pin` fails when a touch persona needs more than the data file. `tests/test_sampler.py::test_max_touch_points_is_drawn_and_is_stable_for_a_seed`, `::test_changing_the_touch_table_moves_the_field_AND_NOTHING_ELSE` and `::test_the_touch_table_covers_every_gpu_class_and_sums_to_one` fail when the draw is not stable, moves other fields, or leaves a GPU class uncovered. `tests/test_pin_surface.py::test_every_pinnable_key_reaches_the_browser_or_says_why` fails when a declared key does not reach the browser. In the patch series, `firefox_antidetect_patch: platform/declaration-gate/src/gfx/thebes/gtest/TestStealthScaleDeclaration.cpp` fails when the engine accepts another scale.

**Why.** These are values of the declared persona, not of the machine, and forcing the scale with a pref gives an incoherent window: a scale forced over a persona declared at another scale gives an `innerWidth` wider than the window. One declaration avoids contradictions between the touch surfaces.

**Files.** `src/invisible_core/prefs.py`, `src/invisible_core/_fpforge/_sampler.py`, `src/invisible_core/_fpforge/data/cpt_touch_given_class.json`, `firefox_antidetect_patch: platform/declaration-gate/FEATURE.md`, `firefox_antidetect_patch: platform/declaration-gate/src/gfx/thebes/gtest/TestStealthScaleDeclaration.cpp`, `firefox_antidetect_patch: fingerprint/hardware/profile/hooks.patch`.

**Don't.**
- Force the DPR with `layout.css.devPixelsPerPx` outside the persona, or leave the screen, the colour depth or the concurrency to the compiled defaults.
- Use a literal value or a fixed floor for the touch points, or declare the three touch surfaces separately.
