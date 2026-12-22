"""The digest of every machine the generator can give a page: the prefs, the window geometry and the profile.

    python scripts/machine_digest.py [--seeds N] [--jobs N] [--entries FILE]

It is the check of a change that must move no value: run it before and after, and the two outputs are the same. It reads
this checkout, not the package that is installed, and takes nothing the host decides: the prefs of both engines are asked
for whatever the host is, in four languages.

    gpu       every combination of card, device, processor family and thread count, on one screen
    screen    every screen of the table, with one GPU
    tables    every value of every other table drawn from
    pins      every value of every pinnable field whose domain is a list of values, and a touch screen and a
              list of voices: the branches no seed reaches
    session   the composed prefs of a session with each of its flags
    seeds     N seeds (20,000)

`--entries FILE` writes one `section sha256 key` line for each machine, so that a `diff` of two files names what moved.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if __name__ in ("__main__", "__mp_main__"):  # the command and the processes of its pool read this checkout
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

import _every_value_of_a_seed as judge  # noqa: E402
from invisible_core import context_geometry  # noqa: E402
from invisible_core._fpforge import generate  # noqa: E402
from invisible_core.prefs import compose_session_prefs  # noqa: E402

SYSTEMS = ("win32", "linux")
LANGUAGES = ("en-US", "de-DE", "ja-JP", "it-IT")
ZONE = "Europe/Rome"
#: Pins of fields whose domain is not a list of values, one for each branch of the prefs that only a pin reaches.
BRANCH_PINS = ({"hardware.max_touch_points": 10},
               {"hardware.voices": "Microsoft David - English (United States)|en-US|1|1"})
#: The seed that draws the fields a combination does not fix.
SEED = 7
#: The flags of a session above the fingerprint, each on its own.
SESSIONS = {
    "no flag": {},
    "socks proxy": {"proxy": {"server": "socks5://127.0.0.1:1080", "username": "u", "password": "p"}},
    "http proxy": {"proxy": {"server": "http://127.0.0.1:8080"}},
    "humanize": {"humanize": True},
    "no humanize": {"humanize": False},
    "cursor": {"show_cursor": True},
    "survive a hard kill": {"survive_hard_kill": True},
    "preload": {"preload_newtab": True},
    "no preload": {"preload_newtab": False},
    "virtual display": {"virtual_display": True},
    "extra prefs": {"extra_prefs": {"layout.frame_rate": None, "zoom.stealth.hw_concurrency": 2}},
    "no invisible libraries": {"invisible_libraries": False},
    "stun servers": {"udp_stun_servers": ["192.0.2.1:3478", "[2001:db8::1]:3478"]},
}


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("ascii")).hexdigest()


def machine_of(world, seed=SEED):
    """The profile of `seed` where every field of `world` has the value of the world."""
    values = {}
    for f in generate.REGISTRY.fields:
        values[f.key] = world[f.key] if f.key in world else generate._one(seed, generate.REGISTRY, f, generate.TABLES,
                                                                          values, {})
    return generate.build(generate.REGISTRY, values)


def _worlds(*keys):
    return generate._worlds(generate.REGISTRY, generate.TABLES, keys)


def _first(*keys):
    return _worlds(*keys)[0]


def _ancestors(keys):
    by_key = {f.key: f for f in generate.REGISTRY.fields}
    out, stack = set(), list(keys)
    while stack:
        key = stack.pop()
        if key not in out:
            out.add(key)
            stack.extend(by_key[key].declared.parents)
    return out


def _sections():
    """{section: [(the key of an entry, how its machine is made)]}; `how` is ("world", world), ("pin", pin) or
    ("seed", seed), so that a process of the pool can make it."""
    screen_fixed = _first("screen.panel")
    gpu_fixed = _first("hardware.concurrency", "gpu.vendor")
    gpu = [("world", {**screen_fixed, **w}) for w in _worlds("hardware.concurrency", "gpu.vendor")]
    screen = [("world", {**gpu_fixed, **w}) for w in _worlds("screen.panel")]
    covered = _ancestors(["hardware.concurrency", "gpu.vendor", "screen.panel"])
    tables = []
    for f in generate.REGISTRY.fields:
        if f.declared.kind != "drawn" or f.key in covered:
            continue
        table = generate.TABLES[f.declared.table]
        if table.kind == "one":
            tables += [("world", w) for w in _worlds(f.key)]
        else:  # a list that each option enters on its own draw: each one alone, and all of them
            every = [dict(o.value) if hasattr(o.value, "keys") else o.value for o in table.rows([])]
            tables += [("world", {f.key: [v]}) for v in every] + [("world", {f.key: every})]
    pins = []
    pinnable = set(generate.REGISTRY.pinnable())
    for f in generate.REGISTRY.fields:
        domain = f.declared.domain
        if f.key in pinnable and f.declared.kind != "part" and domain is not None and domain.kind == "one_of":
            pins += [("pin", {f.key: v}) for v in domain.values]
    pins += [("pin", pin) for pin in BRANCH_PINS]
    return {"gpu": gpu, "screen": screen, "tables": tables, "pins": pins}


def _profile(how, what):
    if how == "world":
        return machine_of(what)
    if how == "pin":
        return generate.generate_profile(SEED, pin=what)
    return generate.generate_profile(what)


def _key(how, what):
    plain = {k: judge._plain(v) for k, v in what.items()} if how != "seed" else what
    return json.dumps({how: plain}, sort_keys=True, default=dict)


def _entries(job):
    """[(section, key, sha)] of one machine: its profile once, then its prefs for each system and language."""
    section, how, what = job
    key = _key(how, what)
    try:
        profile = _profile(how, what)
        out = [(section, key, _sha([judge._plain(profile), context_geometry(profile)]))]
    except ValueError as refused:
        return [(section, key, _sha("refused: %s" % refused))]
    for system in SYSTEMS:
        for language in LANGUAGES:
            with mock.patch.object(judge, "LOCALE", language), mock.patch.object(judge, "ZONE", ZONE):
                try:
                    value = judge._prefs(profile, system)
                except ValueError as refused:
                    value = "refused: %s" % refused
            out.append(("%s %s %s" % (section, system, language), key, _sha(value)))
    return out


def _session_entries():
    profile = generate.generate_profile(SEED)
    out = []
    for system in SYSTEMS:
        for language in LANGUAGES:
            for name, flags in SESSIONS.items():
                with mock.patch.object(sys, "platform", system):
                    composed = compose_session_prefs(profile, locale=language, timezone=ZONE, **flags)
                prefs = dict(composed.prefs)
                prefs["zoom.stealth.branding.archive"] = \
                    prefs["zoom.stealth.branding.archive"].rpartition("/invisible_core/")[2]
                rest = [judge._plain(v) for n, v in composed._asdict().items() if n != "prefs"]
                out.append(("session %s %s" % (system, language), name, _sha([prefs, rest])))
    return out


def entries(seeds=20_000, jobs=1):
    """[(section, key, sha)] of every machine; `jobs` None is one process for each processor."""
    work = [(section, how, what) for section, list_ in _sections().items() for how, what in list_]
    work += [("seeds", "seed", seed) for seed in judge._seeds(max(seeds, 1002))[:seeds]]
    if jobs == 1:
        chunks = map(_entries, work)
        return [e for chunk in chunks for e in chunk] + _session_entries()
    with ProcessPoolExecutor(jobs) as pool:
        return [e for chunk in pool.map(_entries, work, chunksize=50) for e in chunk] + _session_entries()


def digests(found):
    """{section: (the number of entries, their digest)}; the digest is of the entries sorted by key, since the order of
    a table's rows changes no value."""
    by_section = {}
    for section, key, sha in found:
        by_section.setdefault(section, []).append("%s %s" % (key, sha))
    return {section: (len(lines), _sha(sorted(lines))) for section, lines in sorted(by_section.items())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seeds", type=int, default=20_000)
    parser.add_argument("--jobs", type=int, default=None)
    parser.add_argument("--entries", type=Path)
    args = parser.parse_args(argv)
    found = entries(args.seeds, args.jobs)
    if args.entries:
        args.entries.write_text("".join("%s %s %s\n" % (s, sha, key) for s, key, sha in sorted(found)),
                                encoding="utf-8")
    sections = digests(found)
    for section, (count, digest) in sections.items():
        print("%-22s %6d  %s" % (section, count, digest))
    print("%-22s %6d  %s" % ("total", len(found), _sha(sections)))


if __name__ == "__main__":
    main()
