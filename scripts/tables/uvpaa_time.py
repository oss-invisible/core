"""How long `isUserVerifyingPlatformAuthenticatorAvailable()` takes on the persona, the fields `hardware.uvpaa_first_ms`
and `hardware.uvpaa_ms`.

    python scripts/tables/uvpaa_time.py

Retail Firefox asks webauthn.dll each time a page calls, and Windows answers after a while: the first call of a browser
session loads the answer, the later ones take from one to a few tens of milliseconds, another time each call. The
engine answers with the declared value and waits as long (`dom/webauthn/StealthWebAuthnCapabilities.h`). The declared
authenticator is the parent of both fields:

    a machine without Windows Hello: a first time of 0 and no later time, the engine does not wait
    with it: first = a whole millisecond between the smallest and the largest first call measured (uvpaa_first_ms.json)
             later = every later call measured, each time in whole milliseconds with the calls that took it
                     (uvpaa_ms.json); the core draws sixteen of them for a seed, in streams of their own, and at each call
                     the engine takes one of those at random

The first process of the first round is left out of `first`: it read the dll and started Windows' service from a cold
machine, once since boot (568.9 ms against at most 73.4 for the other 19).

Its limits, from sources/uvpaa-time.json: one PC with Windows Hello.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "data" / "machine"
SOURCE = Path(__file__).resolve().parent / "sources" / "uvpaa-time.json"
SCRIPT = "scripts/tables/uvpaa_time.py"
PARENT = "hardware.platform_authenticator"


def first_call(source: dict) -> range:
    """The whole milliseconds of a session's first call."""
    firsts = [ms for i, round_ in enumerate(source["rounds"]) for j, ms in enumerate(round_["first_ms"])
              if (i, j) != (0, 0)]
    return range(round(min(firsts)), round(max(firsts)) + 1)


def later_calls(source: dict) -> list:
    """The calls after the first of both rounds: each time in whole milliseconds, with how many calls took it."""
    calls = Counter(round(ms) for round_ in source["rounds"] for process in round_["next_ms"] for ms in process)
    return [{"ms": ms, "calls": calls[ms]} for ms in sorted(calls)]


def meta(what: str) -> dict:
    raw = SOURCE.read_bytes()
    measured = json.loads(raw)["_meta"]
    return {"source": f"{what}; {measured['what']}; {measured['machine']}; {measured['webauthn.dll']}; limit: "
                      f"{measured['limit']} (sources/uvpaa-time.json)",
            "sha256": hashlib.sha256(raw).hexdigest(), "script": SCRIPT}


def first_table(times: range) -> dict:
    return {"_meta": meta("every whole millisecond from the smallest to the largest first call"), "kind": "one",
            "parents": [PARENT],
            "rows": [{"when": {PARENT: False}, "options": [{"value": 0, "weight": 1}]},
                     {"when": {PARENT: True}, "options": [{"value": ms, "weight": 1} for ms in times]}]}


def write(out: Path = DATA) -> None:
    source = json.loads(SOURCE.read_bytes())
    later = {"_meta": meta("every call after the first of both rounds, in whole milliseconds"),
             "times": later_calls(source)}
    for name, data in (("uvpaa_first_ms", first_table(first_call(source))), ("uvpaa_ms", later)):
        (out / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n",
                                          encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write()
