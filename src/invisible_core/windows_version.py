"""The Windows version a session declares to the engine: one draw per seed, handed over in two environment variables born from the same value.

WHY. A retail Firefox on Windows 11 reports a build and an update revision (``10.0.<build>.<ubr>``) that come from the machine it runs on.
Those numbers are read by the operating-system layer under the browser (the process environment block, the registry, the graphics
blocklist), so the engine must not take them from the host: a persona declares a Windows version, and every part of the engine that
asks for it reads the declaration. The core draws it ONCE, from the seed, here, and writes it into two variables that carry the same
four numbers:

* ``STEALTHFOX_WINDOWS_VERSION``: ``10.0.<build>.<ubr>``. The engine reads it at the start of ``wmain``: it writes the major, minor and build
  into the process environment block, and its registry guard answers ``CurrentBuild``, ``CurrentBuildNumber`` and ``UBR`` from it.
* ``MOZ_GFX_SPOOF_WINDOWS_VERSION``: ``10,0,<build>,<ubr>``. The form ``widget/windows/GfxInfo.cpp`` reads (``"%u,%u,%u,%u"``), so the
  graphics blocklist of Firefox decides on the declared version too.

Two spellings of one tuple, never two draws: :func:`gfx_spoof_value` renders the string :func:`windows_version_to_declare` returned, and
:func:`invisible_core.launch.build_launch_env` writes both from it, over whatever the caller's environment says.

THE FORMULA. The data is ``_fpforge/data/windows_version.json``: the joint frequency of (build, UBR) among the installations of Firefox
159 on Windows 11 that sent a crash report in the window its ``_meta`` names, from Mozilla crash-stats, with its source file and sha256 in
``_meta.source``. The builds are the three Windows 11 builds that share one set of system files (24H2, 25H2 and 26H2: 26100, 26200,
26300). The rows are sorted by (build, ubr), each weighs its integer number of installations ``w``, and the draw is ONE
``x = random.Random(sub_seed(seed, "windows-version")).randrange(sum(w))``: the first row whose running sum of weights exceeds ``x``.
A pure function of the seed, the same on every machine.

THE LIMIT of the data (``_meta.limit``): crash reports only: users who had a crash and sent it, counted per installation (cardinality of
install_time, approximate), only crashes with ntdll.dll in the crashing stack; an update that changes no module of a Firefox process
(e.g. an out-of-band one) is counted at the release before it. The data names the Firefox version it was taken for
(``_meta.firefox_version``); a test keeps it equal to the major version of the engine the core ships with, so a new engine major needs
a new capture.
"""
from __future__ import annotations

import json
import os
import random
from typing import List, Tuple

from .seedmix import sub_seed

_TAG = "windows-version"
_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_fpforge", "data", "windows_version.json")

def _rows() -> List[Tuple[int, int, int]]:
    """``(build, ubr, installs)`` of the data, sorted by (build, ubr). Read on every call: the core keeps no value in memory."""
    with open(_DATA, "r", encoding="utf-8") as f:
        data = json.load(f)
    return sorted((int(r["build"]), int(r["ubr"]), int(r["installs"])) for r in data["rows"])


def windows_version_to_declare(seed: int) -> str:
    """THE ONE PLACE where the question "what Windows version does this session declare" is answered: ``10.0.<build>.<ubr>``, the value of
    ``STEALTHFOX_WINDOWS_VERSION``. One draw from ``random.Random(sub_seed(seed, "windows-version"))`` over the rows of the data, each
    weighing its installations (see the module docstring). Every session declares one."""
    return _draw(_rows(), seed)


def _draw(rows: List[Tuple[int, int, int]], seed: int) -> str:
    """The draw of :func:`windows_version_to_declare` over ``rows`` (``(build, ubr, installs)``, sorted): one ``randrange``, the first
    row whose running sum exceeds it."""
    x = random.Random(sub_seed(seed, _TAG)).randrange(sum(w for _, _, w in rows))
    running = 0
    for build, ubr, w in rows:
        running += w
        if running > x:
            return "10.0.%d.%d" % (build, ubr)
    raise AssertionError("unreachable")


def gfx_spoof_value(declared: str) -> str:
    """The same tuple as :func:`windows_version_to_declare` returned, in the form of ``MOZ_GFX_SPOOF_WINDOWS_VERSION``:
    ``10,0,<build>,<ubr>`` (four unsigned numbers, read by the engine with ``"%u,%u,%u,%u"``). A ``declared`` that is not
    ``10.0.<build>.<ubr>`` is a ``ValueError``: one value is born, the other is rendered from it, and nothing else is accepted."""
    parts = str(declared).split(".")
    if len(parts) != 4 or not all(p.isascii() and p.isdigit() for p in parts):
        raise ValueError("not a Windows version of the form 10.0.<build>.<ubr>: %r" % (declared,))
    return ",".join(parts)
