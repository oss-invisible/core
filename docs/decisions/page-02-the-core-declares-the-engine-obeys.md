# page-02: the core declares finite-domain values, the engine obeys

**Rule.** Lists, codecs, graphics outcomes, fonts and the screen have a finite, known domain. The core declares them for every session, and the engine holds no compiled default for them. With the engine on, a missing declaration makes the engine refuse to run. Values with an infinite domain (math functions, text of free size) are not tabulated and stay on the engine's normal path.
- A pref is declared once. Where Mozilla already declares a pref and its value must change, the change is made on Mozilla's own line, marked `STEALTH-HOOK`. Our files declare only prefs Mozilla does not have.
- Three keys (`zoom.stealth.apikey.google_location_service`, `zoom.stealth.apikey.google_safebrowsing`, `zoom.stealth.apikey.mozilla`) are declared in `_BASELINE` with Mozilla's own values, byte for byte. Without a declaration a provider stays off. No key is generated or invented.

**Enforced by.** `tests/test_pref_types.py::test_every_declared_pref_has_the_type_the_engine_reads_and_a_reader` fails when the core declares a pref the engine does not read, or with the wrong type. `tests/test_prefs_surface.py::test_every_stealth_pref_emitted_is_one_the_binary_reads` fails when a `zoom.stealth.*` pref of the core has no reader in the engine. `tests/test_brand_prefs_are_the_cores.py::test_every_pref_the_brand_moves_is_decided_by_the_core_or_carried_by_the_engine` fails when a pref that depends on the brand is declared in neither place, or a value differs from the official one. `firefox_antidetect_patch: platform/prefs/src/modules/libpref/test/test_stealth_prefs_declared_once.py` fails when a pref of ours is declared twice. `firefox_antidetect_patch: platform/declaration-gate/src/gfx/thebes/gtest/TestStealthGfxFeatureStatus.cpp` fails when the engine serves a graphics decision without its declaration.

**Why.** The engine must not decide a value that the identity has to fix. A value declared twice is decided by file load order, and Mozilla can change that order. A value Mozilla computes may change between versions. The browser's providers read keys the profile declares.

**Files.** `src/invisible_core/prefs.py` (`_BASELINE`), `firefox_antidetect_patch: platform/declaration-gate/FEATURE.md`, `firefox_antidetect_patch: platform/prefs/FEATURE.md`.

**Don't.**
- Leave the engine a default for a value the core declares, or build a table for a value with an infinite domain.
- Invent an API key.
- Declare a pref again to win on load order, or add hooks at the end of the pref files.
