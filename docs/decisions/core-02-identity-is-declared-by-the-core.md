# core-02: the core declares every identity value, the engine reads only the declaration

**Rule.** Every value a page can read about the machine is a field of the core's `Profile`, declared once. The engine invents none and reads none from the host.
- Surfaces that have mirrors read the same pref in every context.
- The Profile always declares `zoom.stealth.screen.width` and `height`, sampled from the seed or fixed by a pin. A missing `taskbar_px` does not refuse the profile: `generate_profile` takes `TASKBAR_PX` from `constants.py`, as it does for `screen_color_depth` and `screen_refresh_hz`. The core adds no other default for a screen value.
- No identity value is read from the machine that runs the session.
- Cookies and storage: `network.cookie.cookieBehavior` is 5 when storage is on and 2 when it is off. `dom.storage.enabled` declares storage and `zoom.stealth.storage.quota_mb` its quota. The persona's cookies are made in the core by `persona_cookies`; the wrapper makes none.
- Audio: `zoom.stealth.audio.sample_rate`, `output_latency_ms`, `max_channel_count` and `fp_noise` are declared. The engine computes the audio graph.
- Desktop: scrollbars, drag threshold, accessibility, colours, certificates and text scale are the `desktop.*` fields and `text_scale` of the Profile, applied by `_apply_desktop` and `_apply_theme`.
- Seeds: a new field of a persona's `from_seed` is drawn last, and a new generator draws from its own stream, `sub_seed(session_seed, name)`. `take_session_motion` removes the seed from the launch dict before `user.js` is written.

**Enforced by.** `tests/test_profile.py::test_only_the_desktop_group_carries_dataclass_defaults` fails when a group other than the desktop one carries a second copy of a value as a dataclass default. `tests/test_profile.py::test_no_profile_constant_is_shadowed_by_the_sampler_s_locked_dict` fails when a constant and the sampler declare the same value twice. `tests/test_the_desktop_is_declared.py::test_the_desktop_defaults_are_their_only_copy` and `::test_both_builds_write_the_same_theme_and_desktop_byte_for_byte` fail when a desktop value has a second copy or differs by platform. `tests/test_the_hosts_moz_variables_do_not_reach_the_engine.py::test_the_theme_of_the_host_does_not_reach_the_engine` fails when a host value reaches the engine. `tests/test_sampling_data_invariants.py::test_the_available_screen_rect_matches_what_the_engine_computes` and `tests/test_sampler.py::test_forge_sample_avail_h_defaults_to_h_minus_the_taskbar_when_missing` fail when the taskbar height stops coming from one constant. `tests/test_persona_cookies.py::test_same_persona_same_content` fails when the cookies of a persona change. `tests/test_prefs.py::test_the_storage_quota_is_a_value_firefox_can_actually_report` fails when the quota is not a value Firefox can report. `tests/test_a_hand_waits_before_it_presses.py::test_the_existing_hand_of_a_seed_does_not_move` fails when a new draw moves the persona of an existing seed.

**Why.** One place decides the identity, so it can be inspected and is the same on every build.

**Files.** `src/invisible_core/_fpforge/profile.py`, `src/invisible_core/prefs.py`, `src/invisible_core/_cookies.py`, `src/invisible_core/juggler/_behaviour.py`, `src/invisible_core/juggler/instance.py`, `src/invisible_core/constants.py`, `firefox_antidetect_patch: fingerprint/audio/noise/FEATURE.md`.

**Don't.**
- Put an identity value only in the engine or in a scattered pref, copy it into a default, or add a screen default in the core beyond `taskbar_px`, `screen_color_depth` and `screen_refresh_hz` of `generate_profile`.
- Declare `cookieBehavior` 0, or make cookies in the wrapper. A retail Firefox runs with 5, and 0 changes the order of the HTTP headers.
- Set a desktop value by hand in the engine or in a pref the Profile does not govern, or declare audio graph samples.
- Insert a draw in the middle of a persona's `from_seed`, or write the seed into `user.js`.
