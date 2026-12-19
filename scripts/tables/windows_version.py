"""The Windows version of the generator (#419).

    python scripts/tables/windows_version.py

The version a session declares to the engine is `10.0.<build>.<ubr>`, a field of the profile,
`desktop.windows_version`. Its table is written from sources/windows-version.json: the joint frequency of (build,
UBR) among the installations of Firefox 159 on Windows 11 that sent a crash report in the window its `_meta` names,
from Mozilla crash-stats (the capture is kept in oss-invisible/DualStack, the file's `_meta.source`).

Each (build, UBR) of the source is one option, weighing its integer number of installations, in the order of
(build, UBR). The weights are integers, so the table is the same bytes on every Python.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "_fpforge" / "data"
SOURCE = Path(__file__).resolve().parent / "sources" / "windows-version.json"
SCRIPT = "scripts/tables/windows_version.py"
SOURCE_TEXT = ("the installations of Firefox 159 on Windows 11 per (build, UBR), counted from the crash reports of "
               "Mozilla crash-stats (sources/windows-version.json, captured in oss-invisible/DualStack); each "
               "option weighs its installations")


def table() -> dict:
    raw = SOURCE.read_bytes()
    rows = sorted((r["build"], r["ubr"], r["installs"]) for r in json.loads(raw)["rows"])
    return {"_meta": {"source": SOURCE_TEXT, "sha256": hashlib.sha256(raw).hexdigest(), "script": SCRIPT},
            "kind": "one", "parents": [],
            "rows": [{"value": f"10.0.{build}.{ubr}", "weight": installs} for build, ubr, installs in rows]}


def write(out: Path = DATA) -> None:
    (out / "windows_versions.json").write_text(json.dumps(table(), indent=1, ensure_ascii=False) + "\n",
                                               encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write()
