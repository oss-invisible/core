"""The environment of the engine's process: what the host's does not carry, and what the core writes.

ONE composition, at the lowest place the environment of the process is born (`juggler.connection.launch`),
and again, idempotently, in `launch.build_launch_env` for the callers that start the binary themselves. A
caller that hands an environment to a launch (the served path, a persistent context, an A/B harness) hands
it as raw material: whatever it carries of the host's, `MOZ_*`, the GL and toolkit families, the zone and
the language, does not reach the engine, and what the core declares is written over it.

The lists are `environment`'s (`HOST_FAMILIES`, `HOST_NAMES`, `FAMILIES_PASSED`). What the core writes of the toolkit
(the theme, the input method, the configuration directories, the session bus) and where the engine keeps its local
application data is `away_from_the_host`.
"""
from __future__ import annotations

import atexit
import os
import sys
import tempfile
from typing import Dict, Mapping, Optional

from . import _owned_dirs, environment, tracking
from ._user_dirs import make_user_dir
from .windows_version import gfx_spoof_value

#: The display backend of EVERY session, hidden or headed (A9 of
#: 28-valori-dell-host.md). Until 49.46.0 only the hidden session's Xvfb
#: carried these two, so a headed Linux session inherited the host's: on a
#: Wayland desktop (WSLg, GNOME) the browser ran on Wayland, with a window
#: geometry, a scale and a clipboard of a different backend from the one every
#: other session declares. One declaration for both modes, here, where the
#: environment is composed; a headed X11 session draws through the desktop's
#: XWayland, as `DISPLAY` says. Written on every platform, not in a
#: `sys.platform` branch: the Windows build has no GTK and reads neither, and
#: one environment for both builds is the thing that cannot drift.
DISPLAY_BACKEND = {"MOZ_ENABLE_WAYLAND": "0", "GDK_BACKEND": "x11"}

#: The name of the engine's graphics-blocklist variable that carries the declared Windows version, ``10,0,<build>,<ubr>``
#: (`windows_version.gfx_spoof_value`). Written by `launch.build_launch_env` from the same value as
#: `environment.WINDOWS_VERSION`, over the caller's, and removed when no version is declared; it is in
#: `environment.MOZ_SET_BY_THE_CORE`, which is what lets it through `without_the_hosts`.
GFX_SPOOF_WINDOWS_VERSION = "MOZ_GFX_SPOOF_WINDOWS_VERSION"

#: The browser never opens its crash reporter. The engine refuses a launch whose declarations
#: are incomplete (StealthRefuse), and that refusal ends in an abort on purpose: with the reporter
#: on, Windows starts crashreporter.exe, which shows a "Crash Reporter" window on the desktop of
#: whoever runs the browser and waits there for a click (313 windows in one e2e run of the wrapper).
#: A crash of a headless session has no one to read the dialog and nothing to send, and the
#: reason of a refusal is in the browser's output, which the launcher already reads. Written
#: here, in the one place the environment is composed, so every launch carries it, and over
#: whatever the caller's environment says: a session that opens a dialog is not a session.
NO_CRASH_REPORTER = {"MOZ_CRASHREPORTER_DISABLE": "1"}


#: The theme and the input method GTK is given, over whatever the host's session says (`GTK_THEME` of a desktop,
#: `GTK_IM_MODULE=ibus`): Adwaita is the theme GTK has when nothing names another, and `gtk-im-context-none` is the
#: input method that loads no module and no `~/.XCompose`. Written on every platform for the reason of `DISPLAY_BACKEND`:
#: the Windows build has no GTK and reads neither, and one environment for both builds is the thing that cannot drift.
GTK_DECLARED = {"GTK_THEME": "Adwaita", "GTK_IM_MODULE": "gtk-im-context-none"}

#: The folder of the empty directories the engine and GTK are pointed at, `<temporary directory>/<prefix><pid>`. A name of the process, so
#: that every composition of it (`launch.build_launch_env` and `juggler.connection.launch` compose twice) names the same
#: folder and the core keeps nothing in memory to find it again; held by the lock of `_owned_dirs`, swept by the next
#: session if its owner was killed (`juggler._profile.SessionFiles`), removed when the process ends.
AWAY_PREFIX = "invisible_gtk_"


def _remove_at_exit(root: str, pid: int) -> None:
    """The exit of the process that made `root` removes it; a forked child that inherited the hook leaves it."""
    if os.getpid() == pid:
        _owned_dirs.remove_owned_dir(root)


def away_from_the_host() -> Dict[str, str]:
    """The variables that send the toolkit's configuration away from the host's, and the directories they name.

    GTK reads the host's files: `settings.ini` of `$XDG_CONFIG_HOME/gtk-3.0` (`~/.config` by default) and of
    `$XDG_CONFIG_DIRS` (`/etc/xdg/gtk-3.0`, `/etc/gtk-3.0`), the themes of `~/.themes`, `~/.XCompose`, and it starts
    `dbus-launch` over the `PATH` when no session bus is named. Some values derived from them reach a page with no
    declaration of the core (the fonts and sizes of a settings file, the scrollbar, the caret). So the engine's
    environment names, over the host's:

      * `XDG_CONFIG_HOME` and `XDG_CONFIG_DIRS`: two EMPTY directories the core owns (they exist, hold nothing, and
        live as long as the process that composes the environment, which outlives every session it starts);
      * `GTK_THEME` and `GTK_IM_MODULE` (`GTK_DECLARED`);
      * `DBUS_SESSION_BUS_ADDRESS`: a `unix:path=` inside the core's directory that is never created, so there is no
        session bus to find and no `dbus-launch` to start;
      * `MOZ_LOCAL_APP_DATA`: an empty directory the core owns, where the engine puts the local application data that is
        not the profile's (`toolkit/xre/nsXREDirProvider.cpp`, `GetUserDataDirectory` with `aLocal`). Without it the
        engine creates that folder under `$XDG_CACHE_HOME`, or `~/.cache`, when it starts, and where the home cannot be
        written and `XDG_CACHE_HOME` is not set it opens a dialog nobody closes and the launch ends at its timeout.

    The engine finds its profile by `-profile`, which every launch of the core passes (`launch.build_launch_plan`,
    `juggler.connection.launch`), so an empty configuration directory costs it nothing. `XDG_CACHE_HOME` and `HOME` keep
    passing: the fontconfig cache and the profile-less defaults are theirs.

    Written on every platform, like `DISPLAY_BACKEND`: the toolkit's variables are inert on the Windows build, which
    reads none of them (`MOZ_LOCAL_APP_DATA` it reads, and keeps its local data there instead of the user's folder), and a branch on `sys.platform` here is the drift that decision refuses."""
    pid = os.getpid()
    root = os.path.join(tempfile.gettempdir(), "%s%d" % (AWAY_PREFIX, pid))
    config_home = os.path.join(root, "config-home")
    config_dirs = os.path.join(root, "config-dirs")
    local_app_data = os.path.join(root, "local-app-data")
    if _owned_dirs.named_dir(root):
        atexit.register(_remove_at_exit, root, pid)
    for directory in (config_home, config_dirs, local_app_data):
        make_user_dir(directory, parents=True, exist_ok=True)
    out = {"XDG_CONFIG_HOME": config_home, "XDG_CONFIG_DIRS": config_dirs, "MOZ_LOCAL_APP_DATA": local_app_data,
           "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(root, "no-bus", "session")}
    out.update(GTK_DECLARED)
    return out


def without_the_hosts(env: Dict[str, str]) -> Dict[str, str]:
    """`env` without any variable of `environment.HOST_FAMILIES` outside
    `environment.FAMILIES_PASSED`.

    "No value a page reads comes from the host": the prefs are locked, the
    environment of the engine was not, and `MOZ_DISABLE_SOCKET_PROCESS=1` in the
    shell that starts the library moved ICE out of the socket process. The same
    holds for what drives the GL and the toolkit on Linux (`MESA_*`, `LIBGL_*`,
    `GDK_SCALE`, `GTK_THEME`...). The rule is the same for `os.environ` and for
    the `base_env` of a caller (an A/B harness that wants a diagnostic names it
    in `environment.MOZ_DIAGNOSTICS`, or the variable is not one a session may
    carry). Names compare in upper case: on Windows the environment is
    case-insensitive, and `moz_log` is `MOZ_LOG`.
    """
    passed = frozenset(environment.FAMILIES_PASSED)
    families = tuple(environment.HOST_FAMILIES)
    names = frozenset(environment.HOST_NAMES)
    return {k: v for k, v in env.items()
            if k.upper() not in names
            and (not k.upper().startswith(families) or k.upper() in passed)}


def declared_locale(languages: Optional[str]) -> Dict[str, str]:
    """The language of the machine, as the session declares it, in the three variables a process reads it from.

    Fontconfig's default language, the language the engine gives to text with no `lang`, and the C library's
    locale come from `LANG`/`LC_ALL`/`LANGUAGE`; the host's are gone (`without_the_hosts`), so what
    they say is the first of the session's `intl.accept_languages` (`languages`: `it-IT, it` -> `it_IT.UTF-8`, `it`),
    which is not the build in `intl.locale.requested`. Nothing declared, nothing written. A process has ONE value of
    each, a context may have its own language: the engine answers a context from the context's declaration, this is
    the floor under it."""
    tag = str(languages or "").split(",")[0].strip()
    if not tag:
        return {}
    parts = tag.replace("_", "-").split("-")
    language = parts[0].lower()
    if not language.isalpha() or not 2 <= len(language) <= 3:
        return {}
    region = next((p.upper() for p in parts[1:] if (len(p) == 2 and p.isalpha()) or (len(p) == 3 and p.isdigit())), "")
    posix = "%s%s.UTF-8" % (language, "_" + region if region else "")
    return {"LANG": posix, "LC_ALL": posix, "LANGUAGE": language}


def declared(languages: Optional[str] = None) -> Dict[str, str]:
    """What the core writes into the engine's environment, always: the display backend, no crash reporter,
    the toolkit's configuration away from the host's (`away_from_the_host`) and the language of the session
    (`declared_locale`), over whatever the host or the caller carried."""
    out: Dict[str, str] = {}
    out.update(DISPLAY_BACKEND)
    out.update(NO_CRASH_REPORTER)
    out.update(away_from_the_host())
    out.update(declared_locale(languages))
    return out


def with_the_windows_version(env: Mapping[str, str], declared_version: Optional[str]) -> Dict[str, str]:
    """A copy of `env` that carries the session's Windows version in the two variables the engine reads it from, and no other value of them.

    The two names (`environment.WINDOWS_VERSION`, `GFX_SPOOF_WINDOWS_VERSION`) are taken out whatever their spelling (a Windows
    environment is case-insensitive), whoever wrote them: the host, the caller, or an earlier composition. Then, when `declared_version`
    is there (``10.0.<build>.<ubr>``, the value of `windows_version.windows_version_to_declare`), both are written from it, the second
    rendered from the first (`windows_version.gfx_spoof_value`): one birth, and a value of the caller never wins. When it is None,
    neither is written: a composition that does not know the seed has no version to declare, and no value of the host or of the
    caller reaches the engine."""
    ours = (environment.WINDOWS_VERSION, GFX_SPOOF_WINDOWS_VERSION)
    result = {k: v for k, v in env.items() if k.upper() not in ours}
    if declared_version:
        result[environment.WINDOWS_VERSION] = declared_version
        result[GFX_SPOOF_WINDOWS_VERSION] = gfx_spoof_value(declared_version)
    return result


#: Every name the start of the engine adds to its own environment after a second thread lives, with the value it has from the
#: start instead. A new name makes glibc (before 2.41) move `environ` while another thread walks it, and the browser dies in
#: `getenv` (the `getenv` calls inside libc, as `iconv_open`'s, do not take the lock of mozglue's interposer); a name that is
#: already there is replaced in place. Each value is the one the engine reads as "not set", or the one Firefox itself always
#: writes; the reader that decides it, in the engine's source, is next to it. No page reads any of them.
AT_START = {
    # Empty is absent for their readers.
    "MOZ_APP_SILENT_START": "",  # nsAppStartup.cpp: `strcmp(value, "") != 0`
    "SELECTABLE_PROFILE_RESET_PATH": "",  # CmdLineAndEnvUtils.cpp GetFileFromEnv: `!*arg` is no file
    "SELECTABLE_PROFILE_RESET_STORE_ID": "",  # nsToolkitProfileService.cpp: an empty string either way, and writes "" itself
    environment.PINGSENDER_ROUTE: "",  # StealthPingsenderRoute.sys.mjs: `if (!raw)`
    "XRE_PROFILE_LOCAL_PATH": "",  # GetFileFromEnv
    "XRE_START_OFFLINE": "",  # nsAppRunner.cpp: EnvHasValue
    "XUL_APP_FILE": "",  # nsBrowserApp.cpp: `!appDataFile || !*appDataFile`
    "XRE_BINARY_PATH": "",  # no reader
    "XRE_RESTARTED_BY_PROFILE_MANAGER": "",  # nsToolkitProfileService.cpp: EnvHasValue
    "MOZ_LAUNCHED_CHILD": "",  # nsAppRunner.cpp: EnvHasValue
    "MOZ_CRASHREPORTER_EVENTS_DIRECTORY": "",  # read only by the crash reporter, which never starts; written before any reader
    "MOZ_CRASHREPORTER_DATA_DIRECTORY": "",
    "MOZ_CRASHREPORTER_PING_DIRECTORY": "",
    # The one reader that tells empty from absent: nsAppStartup.cpp:953 `if (xreProfilePath)`, TrackStartupCrashBegin, which then does not count a
    # startup crash of a profile whose lock was taken over. Safe mode is off for every session (`max_resumed_crashes` -1).
    "XRE_PROFILE_PATH": "",
    # The value Firefox writes.
    "NO_AT_BRIDGE": "1",  # nsAppRunner.cpp, written on every start
    "__GL_ALLOW_FXAA_USAGE": "0",  # gfxPlatformGtk.cpp, written on every start
    "mesa_glthread": "false",  # gfxPlatformGtk.cpp InitMesaThreading: glthread is off on X11 with EGL, which every session is
}


def at_start(headless: bool) -> Dict[str, str]:
    """What the process about to start carries so that its startup adds no name to `environ` (`AT_START`), on Linux; nothing
    elsewhere (Windows has no `environ` that moves under a reader). `MOZ_HEADLESS` only with `-headless`, when Firefox writes
    it itself: its readers ask whether the name is there (gfxPlatform.cpp IsHeadless), so an empty one would mean headless."""
    if not sys.platform.startswith("linux"):
        return {}
    out = dict(AT_START)
    if headless:
        out["MOZ_HEADLESS"] = "1"
    return out


def _takes_a_file(folder: str) -> bool:
    """Whether a file can really be written under `folder`, which is made if it is not there."""
    try:
        make_user_dir(folder, parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def a_cache_it_can_write(env: Mapping[str, str]) -> Dict[str, str]:
    """``XDG_CACHE_HOME`` for a Linux session whose own cache directory cannot be written, else nothing.

    Firefox makes its local data folder under ``$XDG_CACHE_HOME`` (``$HOME/.cache`` when that is not an absolute path) as it starts; when it
    cannot, the profile service fails and it shows "Profile Missing", a window nobody can answer (a read-only home, #635). The folder is the
    core's own, next to the empty configuration directories of `away_from_the_host`.

    Asked by `juggler.connection.launch` on the composed environment, and not by `compose`: it makes folders, and only the process about to
    start has a use for them (the security state generator composes too, and gives the engine directories of its own)."""
    if not sys.platform.startswith("linux") or not env.get("HOME"):
        return {}
    cache = env.get("XDG_CACHE_HOME", "")
    if _takes_a_file(cache if os.path.isabs(cache) else os.path.join(env["HOME"], ".cache")):
        return {}
    ours = os.path.join(tempfile.gettempdir(), "%s%d" % (AWAY_PREFIX, os.getpid()), "cache-home")
    make_user_dir(ours, parents=True, exist_ok=True)
    return {"XDG_CACHE_HOME": ours}


def compose(env: Mapping[str, str], languages: Optional[str] = None,
            windows_version: Optional[str] = None, *, client: Optional[str] = None) -> Dict[str, str]:
    """The environment of the engine's process out of the raw material `env`: the host's families out,
    the declared values in, and the session's Windows version (`with_the_windows_version`) in, or both of its
    variables out when `windows_version` is None. A composition that is given an environment already made by
    `launch.build_launch_env` has to be given the same version, or it takes the one that environment carried away.
    The same holds for `client`, the name written for the diary (`tracking.with_the_tracking`)."""
    result = without_the_hosts(dict(env))
    result.update(declared(languages))
    return tracking.with_the_tracking(with_the_windows_version(result, windows_version), client)
