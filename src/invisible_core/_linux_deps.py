"""What a Linux system has to have for the browser to start, and how to say so.

The engine is a Firefox build: it uses the system's GTK and ALSA libraries, and ``headless=True`` also needs ``Xvfb``. A machine without
a desktop (a server, a container) has none of them. This is the one list of the packages; the error of a start that failed carries the
command of the system it failed on.
"""
from __future__ import annotations

import os
import subprocess
import sys

from ._waits import about_to_wait

#: The package manager, the ``ID``/``ID_LIKE`` words of ``/etc/os-release`` that mean it, and its packages.
_FAMILIES = (
    ("sudo apt-get update && sudo apt-get install -y", ("debian", "ubuntu"), ("xvfb", "libgtk-3-0{t64}", "libasound2{t64}")),
    ("sudo dnf install -y", ("fedora", "rhel", "centos", "amzn"), ("xorg-x11-server-Xvfb", "gtk3", "alsa-lib")),
    ("sudo zypper install -y", ("suse", "opensuse"), ("xorg-x11-server-Xvfb", "libgtk-3-0", "libasound2")),
    ("sudo pacman -S --needed", ("arch",), ("xorg-server-xvfb", "gtk3", "alsa-lib")),
)

#: The Debian and Ubuntu releases that still name GTK and ALSA without ``t64``. A derivative names its base in ``UBUNTU_CODENAME``.
_BEFORE_T64 = ("buster", "bullseye", "bookworm", "bionic", "focal", "jammy")


def read_os_release(path: str = "/etc/os-release") -> dict:
    """``/etc/os-release`` as a dict, empty when the system has none."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return {}
    return {key: value.strip("\"'") for key, _, value in (line.partition("=") for line in lines) if value}


def install_advice(os_release: dict) -> str:
    """The sentence that tells how to install what the browser needs on this system."""
    words = [os_release.get("ID", "")] + os_release.get("ID_LIKE", "").split()
    if "alpine" in words:
        return ("Alpine uses musl and this build needs glibc: run it on a glibc system "
                "(Debian, Ubuntu, Fedora, Arch, openSUSE).")
    codename = os_release.get("UBUNTU_CODENAME") or os_release.get("VERSION_CODENAME", "")
    t64 = "" if codename in _BEFORE_T64 else "t64"
    for word in words:
        for command, names, packages in _FAMILIES:
            if word in names:
                return "Install what the browser needs: %s %s" % (command, " ".join(p.format(t64=t64) for p in packages))
    return "Install Xvfb and the GTK 3 and ALSA libraries with the package manager of this system."


def missing_libraries(executable: str) -> list:
    """The libraries the system's loader does not find for the engine at ``executable``, as ``ldd`` lists them."""
    folder = os.path.dirname(os.path.abspath(executable))
    lost = set()
    for name in (executable, os.path.join(folder, "libxul.so")):
        try:
            about_to_wait()
            done = subprocess.run(["ldd", name], env=dict(os.environ, LD_LIBRARY_PATH=folder),
                                  capture_output=True, text=True, errors="replace", timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            continue
        lost.update(line.split()[0] for line in done.stdout.splitlines() if "not found" in line)
    return sorted(lost)


def startup_hint(executable: str) -> str:
    """What to add to the error of a browser that did not start: empty unless this is Linux and libraries are missing."""
    if not sys.platform.startswith("linux"):
        return ""
    lost = missing_libraries(executable)
    if not lost:
        return ""
    return "\n  missing libraries: %s\n  %s" % (", ".join(lost), install_advice(read_os_release()))
