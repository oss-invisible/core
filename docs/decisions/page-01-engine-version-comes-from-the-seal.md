# page-01: the engine is a retail release and its version comes from the seal

**Rule.** A page must see the same browser a retail Firefox of that version shows. The engine is built from one Mozilla release tag, with the repository and changeset of the retail build, and a tree that does not build exactly that release is refused. The version a page can read comes from the seal: the User-Agent is derived from `FIREFOX_UPSTREAM_VERSION`, which is the seal's `upstream_version`. The launch guard compares the `application.ini` version of the engine with the seal and refuses a tree that differs. *Question:* Does the engine build exactly one Mozilla release tag with the retail repository and changeset, and does the launch guard refuse a tree whose `application.ini` version differs from the seal (file:line, test)?
- Lists, pref defaults and web surfaces are checked against the retail of the same version. *Question:* Are lists, pref defaults and web surfaces checked against the retail of the same version (which test, which capture)?
- The seal is the only source of the version for every surface that shows it. *Question:* Does every surface that shows the version, User-Agent included, read it from the seal (`FIREFOX_UPSTREAM_VERSION`, file:line)?

**Enforced by.** `tests/test_seal_engine_guard.py::test_old_engine_under_a_newer_seal_is_refused` and `::test_same_version_different_build_is_refused` fail when an engine whose version or build differs from the seal is accepted. `tests/test_seal_version.py::test_substituted_seal_moves_the_claim_with_the_engine` fails when the User-Agent no longer follows the active seal. `tests/test_profile.py::test_the_windows_claim_has_exactly_one_source_each` fails when the User-Agent, the platform or `oscpu` is written in a second place. `firefox_antidetect_patch: platform/ci/src/scripts/test_check_upstream_source.py` fails when the engine source is not the named retail release.

**Why.** The retail of the same version is the only reference a page can be compared with. A browser that declares a version other than the one it runs is the most serious mismatch there is.

**Files.** `src/invisible_core/seal.py` (`engine_problems`), `src/invisible_core/constants.py` (`FIREFOX_UPSTREAM_VERSION`, `UA_VERSION`, `USER_AGENT`), `src/invisible_core/prefs/__init__.py` (`_NAVIGATOR_OVERRIDES`). The engine side: `firefox_antidetect_patch: UPSTREAM.json`, `firefox_antidetect_patch: platform/release/src/browser/config/upstream_source.txt`, `firefox_antidetect_patch: platform/ci/src/scripts/check_upstream_source.py`.

**Don't.**
- Pin a value taken from another version. *Question:* Is any value pinned from another version (grep result, retail capture version)?
- Declare a version, repository or changeset other than the retail's. *Question:* Is any version, repository or changeset declared other than the retail's (grep result)?
- Add another pref that carries a version number. *Question:* Is there another pref that carries a version number (grep result)?
