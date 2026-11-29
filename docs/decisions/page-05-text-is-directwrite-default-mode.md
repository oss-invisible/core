# page-05: text is DirectWrite of Windows 11, in DEFAULT mode

**Rule.** The reference for text is the system `DWrite.dll` of Windows 11, imitated byte for byte. Text goes through `idwr` on every OS and is never built on FreeType plus HarfBuzz. Metrics and advances come from the tables of the bundled fonts.
- The core declares rendering mode `0` (`DWRITE_RENDERING_MODE_DEFAULT`) in `gfx.font_rendering.cleartype_params.rendering_mode` for every profile. With DEFAULT, DirectWrite chooses the rendering from the text size and the font's `gasp` table. The size is the page's and the font is ours, so no value comes from the host.
- The coverage ladder `zoom.stealth.text.coverage_ladder` is always declared, with endpoints 0 and 255. Each (gamma, contrast) pair has a ladder measured on retail Firefox for Windows. A pair with no measured ladder is refused, never invented.
- The system text quality is declared by the profile in `zoom.stealth.text.system_quality` (ClearType) and is never read from the host with `SystemParametersInfo`.
- The ClearType tuning distribution is not calibrated: all of its mass is on the untuned machine, gamma 1800 and contrast 100, because there is no real data on Windows users.

**Enforced by.** `tests/test_prefs_surface.py::test_the_cleartype_rendering_mode_stays_DEFAULT` fails when the rendering mode is not `0`. `tests/test_prefs_surface.py::test_the_coverage_ladder_is_still_declared_and_has_its_endpoints` fails when the ladder is missing, not monotonic or does not end at 0 and 255. `tests/test_coverage_ladder.py::test_a_key_that_was_never_measured_is_refused` fails when a (gamma, contrast) pair with no measured ladder is accepted. `tests/test_coverage_ladder.py::test_the_text_quality_is_declared_and_only_one_the_engine_reads` fails when the text quality is not one of the values the engine accepts. `tests/test_cleartype_tuning.py::test_the_untuned_machine_is_a_row_and_the_constants_name_it` fails when the untuned machine is not a row of the tuning table. `firefox_antidetect_patch: fingerprint/fonts/metrics/src/gfx/tests/gtest/TestStealthTextQuality.cpp` fails when the engine asks the host for the text quality. `firefox_antidetect_patch: fingerprint/fonts/idwr/src/gfx/idwr/tests/gtest/TestIdwr.cpp` fails when the textures of `idwr` differ from those of DirectWrite.

**Why.** DirectWrite of the system is the rasterizer a retail Firefox for Windows uses. Measured against retail, mode 5 does not match it and mode 0 does. A ladder that was not measured is not reliable. Without the ladder, the number of coverage levels becomes a tell between operating systems.

**Files.** `src/invisible_core/prefs.py` (`_apply_rasterisation`, `_apply_fonts`), `src/invisible_core/_fpforge/profile.py` (`coverage_ladder`), `src/invisible_core/_fpforge/data/coverage_ladders.json`, `src/invisible_core/_fpforge/data/cleartype_tuning.json`, `firefox_antidetect_patch: fingerprint/fonts/idwr/FEATURE.md`, `firefox_antidetect_patch: fingerprint/fonts/metrics/FEATURE.md`, `firefox_antidetect_patch: fingerprint/canvas/text-metrics/FEATURE.md`.

**Don't.**
- Use FreeType plus HarfBuzz as the base of text, or read the text quality from the host.
- Use rendering mode 5, shrink the ladder to make the levels count better, or invent a ladder for a pair that was not measured.
