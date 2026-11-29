# core-06: one direct launch path, with a complete process environment

**Rule.** The core has one way to build a direct launch, and its steps run in a fixed order.
- `build_launch_plan` runs `ensure_binary`, the geo resolution, the profile, the prefs, `user.js`, the environment and the argv, in that order.
- With a concrete proxy it raises `ValueError` before the geo step. The proxy goes only through the command `Browser.setBrowserProxy` on the pipe.
- The argv of the plan is built from zero: binary, `-no-remote`, `-profile`, then the caller's `extra_args`, then the url if one is given. The default url is empty. An explicit url turns off about:home and the start-up calls to the account and add-on services.
- `-silent` (no window at start; Juggler opens the first one) is not in the plan's argv. `launch` in `src/invisible_core/juggler/connection.py` appends it at every launch, after `-juggler-pipe` and the extra arguments.
- A named `env=` is the whole environment. `launch` composes the environment of the engine from `os.environ` when `env` is `None`, and from the given `env` otherwise. The product passes a complete environment through the wrapper's `build_env`.
- `build_launch_env` always sets `MOZ_ENABLE_WAYLAND=0` and `GDK_BACKEND=x11`, on every platform. The engine reads these variables before `user.js` exists, and one environment for both builds cannot diverge.
- The environment of the engine is filtered when it is born: the host's `MOZ_*` variables, GL and toolkit families, scale, theme, zone and language do not reach it.

**Enforced by.** `tests/test_launch.py::test_build_launch_plan_writes_userjs_env_and_argv` fails when the plan's argv gains a default url or another argument. `tests/test_launch.py::test_every_session_declares_the_x11_backend` fails when the backend becomes platform-dependent or the host's choice survives. `tests/test_launch.py::test_the_launch_writes_no_tz` fails when the launch writes a time zone into the environment. `tests/test_proxy.py::test_the_direct_launch_REFUSES_a_proxy_instead_of_inventing_a_road` and `::test_the_direct_launch_without_a_proxy_is_untouched` fail when the direct launch accepts a proxy or refuses `direct://`. `tests/test_the_environment_of_the_engine_is_born_filtered.py::test_the_host_of_this_process_does_not_reach_the_engine`, `::test_the_environment_a_client_names_does_not_reach_the_engine` and `::test_composing_twice_is_composing_once` fail when a host variable reaches the engine or the composition is not idempotent. `tests/test_the_hosts_moz_variables_do_not_reach_the_engine.py::test_a_moz_variable_of_the_host_does_not_reach_the_engine` and `::test_the_display_of_a_session_is_not_a_family_variable` fail when a `MOZ_*` or toolkit variable of the host passes through.

**Why.** Several launch paths would give several sequences, and the launch needs its steps in a precise order. Without `SYSTEMROOT`, `PATH` and `TEMP` every HTTP navigation fails on Windows, and the desktop of the host must not choose the graphic backend. One path makes the plan the same for every caller.

**Files.** `src/invisible_core/launch.py`, `src/invisible_core/environment.py`, `src/invisible_core/_engine_env.py`, `src/invisible_core/juggler/connection.py`, `invisible_playwright: src/invisible_playwright/launcher.py`, `invisible_playwright: src/invisible_playwright/_session.py`.

**Don't.**
- Rebuild the sequence by hand in a caller, pass `binary_ver` when it is not needed, or add a default `about:blank`.
- Pass a partial `env=`.
- Put the graphic backend in a per-platform branch, or move to Wayland without a measurement.
