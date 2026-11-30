# core-04: the cache is keyed by the seal, and cleaning touches only the engine

**Rule.** An engine tree lives in a directory named by its seal. State of the machine lives elsewhere.
- The engine lives in `engine_root()/<tag>_<upstream>_<buildid>`, computed by `cache_dir_for_seal()`. `INVISIBLE_PLAYWRIGHT_ENGINE_DIR` overrides the engine root.
- GeoIP, fonts and the state of the machine live in `cache_root()`. `INVISIBLE_PLAYWRIGHT_CACHE_DIR` overrides it.
- A directory of another seal is never served. A flat `<tag>` layout is never served either; it is left in place.
- `clear_cache(tag=None, everything=False)` removes engine trees only. Without arguments it removes the active tag, never the roots and never the state directories.
- `doctor --fix` repairs only the engine cache. It never repairs the Python environment; the install command is printed, not run. An editable install whose source is `unknown` counts as a confirmed editable and blocks the command; only `not-editable` unblocks it.

**Enforced by.** `tests/test_seal_cache.py::test_two_seals_differing_only_in_build_id_never_share_a_directory` and `::test_a_flat_tree_is_not_served` fail when two builds share a directory or a flat tree is served. `tests/test_seal_cache.py::test_clear_cache_removes_engines_only`, `::test_clear_cache_without_a_tag_spares_a_longer_tags_tree` and `::test_clear_cache_with_an_explicit_tag_spares_a_longer_tag_too` fail when cleaning removes more than the engine. `tests/test_engine_store.py::test_engines_go_to_the_store_and_state_to_the_cache`, `::test_a_name_outside_the_state_list_is_refused` and `::test_a_read_only_store_still_takes_the_state_writes` fail when engine and state share a root. `tests/test_doctor_fix.py::test_no_doctor_path_spawns_a_process`, `::test_the_doctor_module_cannot_start_a_process_at_all` and `::test_fix_reports_a_python_package_mismatch_and_never_installs_it` fail when `doctor --fix` installs anything. `tests/test_doctor_fix.py::test_fix_refuses_to_touch_an_editable_core_and_makes_no_install_call` fails when it touches an editable install.

**Why.** Two seals can differ only by the BuildID, and the engine may sit on a read-only path. The same name then means the same content, and the engine can be mounted read-only without blocking the write of fonts. Cleaning the cache must not touch other products, and a local editable install must not be overwritten.

**Files.** `src/invisible_core/download.py`, `src/invisible_core/_geoip_db.py`, `src/invisible_core/_env.py`, `src/invisible_core/environment.py`.

**Don't.**
- Write GeoIP or fonts under `engine_root()`, or build cache directory names by hand.
- Give `clear_cache` a default that deletes everything.
- Install, upgrade or reinstall packages from `doctor`.
