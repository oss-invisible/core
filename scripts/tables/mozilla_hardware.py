"""The GPU tables of the generator from Firefox's public hardware report (#419).

    python scripts/tables/mozilla_hardware.py fetch <week> [--from <file>] [--update]   check the figures kept
    python scripts/tables/mozilla_hardware.py                                           write the tables from them

The report gives, week by week, the shares of GPU vendors and of GPU families (the primary GPU) among the users of
Firefox release on every system. It crosses nothing, and it groups the values under 1% as "Other". `fetch` keeps the
figures of one week, with the sha256 of the whole report, in sources/mozilla-hardware-report.json; the tables are
written from that file and from the devices of _fpforge/data/win_gfx_devices.json, with nothing else.

Once a snapshot is kept, `fetch` only checks it: it exits with an error if the report or the week is not the kept one,
and leaves the file as it is when they are. `--update` keeps a new snapshot.

gpu_personas.json: a persona weighs its vendor's share among Intel, AMD and NVIDIA (Apple's GPUs and the others are
none a Windows persona presents). A vendor with two personas, Intel and the two strings Firefox shows its integrated
GPUs as, splits its share between them by the shares of the families whose devices each declares.

gpu_devices.json: inside a persona, a device with a family weighs its family's share, and the devices with none (the
discrete cards) share equally what the vendor's share leaves beyond the families the report names for it. No NVIDIA
family reaches 1%, so NVIDIA's devices weigh the same.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import sys
import urllib.request
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "_fpforge" / "data"
EXTRACT = Path(__file__).resolve().parent / "sources" / "mozilla-hardware-report.json"
REPORT = "https://analysis-output.telemetry.mozilla.org/public-data-report/hardware/hwsurvey-weekly.json"
SCRIPT = "scripts/tables/mozilla_hardware.py"
VENDORS = ("Intel", "AMD", "NVIDIA")
#: The prefix of the report's family names, by vendor (gfx's device families: gen9-coffeelake-gt2, GFX9-RENOIR).
FAMILY_PREFIX = {"Intel": "gen", "AMD": "GFX"}


def fetch(week: str, path: str = "", update: bool = False) -> None:
    """Check the kept snapshot against `week` of the report (downloaded or read from `path`); `update` keeps it anew."""
    raw = Path(path).read_bytes() if path else urllib.request.urlopen(REPORT, timeout=60).read()
    figures = next((w for w in json.loads(raw) if w["date"] == week), None)
    if figures is None:
        raise SystemExit(f"the report has no week {week}")
    sha256 = hashlib.sha256(raw).hexdigest()
    if EXTRACT.exists() and not update:
        kept = json.loads(EXTRACT.read_text(encoding="utf-8"))["_meta"]
        differs = []
        if sha256 != kept["sha256 of the report"]:
            differs.append(f"the report has sha256 {sha256}, the kept one {kept['sha256 of the report']}")
        if week != kept["week"]:
            differs.append(f"the week asked is {week}, the kept one {kept['week']}")
        if differs:
            raise SystemExit("the report is not the snapshot kept: " + "; ".join(differs)
                             + ". Add --update to keep a new snapshot.")
        print(f"the snapshot kept is the same (week {week}, sha256 {sha256})")
        return
    EXTRACT.parent.mkdir(parents=True, exist_ok=True)
    kept = {"_meta": {"source": REPORT, "week": week, "sha256 of the report": sha256,
                      "kept on": datetime.date.today().isoformat(), "script": SCRIPT},
            "figures": {k: v for k, v in sorted(figures.items()) if k != "date"}}
    EXTRACT.write_text(json.dumps(kept, indent=1) + "\n", encoding="utf-8", newline="\n")


def _brand(renderer: str) -> str:
    return renderer.split("(", 1)[1].split(",", 1)[0]


def _write(out: Path, name: str, source: str, sha256: str, rows, parents=()) -> None:
    table = {"_meta": {"source": source, "sha256": sha256, "script": SCRIPT}, "kind": "one",
             "parents": list(parents), "rows": rows}
    (out / f"{name}.json").write_text(json.dumps(table, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                      newline="\n")


def write(out: Path = DATA) -> None:
    raw = EXTRACT.read_bytes()
    kept = json.loads(raw)
    week, figures, sha256 = kept["_meta"]["week"], kept["figures"], hashlib.sha256(raw).hexdigest()
    # Exact fractions: a sum of floats is not the same on every Python (3.12 compensates it, 3.11 does not), and a
    # table is the same bytes wherever it is written.
    vendor = {v: Fraction(repr(figures[f"gpuVendor_{v}"])) for v in VENDORS}
    family = {k[len("gpuModel_"):]: Fraction(repr(v)) for k, v in figures.items() if k.startswith("gpuModel_")}
    named = {v: sum(s for f, s in family.items() if f.startswith(p)) for v, p in FAMILY_PREFIX.items()}
    devices = json.loads((DATA / "win_gfx_devices.json").read_text(encoding="utf-8"))["by_renderer"]
    pool = json.loads((DATA / "webgl_gpu_pool.json").read_text(encoding="utf-8"))["win"]
    vendors = {e["prefs"]["zoom.stealth.webgl.renderer"]: e["prefs"]["zoom.stealth.webgl.vendor"] for e in pool}

    def of(renderer):
        return sum(family[d["family"]] for d in devices[renderer] if d["family"])

    report = f"Firefox Public Data Report, hardware, week of {week} ({REPORT})"
    personas = []
    for renderer in devices:
        brand = _brand(renderer)
        siblings = [r for r in devices if _brand(r) == brand]
        share = vendor[brand] * (of(renderer) / sum(of(r) for r in siblings) if len(siblings) > 1 else 1)
        personas.append({"value": {"renderer": renderer, "vendor": vendors[renderer]}, "weight": float(share)})
    _write(out, "gpu_personas", f"{report}: each vendor's share among Intel, AMD and NVIDIA, Intel's split between its "
                                "two strings by the shares of their devices' families", sha256, personas)
    rows = []
    for renderer, devs in devices.items():
        brand = _brand(renderer)
        bare = [d for d in devs if not d["family"]]
        rest = (vendor[brand] - named.get(brand, 0)) / len(bare) if bare else Fraction(0)
        rows.append({"when": {"gpu.renderer": renderer},
                     "options": [{"value": d["label"], "weight": float(family[d["family"]] if d["family"] else rest)}
                                 for d in devs]})
    _write(out, "gpu_devices", f"{report}: a device with a family weighs its family's share, the others share equally "
                               "what their vendor's share leaves beyond its named families; the devices are "
                               "win_gfx_devices.json's", sha256, rows, parents=["gpu.renderer"])


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"]:
        args = sys.argv[2:]
        update = "--update" in args
        args = [a for a in args if a != "--update"]
        if len(args) == 1:
            fetch(args[0], update=update)
        elif len(args) == 3 and args[1] == "--from":
            fetch(args[0], args[2], update)
        else:
            raise SystemExit(__doc__)
    elif len(sys.argv) == 1:
        write()
    else:
        raise SystemExit(__doc__)
