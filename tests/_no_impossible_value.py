"""No seed gives a value that no real machine has: the invariants of a seed's machine, each with its source (#419).

The invariants are in `src/invisible_core/_invariants.py`, one list for the three that read it: a pin that breaks one is
refused (`generate_profile`) and the 2,000 seeds of the gate keep them. They are
read where a page reads them, in the prefs of the Windows engine (the Linux engine's differ by the platform alone, which
the judge holds), and on the two things the prefs carry only in part, the device and the browsing history.
`test_no_seed_gives_an_impossible_value.py` checks the 2,000 seeds of the gate and shows each invariant red on a machine
that breaks it; `test_every_rule_holds_on_every_combination.py` reads each one on every combination of its fields.

A machine here is made with the loop of the generator and not with `generate_profile` of the package: the machines that
break an invariant are made with a pin, and the package refuses them.
"""
from __future__ import annotations

import _every_value_of_a_seed as judge
from invisible_core._fpforge import generate
from invisible_core._invariants import (  # noqa: F401
    INVARIANTS, P, RENDERER, THREADS, VENDOR, Invariant, _as_read, broken_invariants)


def machine(seed, pin=None):
    """(profile, the prefs of the Windows engine) of a seed, as the invariants read them (the GPU a page reads is ONE pref, `_as_read` names its three parts)."""
    profile = generate.generate_profile(seed, pin=pin)
    return profile, _as_read(judge._prefs(profile, "win32"))


def impossible(seed):
    """[(the invariant's name, the value that breaks it)] for the machine of a seed; empty on a possible machine."""
    return [(i.name, value) for i, value in broken_invariants(*machine(seed))]


def sweep(seeds):
    """[(seed, the invariant's name, the value)] over the seeds."""
    return [(seed, name, value) for seed in seeds for name, value in impossible(seed)]
