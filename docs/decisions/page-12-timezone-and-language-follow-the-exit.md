# page-12: timezone and language follow the exit, network calls follow retail

**Rule.** The profile must agree with the exit IP of the session. `timezone='auto'` and `locale='auto'` resolve from the exit IP, with or without a proxy.
- One decision, in `prepare_session_geo`, fixes the timezone, the exit IP and the language in the same round. Behind a proxy the IP that was already discovered is reused; the IP is never changed.
- The timezone has one source: `juggler.timezone.override` is the timezone of the session. A context that declares its own timezone with the Juggler command `Browser.setTimezoneOverride` replaces it for itself (`src/invisible_core/juggler/instance.py`). `juggler.locale.override` and `intl.accept_languages` are written together.
- A missing timezone, or one that is not an IANA zone the engine can open, is refused. `get_default_stealth_prefs` raises when the timezone does not resolve.
- The timezone and the language apply the same way to a window, a Worker, a ServiceWorker and a Worklet.
- The core never writes the `TZ` variable, and the zone and language of the host never reach the engine.
- The observer is the network. The test is whether the call or the bytes on the wire can be named, that is, the HTTPS requests to specific hosts. If the retail Firefox contacts an endpoint, the product contacts it too, even when that call is not the cause of the defect being fixed.

**Enforced by.** `tests/test_prefs.py::test_a_missing_timezone_is_refused_not_left_to_the_host` and `tests/test_prefs_sections.py::test_a_zone_the_engine_cannot_open_is_refused` fail when a missing or unknown zone is accepted. `tests/test_geo.py::test_the_public_prefs_helper_declares_the_exits_zone_by_default` fails when the public helper declares no zone. `tests/test_geo.py::test_resolve_no_proxy_failure_raises_instead_of_using_the_host_zone` fails when a failed lookup falls back to the host zone. `tests/test_session_locale.py::test_prepare_session_geo_decides_the_language_with_one_discovery` fails when the exit is asked more than once. `::test_an_australian_egress_is_one_language_end_to_end` and `::test_every_tag_shaped_pref_agrees_with_the_list_navigator_reports` fail when the language prefs disagree. `tests/test_launch.py::test_the_launch_writes_no_tz` fails when the launch writes `TZ`. `tests/test_the_hosts_moz_variables_do_not_reach_the_engine.py::test_the_zone_and_the_language_of_the_host_do_not_reach_the_engine` fails when the zone or language of the host reaches the engine.

**Why.** Timezone and language must come from the same network exit as the session. A call that retail makes and the product does not is a difference the network can observe.

**Files.** `src/invisible_core/_geo.py` (`prepare_session_geo`), `src/invisible_core/_locale.py`, `src/invisible_core/config.py`, `src/invisible_core/prefs.py` (`_apply_locale`, `juggler.timezone.override`), `src/invisible_core/juggler/instance.py`, `firefox_antidetect_patch: fingerprint/locale-time/session-declaration/FEATURE.md`, `firefox_antidetect_patch: fingerprint/locale-time/timezone/FEATURE.md`, `firefox_antidetect_patch: fingerprint/locale-time/language/FEATURE.md`.

**Don't.**
- Use the timezone or the language of the host, set the `TZ` variable, or change the IP behind a proxy.
- Remove a call of the retail because the defect being fixed does not need it.
