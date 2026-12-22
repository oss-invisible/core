"""No seed gives a value that no real machine has: the invariants of a seed's machine, each with its source (#419).

    python tests/_no_impossible_value.py wide     the 200,000 seeds of the judge's `wide`, in parallel

The invariants are in `src/invisible_core/_invariants.py`, one list for the three that read it: a pin that breaks one is
refused (`generate_profile`), the 2,000 seeds of the gate keep them, and this command takes them over 200,000. They are
read where a page reads them, in the prefs of the Windows engine (the Linux engine's differ by the platform alone, which
the judge holds), and on the two things the prefs carry only in part, the device and the browsing history.
`test_no_seed_gives_an_impossible_value.py` checks the 2,000 seeds of the gate and shows each invariant red on a machine
that breaks it; the `wide-judge` job of CI runs `wide`.

A machine here is made with the loop of the generator and not with `generate_profile` of the package: the machines that
break an invariant are made with a pin, and the package refuses them.
"""
from __future__ import annotations

import collections
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent / "src"))  # the command reads this checkout, not the package that is installed

import _every_value_of_a_seed as judge  # noqa: E402
from invisible_core._fpforge import generate  # noqa: E402
from invisible_core._invariants import (  # noqa: E402, F401
    INVARIANTS, P, RENDERER, THREADS, VENDOR, Invariant, _as_read, broken_invariants)


def machine(seed, pin=None):
    """(profile, the prefs of the Windows engine) of a seed, as the invariants read them (the GPU a page reads is ONE pref, `_as_read` names its three parts)."""
    profile = generate.generate_profile(seed, pin=pin)
    return profile, _as_read(judge._prefs(profile, "win32"))


def impossible(seed):
    """[(the invariant's name, the value that breaks it)] for the machine of a seed; empty on a possible machine."""
    return [(i.name, value) for i, value in broken_invariants(*machine(seed))]


def _chunk(seeds):
    return [(seed, name, value) for seed in seeds for name, value in impossible(seed)]


def sweep(seeds, jobs=1):
    """[(seed, the invariant's name, the value)] over the seeds; `jobs` None is one for each processor."""
    if jobs == 1:
        return _chunk(seeds)
    cuts = [seeds[i:i + 500] for i in range(0, len(seeds), 500)]
    with ProcessPoolExecutor(jobs) as pool:
        return [found for chunk in pool.map(_chunk, cuts) for found in chunk]


def wide():
    seeds = judge._seeds(200_000)
    found = sweep(seeds, jobs=None)
    seeds_of = collections.Counter(name for _, name, _ in found)
    for i in INVARIANTS:
        print("%-12s %s" % ("%d seeds" % seeds_of[i.name] if seeds_of[i.name] else "holds", i.what))
    for seed, name, value in found[:20]:
        print("    seed %d, %s: %s" % (seed, name, value))
    print("%d seeds, %d with an impossible value" % (len(seeds), len({seed for seed, _, _ in found})))
    return not found


if __name__ == "__main__":
    if sys.argv[1:] == ["wide"]:
        raise SystemExit(not wide())
    raise SystemExit(__doc__)
