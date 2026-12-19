"""The Windows version a session declares to the engine: one draw per seed, handed over in two environment variables born from the same value.

WHY. A retail Firefox on Windows 11 reports a build and an update revision (``10.0.<build>.<ubr>``) that come from the machine it runs on.
Those numbers are read by the operating-system layer under the browser (the process environment block, the registry, the graphics
blocklist), so the engine must not take them from the host: a persona declares a Windows version, and every part of the engine that
asks for it reads the declaration. The core draws it ONCE, from the seed, as a field of the profile, and writes it into two variables that carry the same
four numbers:

* ``STEALTHFOX_WINDOWS_VERSION``: ``10.0.<build>.<ubr>``. The engine reads it at the start of ``wmain``: it writes the major, minor and build
  into the process environment block, and its registry guard answers ``CurrentBuild``, ``CurrentBuildNumber`` and ``UBR`` from it.
* ``MOZ_GFX_SPOOF_WINDOWS_VERSION``: ``10,0,<build>,<ubr>``. The form ``widget/windows/GfxInfo.cpp`` reads (``"%u,%u,%u,%u"``), so the
  graphics blocklist of Firefox decides on the declared version too.

Two spellings of one tuple, never two draws: :func:`gfx_spoof_value` renders the string :func:`windows_version_to_declare` returned, and
:func:`invisible_core.launch.build_launch_env` writes both from it, over whatever the caller's environment says.

THE FORMULA. The version is the field ``desktop.windows_version`` of the profile (``_fpforge/profile.py``), drawn by the generator like
every other field, with its own stream (the key of the field) and no parents. Its table, ``_fpforge/data/windows_versions.json``, is
written by ``scripts/tables/windows_version.py`` from ``scripts/tables/sources/windows-version.json``: the joint frequency of (build,
UBR) among the installations of Firefox 159 on Windows 11 that sent a crash report in the window its ``_meta`` names, from Mozilla
crash-stats. The builds are the three Windows 11 builds that share one set of system files (24H2, 25H2 and 26H2: 26100, 26200, 26300).
Each (build, UBR) is an option weighing its integer number of installations. No pref reads the field and no pin names it, so the
profile of a session and the version it declares are one value, the same for a seed with any pins.

THE LIMIT of the data (``_meta.limit`` of the source): crash reports only: users who had a crash and sent it, counted per installation
(cardinality of install_time, approximate), only crashes with ntdll.dll in the crashing stack; an update that changes no module of a
Firefox process (e.g. an out-of-band one) is counted at the release before it. The source names the Firefox version it was taken for
(``_meta.firefox_version``); a test keeps it equal to the major version of the engine the core ships with, so a new engine major needs
a new capture.
"""
from __future__ import annotations

from ._fpforge.generate import generate_profile


def windows_version_to_declare(seed: int) -> str:
    """THE ONE PLACE where the question "what Windows version does this session declare" is answered from a seed: ``10.0.<build>.<ubr>``,
    the value of ``STEALTHFOX_WINDOWS_VERSION``, which is ``desktop.windows_version`` of the profile of the seed (see the module
    docstring). Every session declares one."""
    return str(generate_profile(seed).desktop.windows_version)


def gfx_spoof_value(declared: str) -> str:
    """The same tuple as :func:`windows_version_to_declare` returned, in the form of ``MOZ_GFX_SPOOF_WINDOWS_VERSION``:
    ``10,0,<build>,<ubr>`` (four unsigned numbers, read by the engine with ``"%u,%u,%u,%u"``). A ``declared`` that is not
    ``10.0.<build>.<ubr>`` is a ``ValueError``: one value is born, the other is rendered from it, and nothing else is accepted."""
    parts = str(declared).split(".")
    if len(parts) != 4 or not all(p.isascii() and p.isdigit() for p in parts):
        raise ValueError("not a Windows version of the form 10.0.<build>.<ubr>: %r" % (declared,))
    return ",".join(parts)
