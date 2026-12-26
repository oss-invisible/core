"""How long `isUserVerifyingPlatformAuthenticatorAvailable()` takes on the persona, the fields `hardware.uvpaa_first_ms`
and `hardware.uvpaa_ms`.

    python scripts/tables/uvpaa_time.py

Retail Firefox asks webauthn.dll each time a page calls, and Windows answers after a while: the first call of a browser
session loads the answer, the later ones take a few milliseconds. The engine answers with the declared value and waits
as long (`dom/webauthn/StealthWebAuthnCapabilities.h`). Both fields are drawn from the seed in streams of their own,
with the declared authenticator as parent:

    a machine without Windows Hello: 0 and 0, the engine does not wait
    with it: first  = a whole millisecond between the smallest and the largest first call measured
             after  = a whole millisecond between the medians of the later calls of the two rounds

The first process of the first round is left out of `first`: it read the dll and started Windows' service from a cold
machine, once since boot (568.9 ms against at most 73.4 for the other 19).

Its limits, from sources/uvpaa-time.json: one PC with Windows Hello.
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics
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


def later_calls(source: dict) -> range:
    """The whole milliseconds of the calls after it."""
    medians = [statistics.median([ms for process in round_["next_ms"] for ms in process]) for round_ in source["rounds"]]
    return range(math.floor(min(medians)), math.floor(max(medians)) + 1)


def table(times: range, what: str) -> dict:
    raw = SOURCE.read_bytes()
    measured = json.loads(raw)["_meta"]
    meta = {"source": f"{what}; {measured['what']}; {measured['machine']}; {measured['webauthn.dll']}; limit: "
                      f"{measured['limit']} (sources/uvpaa-time.json)",
            "sha256": hashlib.sha256(raw).hexdigest(), "script": SCRIPT}
    return {"_meta": meta, "kind": "one", "parents": [PARENT],
            "rows": [{"when": {PARENT: False}, "options": [{"value": 0, "weight": 1}]},
                     {"when": {PARENT: True}, "options": [{"value": ms, "weight": 1} for ms in times]}]}


def write(out: Path = DATA) -> None:
    source = json.loads(SOURCE.read_bytes())
    for name, times, what in (
            ("uvpaa_first_ms", first_call(source), "every whole millisecond from the smallest to the largest first call"),
            ("uvpaa_ms", later_calls(source), "every whole millisecond between the two medians of the later calls")):
        (out / f"{name}.json").write_text(json.dumps(table(times, what), indent=1, ensure_ascii=False) + "\n",
                                          encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write()
