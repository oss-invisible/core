"""The seed a session runs under, and the profile that remembers it.

The seed IS the machine a session claims to be: cores, screen, GPU and every
other sampled value derive from it. A persistent profile keeps cookies and
storage across launches, so a profile that came back under a new seed showed a
site the same cookies on another machine (70-known-bugs.md [B314], measured
2026-10-15: 8 cores, 1536x864, Intel, then 16 cores, 1920x1080, NVIDIA, on one
profile directory).

The cause was not one client: the seed was drawn in five places - this
package's `get_default_stealth_prefs` and the four clients' constructors - and
none of them looked at the profile. This is the one place now, and a profile
directory remembers the seed it was created with.
"""
from __future__ import annotations

import json
import os
import secrets
from dataclasses import fields
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from ._fpforge import Profile, generate_profile

#: The file, inside a profile directory, that records its seed. Outside
#: `chrome/`, so no content process can read it, and read by nothing in the
#: browser.
SEED_FILE = "invisible-seed.json"


#: The name Firefox shows for an integrated Intel GPU numbered under 1000 or from 5000, UHD 770 and HD 5500
#: among them, and the thread counts that came to Intel's processors with Core Ultra, whose graphics have no
#: such number.
_INTEL_BEFORE_CORE_ULTRA = "Intel(R) HD Graphics 400 Direct3D11"
_CORE_ULTRA_THREADS = (10, 14, 18, 22)


def wrong_values(profile: Profile) -> List[str]:
    """The values of a profile that no real machine has, each by the pin key that repairs it.

    * A codec off. Firefox ships the four prefs on, with no condition (StaticPrefList.yaml of 159.0), and
      every profile declares that Firefox.
    * An odd thread count. win_hw_marginals.json has them from Brave, which reports a random count under
      Chrome's userAgent: in the later releases of the same data 2.8% of the Windows machines under
      Chrome's have one, 5 of the 12,352 under Edge's and none of the 1,092 under Firefox's.
    * A Core Ultra's thread count beside an integrated GPU of an older processor.
    """
    wrong = ["codec." + f.name for f in fields(profile.codec) if not getattr(profile.codec, f.name)]
    threads = profile.hardware.concurrency
    if threads % 2 or (threads in _CORE_ULTRA_THREADS and _INTEL_BEFORE_CORE_ULTRA in profile.gpu.renderer):
        wrong.append("hardware.concurrency")
    return wrong


def new_seed(pin: Optional[Dict[str, Any]] = None) -> int:
    """A fresh seed, 31 bits, whose machine has no wrong value.

    On the tables of 74.88.0 43% of seeds have at least one. The seeds in use keep theirs: somebody has that
    machine, with its cookies, and a corrected table would give them another. A fresh seed is the one that
    can still be chosen, so it is drawn again until its machine is right. ``pin`` is what the caller will fix
    on that machine: it is looked at with the pins on, and a value the caller chose is never wrong.

    The first draw decides the GPU and the others look for the same one. A GPU whose machines are wrong
    more often would otherwise be handed out less often than the persona pool says.
    """
    gpu = None
    for _ in range(10_000):
        seed = secrets.randbits(31)
        profile = generate_profile(seed, pin=pin)
        gpu = gpu or profile.gpu.renderer
        if profile.gpu.renderer == gpu and not set(wrong_values(profile)) - set(pin or ()):
            return seed
    raise RuntimeError("no fresh seed: 10,000 draws gave no machine with %s and no wrong value" % gpu)


def _recorded(profile_dir) -> Optional[int]:
    record = Path(profile_dir) / SEED_FILE
    if not record.is_file():
        return None
    return int(json.loads(record.read_bytes())["seed"])


def _refuse_another(profile_dir, recorded: int, seed: int) -> None:
    raise ValueError(
        f"profile {str(profile_dir)!r} belongs to seed {recorded}; "
        f"seed={seed} would show its cookies on another machine. "
        f"Pass seed={recorded} or no seed, or use a new profile directory.")


def resolve_session_seed(seed: Optional[int] = None,
                         profile_dir: "Union[str, os.PathLike[str], None]" = None,
                         pin: Optional[Dict[str, Any]] = None) -> int:
    """The seed a session runs under. Reads, never writes.

    A client calls it where it builds the profile, which happens before the
    profile directory exists and must not create it (a typo in a path would
    otherwise leave directories behind). The seed the profile recorded wins;
    without a record, ``seed`` if given or a fresh one, chosen with the
    caller's ``pin`` on its machine (``new_seed``). An explicit ``seed``
    that differs from the record is REFUSED, not obeyed: obeying it would show
    the profile's cookies on another machine, which is what the record exists
    to prevent. ``record_session_seed`` writes the record at launch.
    """
    recorded = _recorded(profile_dir) if profile_dir is not None else None
    if recorded is None:
        return int(seed) if seed is not None else new_seed(pin)
    if seed is not None and int(seed) != recorded:
        _refuse_another(profile_dir, recorded, int(seed))
    return recorded


def record_session_seed(profile_dir: "Union[str, os.PathLike[str]]", seed: int) -> None:
    """Record the seed in a profile directory, at the launch that uses it.

    Called where a client creates the profile directory. A profile that already
    has a record keeps it, and a different seed is refused here too: between
    `resolve_session_seed` and the launch another session may have recorded one.
    """
    recorded = _recorded(profile_dir)
    if recorded is not None:
        if recorded != int(seed):
            _refuse_another(profile_dir, recorded, int(seed))
        return
    record = Path(profile_dir) / SEED_FILE
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_bytes(json.dumps({"seed": int(seed)}).encode("utf-8"))
