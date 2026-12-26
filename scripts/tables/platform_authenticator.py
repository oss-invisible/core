"""Whether the persona has a platform authenticator (Windows Hello), the field `hardware.platform_authenticator`.

    python scripts/tables/platform_authenticator.py

A page reads it from `isUserVerifyingPlatformAuthenticatorAvailable()`, so the core declares it: without it the engine
asks the host's webauthn.dll. It is drawn from the seed in a stream of its own, with the declared Windows version as
parent, and the weight of yes is a formula of three figures:

    p(g) = mean * r(g) / (sum over h of share(h) * r(h) / sum over h of share(h))

`mean` is the share of the devices of Firefox on Windows with a platform authenticator ready and `r(g)` the share of the
devices of the Windows generation `g` (10 or 11) that are ready (both from sources/platform-authenticator.json), and
`share(h)` the share of the users of Firefox on the generation `h`, from Firefox's public hardware report
(sources/mozilla-hardware-report.json, `REPORT_KEYS`). The mean of p over those users is `mean`; the mean over the
declared versions is the p of the generations they belong to.

Its limits: the two sources have different periods (the table says which), and the report's Windows 7 and 8 users are
left out, because the first source gives no readiness for them.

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
REPORT = Path(__file__).resolve().parent / "sources" / "mozilla-hardware-report.json"
SCRIPT = "scripts/tables/platform_authenticator.py"
SOURCE_TEXT = ("the share of Windows devices with a platform authenticator ready, per generation and for Firefox on "
               "Windows (sources/platform-authenticator.json, Corbado passkey benchmark 2026), redistributed between "
               "Windows 10 and 11 by their shares among the users of Firefox (sources/mozilla-hardware-report.json) so "
               "that the mean over those users is the share of Firefox on Windows")
#: The figure of the hardware report that is the share of each Windows generation among the users of Firefox.
REPORT_KEYS = {10: "osName_Windows_NT-10.0", 11: "osName_Windows_NT-10.0.2xxxx"}
#: The first build of Windows 11: a declared version below it is Windows 10.
FIRST_WINDOWS_11_BUILD = 22000
PARTS = 1_000_000


def generation(version: str) -> int:
    """10 or 11, from `10.0.<build>.<ubr>`."""
    return 11 if int(version.split(".")[2]) >= FIRST_WINDOWS_11_BUILD else 10


def weights() -> dict:
    """{generation: the parts in PARTS that have a platform authenticator}."""
    source = json.loads(SOURCE.read_bytes())
    figures = json.loads(REPORT.read_bytes())["figures"]
    mean = Fraction(source["firefox_on_windows_percent"], 100)
    ready = {int(g): percent for g, percent in source["windows_percent"].items()}
    share = {g: Fraction(repr(figures[key])) for g, key in REPORT_KEYS.items()}
    weighted = sum(share[g] * ready[g] for g in share) / sum(share.values())
    return {g: round(mean * ready[g] / weighted * PARTS) for g in share}


def table() -> dict:
    raw, report = SOURCE.read_bytes(), REPORT.read_bytes()
    periods = (f"the sources have different periods: {json.loads(raw)['_meta']['period']}; windows_10_and_11_shares: "
               f"week {json.loads(report)['_meta']['week']}")
    declared = json.loads((DATA / "windows_versions.json").read_bytes())["rows"]
    yes = weights()
    meta = {"source": f"{SOURCE_TEXT}; {periods}", "sha256": hashlib.sha256(raw).hexdigest(),
            "sha256 of the report's figures": hashlib.sha256(report).hexdigest(), "script": SCRIPT}
    return {"_meta": meta, "kind": "one", "parents": ["windows_version"],
            "rows": [{"when": {"windows_version": version},
                      "options": [{"value": False, "weight": PARTS - yes[generation(version)]},
                                  {"value": True, "weight": yes[generation(version)]}]}
                     for version in (row["value"] for row in declared)]}


def write(out: Path = DATA) -> None:
    (out / "platform_authenticator.json").write_text(json.dumps(table(), indent=1, ensure_ascii=False) + "\n",
                                                     encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write()
