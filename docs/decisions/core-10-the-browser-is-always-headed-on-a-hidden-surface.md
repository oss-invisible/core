# core-10: the browser is always headed, on a hidden surface

**Rule.** The browser never runs in the native headless mode of Firefox, and it never opens a window on the desktop of the user.
- On Windows it runs on a dedicated Win32 desktop made with `CreateDesktopW`. The name travels only in the launch environment as `INVPW_DESKTOP`, and the spawner sets it in `STARTUPINFO.lpDesktop` for the whole process tree.
- On Linux it runs on a private Xvfb with an auth cookie per session, a display chosen among the free ones, ready when it answers, and `-nolisten tcp`.
- On a Windows virtual desktop with `virtual_display`, `security.sandbox.gpu.level` is 0 and `security.sandbox.content.level` is 4. The workarounds enter with `setdefault`, only with `virtual_display` on win32, and live in the Windows section of `prefs.py` (`_WIN_VIRT_DESKTOP_WORKAROUNDS`).
- Stopping the Xvfb leaves no descriptor and no TCP port.

**Enforced by.** `tests/test_headless.py::test_the_desktop_variable_name_is_a_contract` and `::test_the_desktop_never_touches_the_process_environment` fail when the desktop name moves out of the launch environment. `tests/test_headless.py::test_two_sessions_never_share_a_desktop` fails when two sessions share a desktop. `tests/test_headless.py::test_the_display_is_not_on_the_network`, `::test_xvfb_is_started_off_the_network_and_with_access_control` and `::test_the_display_refuses_a_client_without_the_session_cookie` fail when the Xvfb listens on TCP or accepts a client without its cookie. `tests/test_headless.py::test_no_descriptor_outlives_start_and_stop` and `::test_stop_right_after_start_leaves_nothing_behind` fail when a stop leaves a descriptor or a process. `tests/test_prefs_sections.py::test_the_platform_workarounds_never_take_a_choice_away` fails when a workaround is assigned instead of defaulted.

**Why.** A native headless Firefox has a rendering pipeline a site can measure, and the browser must not open windows on the desktop of the user. The hidden surface is the dedicated desktop, not the headless mode of the engine. The GPU process cannot parent its window across desktops under the default GPU sandbox, so that level is lowered on the virtual desktop. Above content level 4 the content process would go to another window station and the navigation would fail, so the content sandbox must stay on the desktop of the browser.

**Files.** `src/invisible_core/_headless.py`, `src/invisible_core/prefs.py`, `src/invisible_core/environment.py`, `invisible_playwright: src/invisible_playwright/_session.py`.

**Don't.**
- Use the native headless mode of Firefox, write `INVPW_DESKTOP` in `os.environ`, or rename the desktop on one side only.
- Apply `gpu.level` 0 outside the virtual desktop, raise `content.level` above 4, or assign the workarounds with `update` instead of `setdefault`.
