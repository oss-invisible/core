"""`generate_profile` of the package: the loop of `generate`, and a pin that makes an impossible machine is refused (#419).

The machine of a seed keeps every invariant of `_invariants.py`, each a fact about real Windows machines with its
source, and the 2,000 seeds of the gate and every combination of the fields each rule reads show it. A pin is the one way to a machine that breaks one,
so only a call with a pin reads them: the ValueError names the pins that moved a value, the invariant and the value that
breaks it. A call with no pin does nothing more than the loop.

The invariants and the pref nodes import the profile, and the loop imports nothing outside the generator, so both are
imported when a pin is given and not before.
"""
from __future__ import annotations

from typing import Mapping, Optional

from . import generate
from .profile import Profile


def _with_the_quota_of_the_volume(pin: Optional[Mapping[str, object]]) -> Optional[Mapping[str, object]]:
    if pin is None:
        return None
    volume = pin.get("hardware.disk_capacity_kib")
    if type(volume) is not int or "hardware.storage_quota_mb" in pin:
        return pin
    from ..prefs.desktop import quota_of_volume_kib
    return {**pin, "hardware.storage_quota_mb": quota_of_volume_kib(volume)}


def generate_profile(seed: int, pin: Optional[Mapping[str, object]] = None,
                     viewport: Optional[Mapping[str, int]] = None) -> Profile:
    """The profile of `seed`, as `generate.generate_profile` gives it, with a ValueError for a pin that makes a machine
    no real one is (`_invariants.check_possible`). A value that no invariant names, such as the dark theme or the
    audio, stays free to pin. `viewport` is the page size the client asks for: the screen holds it, or a ValueError.
    A pin that only the other engine reads is refused too (`prefs.refuse_unread_pins`).

    A volume pinned with no quota gives the quota Firefox computes from it; the two pinned together have to agree."""
    profile = generate.generate_profile(seed, _with_the_quota_of_the_volume(pin), viewport)
    if pin:
        from .. import _invariants
        from ..prefs import refuse_unread_pins
        refuse_unread_pins(pin)
        _invariants.check_possible(profile, pin)
    return profile
