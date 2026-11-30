# page-06: fonts come only from the bundle, always on

**Rule.** The font bundle is always active. The font list a page sees is built from the bundle manifest and has no family from the host. The engine reads the manifest from the environment variable `STEALTHFOX_FONT_MANIFEST`, then from the pref `zoom.stealth.fonts.manifest`, then from the packaged file. `x-math` resolves to Cambria Math and `system-ui` always resolves to Segoe UI. *Question:* Is the font bundle always active, and is the list a page sees built from the manifest with no host family, read from `STEALTHFOX_FONT_MANIFEST`, then the pref, then the packaged file (file:line, test)?
- `_apply_fonts` always writes `zoom.stealth.text.coverage_ladder`. When the profile carries a manifest, it also writes `zoom.stealth.fonts.manifest`, and the engine prefers it to its own copy. *Question:* Does `_apply_fonts` always write `zoom.stealth.text.coverage_ladder` and write `zoom.stealth.fonts.manifest` when the profile has a manifest (file:line, test)?
- `FONT_MANIFEST` in the core and `bundle-fonts.list` in the engine are the same document, byte for byte. A change goes into both copies. *Question:* Are `FONT_MANIFEST` in the core and `bundle-fonts.list` in the engine the same document byte for byte (sha256 of both)?

**Enforced by.** `tests/test_prefs_surface.py::test_the_two_manifest_copies_are_byte_identical` fails when `FONT_MANIFEST` and the engine's `bundle-fonts.list` differ. `tests/test_prefs_surface.py::test_the_font_manifest_travels_with_the_profile` fails when the manifest is missing from the profile or from the prefs. `tests/test_prefs_surface.py::test_the_manifest_is_ascii_and_carries_no_control_bytes` fails when the manifest is not plain ASCII text. `firefox_antidetect_patch: fingerprint/fonts/font-list/src/gfx/tests/gtest/TestStealthFcFontList.cpp` fails when the engine's font list is not the bundle.

**Why.** A list of system fonts is a value of the machine. The list must come only from the bundle, so it is the same on every host.

**Files.** `src/invisible_core/prefs.py` (`_apply_fonts`), `src/invisible_core/_fpforge/profile.py` (`FONT_MANIFEST`), `src/invisible_core/launch.py` (`build_launch_env`), `src/invisible_core/environment.py` (`FONT_MANIFEST`), `firefox_antidetect_patch: fingerprint/fonts/bundle/FEATURE.md`, `firefox_antidetect_patch: fingerprint/fonts/bundle/src/browser/fonts/bundle-fonts.list`, `firefox_antidetect_patch: fingerprint/fonts/font-list/FEATURE.md`.

**Don't.**
- List the system fonts. *Question:* Are the system fonts listed anywhere (grep result, test)?
- Count on a manifest hash in the seal: the seal carries none, and no check at launch compares the two copies. *Question:* Does any doc or code count on a manifest hash in the seal or on a launch check that compares the two copies (grep result)?
