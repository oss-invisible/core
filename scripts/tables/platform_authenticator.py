"""Whether the persona has a platform authenticator (Windows Hello), the field `hardware.platform_authenticator`.

    python scripts/tables/platform_authenticator.py

A page reads it from `isUserVerifyingPlatformAuthenticatorAvailable()`, so the core declares it: without it the engine
asks the host's webauthn.dll. It is drawn from the seed in a stream of its own, with the declared Windows version as
parent, and the weight of yes is a formula of two sources:

    p(g) = mean * r(g) / sum over h of share(h) * r(h)

`mean` is the share of the devices of Firefox on Windows with a platform authenticator ready, `r(g)` the share of the
devices of the Windows generation `g` (10 or 11) that are ready (both from sources/platform-authenticator.json), and
`share(h)` the share of the declared versions that belong to the generation `h`, from the table `windows_versions`.
The mean of p over the declared versions is `mean`.

The table has one row for each declared version, so a generation a later table declares gets its own weight here. The
weights are integers in parts of a million, so the table is the same bytes on every Python.
"""
from __future__ import annotations

import hashlib
import json
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "data" / "machine"
SOURCE = Path(__file__).resolve().parent / "sources" / "platform-authenticator.json"
SCRIPT = "scripts/tables/platform_authenticator.py"
SOURCE_TEXT = ("the share of Windows devices with a platform authenticator ready, per generation and for Firefox on "
               "Windows (sources/platform-authenticator.json, Corbado passkey benchmark 2026), redistributed over the "
               "declared Windows versions (windows_versions.json) so that their mean is the share of Firefox on Windows")
#: The first build of Windows 11: a declared version below it is Windows 10.
FIRST_WINDOWS_11_BUILD = 22000
PARTS = 1_000_000


def generation(version: str) -> int:
    """10 or 11, from `10.0.<build>.<ubr>`."""
    return 11 if int(version.split(".")[2]) >= FIRST_WINDOWS_11_BUILD else 10


def weights(versions: list) -> dict:
    """{generation: the parts in PARTS that have a platform authenticator}, over the declared versions, each a
    (version, weight) pair."""
    source = json.loads(SOURCE.read_bytes())
    mean = Fraction(source["firefox_on_windows_percent"], 100)
    ready = {int(g): percent for g, percent in source["windows_percent"].items()}
    share: dict = {}
    for version, weight in versions:
        share[generation(version)] = share.get(generation(version), 0) + weight
    total = sum(share.values())
    weighted = sum(Fraction(weight, total) * ready[g] for g, weight in share.items())
    return {g: round(mean * ready[g] / weighted * PARTS) for g in share}


def table() -> dict:
    raw = SOURCE.read_bytes()
    declared = json.loads((DATA / "windows_versions.json").read_bytes())["rows"]
    versions = [(r["value"], r["weight"]) for r in declared]
    yes = weights(versions)
    return {"_meta": {"source": SOURCE_TEXT, "sha256": hashlib.sha256(raw).hexdigest(), "script": SCRIPT},
            "kind": "one", "parents": ["windows_version"],
            "rows": [{"when": {"windows_version": version},
                      "options": [{"value": False, "weight": PARTS - yes[generation(version)]},
                                  {"value": True, "weight": yes[generation(version)]}]}
                     for version, _ in versions]}


def write(out: Path = DATA) -> None:
    (out / "platform_authenticator.json").write_text(json.dumps(table(), indent=1, ensure_ascii=False) + "\n",
                                                     encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write()
