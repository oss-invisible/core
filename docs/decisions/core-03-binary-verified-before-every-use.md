# core-03: the binary is downloaded from the seal and verified before every use

**Rule.** The seal is the only source of trust for the engine binary. An engine the core chooses is always verified before it runs.
- `ensure_binary` downloads the archive of the sealed tag from `RELEASE_URL_TEMPLATE` and checks the SHA-256 the seal declares. The client does not use `checksums.txt`; that file is for people.
- The archive is extracted into a temporary directory and moved with `os.replace` only after the check. A mismatch is an error.
- `ensure_binary` refuses any tag the active seal does not name. If `version` is given, it is the sealed tag.
- `verify_engine` runs on every cache hit, every download, every adoption of a tree and in the status check. The process starts only from the path `os.path.realpath` returns. A path the caller hands in as `binary_path` is checked by the caller: the wrapper does it in `_engine.py`, and `build_launch_plan` of the core does not.
- A tree already in the seal's directory is adopted (and stamped) only if `verify_engine` recognises it as the sealed one and, where the seal has an omni.ja digest, the digest matches. A tree that does not match is left untouched.
- A tag below `OLDEST_PUBLISHED_TAG_NUMBER` gets a message with the tag, the cause and the upgrade command. A current tag with a missing asset is reported as a fault, not blamed on the pin.
- A local seal without assets, and darwin, are refused before any network or cache access. There is no list of broken versions: a superseded build is a build no seal names.
- The token comes from `STEALTHFOX_GITHUB_TOKEN`, then `GITHUB_TOKEN`. If either is set, the asset is always resolved through the API, even on the public repo.

**Enforced by.** `tests/test_seal_download.py::test_payload_that_is_not_the_sealed_bytes_is_refused` and `::test_an_engine_that_is_not_the_sealed_build_is_refused_after_download` fail when a download is trusted without the seal's digest or build. `tests/test_seal_download.py::test_the_download_path_never_installs_anything` fails when the download installs packages. `tests/test_seal_download.py::test_unsupported_platform_raises_before_any_network` and `::test_ensure_binary_refuses_macos` fail when a refusal comes after network access. `tests/test_seal_download.py::test_a_retired_engine_tag_says_so_instead_of_reporting_a_bare_404` and `::test_a_current_tag_missing_its_asset_is_NOT_blamed_on_the_pin` fail when the two messages swap. `tests/test_seal_cache.py::test_pin_to_another_tag_is_refused_without_touching_the_network`, `::test_a_matching_stamp_does_not_bypass_the_engine_check`, `::test_half_extracted_tree_is_never_reused` and `::test_recut_payload_under_the_same_tag_is_not_adopted` fail when a cached tree is served without the check. `tests/test_seal_cache.py::test_verify_engine_hands_back_where_the_file_really_is` and `::test_a_warm_cache_hit_hands_back_the_real_path` fail when the process could start from a path other than the resolved one. `tests/test_download.py::test_github_token_stealthfox_wins`, `::test_github_token_falls_back_to_github_token` and `::test_resolve_asset_url_private_uses_api_with_token` fail when the token order or the API route changes.

**Why.** An archive must not reach the cache before it is checked, and a tree in the cache can be replaced after it was extracted. A route that skips the check would start an unsealed engine. The seal decides on the payload; the server does not.

**Files.** `src/invisible_core/download.py`, `src/invisible_core/constants.py`, `src/invisible_core/launch.py`, `src/invisible_core/seal.py`, `src/invisible_core/environment.py`, `invisible_playwright: src/invisible_playwright/_engine.py`.

**Don't.**
- Extract into the final directory, trust a checksum downloaded on the side, or install packages at runtime.
- Skip the check for a cache that is already there, launch the unresolved path, or start an engine the core chose without `verify_engine`.
- Keep a list of broken versions, restore a retired asset to make an old pin work, or use a local seal to look for a download.
- Leave `GITHUB_TOKEN` in the environment if the direct route is wanted.
