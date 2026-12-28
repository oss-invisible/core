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
from pathlib import Path
from typing import Optional, Union

from ._fpforge.draw import check_seed
from ._profile_lock import held_by_a_browser

#: The file, inside a profile directory, that records its seed. Outside
#: `chrome/`, so no content process can read it, and read by nothing in the
#: browser.
SEED_FILE = "invisible-seed.json"


def new_seed() -> int:
    """A fresh seed. 31 bits: `zoom.stealth.fpp.hw_seed` is an int32."""
    return secrets.randbits(31)


def _recorded(profile_dir) -> Optional[int]:
    """The seed a profile remembers: the one of its persona file (`persona_file`, the record a person may edit: a seed written there is the
    machine of the next start), else the one of `invisible-seed.json`, which the profiles of before the persona file have."""
    from .persona_file import PersonaFileError, recorded_seed
    try:
        seed = recorded_seed(profile_dir)
    except PersonaFileError as e:
        raise ValueError(str(e)) from None
    if seed is not None:
        return seed
    record = Path(profile_dir) / SEED_FILE
    if not record.is_file():
        return None
    try:
        return check_seed(json.loads(record.read_bytes())["seed"])
    except ValueError as e:
        raise ValueError(f"{record}: {e}; use a new profile directory") from None


def _refuse_another(profile_dir, recorded: int, seed: int) -> None:
    raise ValueError(
        f"profile {str(profile_dir)!r} belongs to seed {recorded}; "
        f"seed={seed} would show its cookies on another machine. "
        f"Pass seed={recorded} or no seed, or use a new profile directory.")


def resolve_session_seed(seed: Optional[int] = None,
                         profile_dir: "Union[str, os.PathLike[str], None]" = None) -> int:
    """The seed a session runs under. Reads, never writes.

    A client calls it where it builds the profile, which happens before the
    profile directory exists and must not create it (a typo in a path would
    otherwise leave directories behind). The seed the profile recorded wins;
    without a record, ``seed`` if given or a fresh one. An explicit ``seed``
    that differs from the record is REFUSED, not obeyed: obeying it would show
    the profile's cookies on another machine, which is what the record exists
    to prevent. ``record_session_seed`` writes the record at launch. A seed is
    an int in 0 .. 2**31 - 1, given or recorded; anything else is a ValueError.
    """
    if seed is not None:
        seed = check_seed(seed)
    recorded = _recorded(profile_dir) if profile_dir is not None else None
    if recorded is None:
        return seed if seed is not None else new_seed()
    if seed is not None and seed != recorded:
        _refuse_another(profile_dir, recorded, seed)
    return recorded


def record_session_seed(profile_dir: "Union[str, os.PathLike[str]]", seed: int) -> None:
    """Record the seed in a profile directory, at the launch that uses it.

    Called where a client creates the profile directory. A profile that already
    has a record keeps it, and a different seed is refused here too: between
    `resolve_session_seed` and the launch another session may have recorded one.
    A profile a running browser holds is not written.
    """
    seed = check_seed(seed)
    recorded = _recorded(profile_dir)
    if recorded is not None:
        if recorded != seed:
            _refuse_another(profile_dir, recorded, seed)
        return
    # A client records before it launches, on its own thread or event loop: nothing waits here. A profile a running browser holds is left
    # as it is, and the launch that follows waits for it once and refuses it (``launch.ProfileInUse``).
    if held_by_a_browser(profile_dir):
        return
    record = Path(profile_dir) / SEED_FILE
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_bytes(json.dumps({"seed": seed}).encode("utf-8"))
