# core-01: the seal is the one source of the engine's identity

**Rule.** `src/invisible_core/seal.json` says which engine build the core expects. The core derives every engine fact from it and from nothing else.
- `seal.json` is generated at build by `make_seal.py` in the patch series. Nobody edits it by hand.
- `constants.py` takes the version, build id, digest, archive name, binary name, User-Agent and source commit from `active_seal()`. The archive name comes from `seal.asset_for(platform, machine)`.
- The reader accepts schema 2 only, and the legs linux x86_64 and win32 x86_64. A win32 arm64 host runs the win32 x86_64 asset (the operating system emulates it). A seal that names a linux arm64 asset is still readable; on a host with no asset the refusal names the last release that has one.
- An unknown schema or leg is refused, and the message names what the reader cannot read. There is no silent fallback.
- Version, BuildID, Milestone and the Juggler markers of an engine tree agree with the seal. The legs agree on the Version only: each asset carries its own BuildID. The layouts omni.ja, loose and none are all read. At runtime at least 2 of the 4 marker paths must carry a marker; `make_seal.py` requires all 4.
- `INVISIBLE_SEAL_FILE` replaces the active seal; it is not an off switch, and the replacement drives the User-Agent too. `active_seal()` reads it on every call and says on stderr that a substituted seal is in effect. Guard functions such as `verify_engine` take the seal as an explicit argument.
- `python -m invisible_core seal --binary` writes a seal for a given engine tree.

**Enforced by.** `tests/test_seal_version.py::test_packaged_seal_schema_is_the_one_this_core_understands` and `::test_the_packaged_seal_carries_a_build_id_per_leg` fail when the packaged seal has another schema or a leg without its own build id. `tests/test_seal_version.py::test_the_public_version_is_the_derived_one` fails when the public version is not the seal's. `tests/test_seal_version.py::test_substituted_seal_moves_the_claim_with_the_engine` and `::test_substituted_seal_cannot_be_used_to_download_a_foreign_build` fail when `INVISIBLE_SEAL_FILE` turns the seal off or downloads another build. `tests/test_seal_engine_guard.py::test_a_schema_1_seal_is_refused_with_a_reason`, `::test_marker_erosion_is_tolerated_down_to_two_of_four` and `::test_a_loose_juggler_tree_is_read_not_refused` fail when the reader accepts another schema, changes the marker threshold or refuses a layout it should read. `tests/test_juggler_contract.py::test_the_two_thresholds_are_different_on_purpose_and_stay_where_they_are` pins the runtime threshold at 2 of 4. `tests/test_emulated_legs.py::test_a_windows_arm64_host_gets_the_x86_64_asset`, `::test_an_old_seal_with_a_linux_arm64_asset_still_gives_it` and `::test_a_linux_arm64_host_on_a_seal_without_it_is_told_where_to_stay` fail when the leg rules change. `tests/test_constants.py::test_archive_name_arm64_follows_the_seal` fails when the archive name is not read from the seal.

**Why.** One file says which engine is expected, so the tag, the version and the BuildID cannot diverge. An explicit refusal prevents a silent fallback onto a wrong engine. Two thresholds are deliberate: the producer looks at an archive it just built, the runtime looks at a user's extracted tree, and a stricter runtime rule would turn a cosmetic upstream rename into a launch refusal on every machine.

**Files.** `src/invisible_core/seal.json`, `src/invisible_core/seal.py`, `src/invisible_core/constants.py`, `src/invisible_core/__main__.py`, `firefox_antidetect_patch: platform/ci/src/scripts/make_seal.py`.

**Don't.**
- Write the tag, version, BuildID or archive name as a literal in the core or in a consumer; the exact core pin in the wrapper is the one exception.
- Treat a textual marker as a signature, or treat omni.ja alone as proof of provenance.
- Add a silent fallback for an unknown schema or leg, treat emulation as a looser check, or add linux arm64 to the reader.
- Use `INVISIBLE_SEAL_FILE` to skip a check, or make the seal a module-level default.
