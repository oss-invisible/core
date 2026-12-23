"""On a Linux without the libraries or Xvfb, the error says which libraries are missing and the command of that system (#635).

One list of packages (``_linux_deps``), read by every error that needs it.
"""
from __future__ import annotations

import subprocess
import sys

import pytest

from invisible_core import _linux_deps

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("os_release, expected", [
    ({"ID": "debian", "VERSION_CODENAME": "trixie"}, "apt-get install -y xvfb libgtk-3-0t64 libasound2t64"),
    ({"ID": "debian", "VERSION_CODENAME": "bookworm"}, "apt-get install -y xvfb libgtk-3-0 libasound2"),
    ({"ID": "ubuntu", "ID_LIKE": "debian", "VERSION_CODENAME": "noble"}, "apt-get install -y xvfb libgtk-3-0t64 libasound2t64"),
    ({"ID": "linuxmint", "ID_LIKE": "ubuntu debian", "VERSION_CODENAME": "virginia", "UBUNTU_CODENAME": "jammy"},
     "apt-get install -y xvfb libgtk-3-0 libasound2"),
    ({"ID": "fedora"}, "dnf install -y xorg-x11-server-Xvfb gtk3 alsa-lib"),
    ({"ID": "almalinux", "ID_LIKE": "rhel centos fedora"}, "dnf install -y xorg-x11-server-Xvfb gtk3 alsa-lib"),
    ({"ID": "amzn", "ID_LIKE": "fedora"}, "dnf install -y xorg-x11-server-Xvfb gtk3 alsa-lib"),
    ({"ID": "opensuse-leap", "ID_LIKE": "suse opensuse"}, "zypper install -y xorg-x11-server-Xvfb libgtk-3-0 libasound2"),
    ({"ID": "arch"}, "pacman -S --needed xorg-server-xvfb gtk3 alsa-lib"),
    ({"ID": "alpine"}, "needs glibc"),
    ({}, "package manager of this system"),
])
def test_the_advice_names_the_command_of_the_system(os_release, expected):
    assert expected in _linux_deps.install_advice(os_release)


def test_os_release_is_read_with_its_quotes_removed(tmp_path):
    path = tmp_path / "os-release"
    path.write_text('NAME="Debian GNU/Linux"\nID=debian\nID_LIKE=\'x y\'\n# comment\n\n', encoding="utf-8")
    read = _linux_deps.read_os_release(str(path))
    assert (read["NAME"], read["ID"], read["ID_LIKE"]) == ("Debian GNU/Linux", "debian", "x y")
    assert _linux_deps.read_os_release(str(tmp_path / "none")) == {}


def test_a_browser_that_did_not_start_names_the_libraries_the_loader_does_not_find(monkeypatch, tmp_path):
    def ldd(args, **kwargs):
        assert args[0] == "ldd" and kwargs["env"]["LD_LIBRARY_PATH"] == str(tmp_path)
        return subprocess.CompletedProcess(args, 0, "\tlibc.so.6 => /lib/libc.so.6 (0x1)\n\tlibgtk-3.so.0 => not found\n", "")

    monkeypatch.setattr(_linux_deps.subprocess, "run", ldd)
    monkeypatch.setattr(_linux_deps, "read_os_release", lambda: {"ID": "fedora"})
    monkeypatch.setattr(sys, "platform", "linux")
    hint = _linux_deps.startup_hint(str(tmp_path / "firefox"))
    assert "missing libraries: libgtk-3.so.0\n" in hint
    assert "dnf install -y" in hint


def test_a_browser_that_did_not_start_with_every_library_gets_no_advice(monkeypatch, tmp_path):
    monkeypatch.setattr(_linux_deps.subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(args, 0, "", ""))
    monkeypatch.setattr(sys, "platform", "linux")
    assert _linux_deps.startup_hint(str(tmp_path / "firefox")) == ""
