"""The generator keeps nothing between two profiles (#419).

A process that has just started and one that has already generated 10,000 profiles give the same profiles, with and
without a pin: the modules of the generator hold their tables and nothing a generation changes.

Known-bad: a cache, a counter or a table that a generation writes to; a pin left behind for the next profile. The
control changes one table after the 10,000 profiles, and the digest sees it.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

_PROCESS = r'''
import dataclasses, hashlib, json, sys
sys.path.insert(0, sys.argv[1])
from invisible_core._fpforge import generate

for seed in range(int(sys.argv[2])):
    generate.generate_profile(seed, {"hardware.concurrency": 8} if seed % 7 == 0 else None)
if sys.argv[3] == "a table changed":
    threads = generate.TABLES["threads"]
    row = next(iter(threads.options))
    one = dataclasses.replace(threads, options={key: threads.options[row][:1] for key in threads.options})
    generate.TABLES = {**generate.TABLES, "threads": one}
digest = hashlib.sha256()
for seed in list(range(300)) + [2**31 - 1]:
    for pin in (None, {"dark_theme": True}, {"screen.width": 2560}):
        profile = generate.generate_profile(seed, pin)
        digest.update(json.dumps(dataclasses.asdict(profile), sort_keys=True).encode())
print(digest.hexdigest())
'''


def _digest(already: int, then: str = "") -> str:
    done = subprocess.run([sys.executable, "-c", _PROCESS, str(SRC), str(already), then],
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout.strip()


def test_a_fresh_process_and_one_that_has_generated_10_000_profiles_give_the_same_profiles():
    fresh = _digest(0)
    assert len(fresh) == 64
    assert _digest(10_000) == fresh
    assert _digest(0, "a table changed") != fresh


def test_a_profile_holds_no_value_of_a_table():
    """Known-bad: a profile whose browsing history is the table's own dicts, so that changing one site of one profile
    changes it for every profile generated after."""
    import pytest

    from invisible_core._fpforge.generate import TABLES, generate_profile

    before = [dict(site) for site in generate_profile(7).browsing_history]
    profile = generate_profile(7)
    profile.browsing_history[0]["name"] = "changed.example"
    profile.browsing_history.append({"name": "added.example", "category": "news", "cookie_profile": "minimal"})
    assert generate_profile(7).browsing_history == before
    site = next(iter(TABLES["browsing_history"].options.values()))[0]
    with pytest.raises(TypeError):
        site.value["name"] = "changed.example"
    panel = next(iter(TABLES["screens"].options.values()))[0]
    with pytest.raises(TypeError):
        panel.value["width"] = 1
