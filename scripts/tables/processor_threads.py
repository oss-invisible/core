"""The thread counts of the generator, a child of the GPU device (#419).

    python scripts/tables/processor_threads.py

threads.json gives each device of win_gfx_devices.json the counts of logical processors (navigator.hardwareConcurrency)
it can come with, and their weights:

* an integrated GPU, a device with a family, comes with its processor: its counts are those of the processors whose GPU
  is of its family (sources/integrated-gpu-processors.json). A card, a device without one, goes with any processor, so
  with every count;
* the counts weigh as main's Windows marginal weighs them (sources/windows-threads-of-main.json), read as main's
  generator read it: 2 to 64 threads, with a share of 0.004 or more. No public source measures how they weigh inside a
  family. Its odd counts are left out: they are Brave's, which reports a random count under Chrome's userAgent, and the
  one processor of these families with an odd count, a Celeron 7305 with 5, goes with them. So does a count the
  marginal does not have (18, under its cut).

A device whose family the processors file does not have, or whose PCI id is not one of its family's, stops it.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "_fpforge" / "data"
SOURCES = Path(__file__).resolve().parent / "sources"
PROCESSORS = SOURCES / "integrated-gpu-processors.json"
MARGINAL = SOURCES / "windows-threads-of-main.json"
SCRIPT = "scripts/tables/processor_threads.py"
SOURCE = ("the counts of the processors of each device's GPU family (sources/integrated-gpu-processors.json: gpu-db's "
          "families, the processor lists of Wikipedia and Intel), every count for a card; weighed by main's Windows "
          "marginal (sources/windows-threads-of-main.json), its odd counts left out")


def marginal() -> dict:
    """{count: share} of main's marginal as its generator read it, without the odd counts."""
    cores = json.loads(MARGINAL.read_text(encoding="utf-8"))["cores"]
    return {e["value"]: e["prob"] for e in cores
            if 2 <= e["value"] <= 64 and e["prob"] >= 0.004 and e["value"] % 2 == 0}


def counts_of(device: dict, families: dict) -> set:
    """The counts the processors of `device`'s family have, or None for a card."""
    if not device["family"]:
        return None
    family = families.get(device["family"])
    if family is None:
        raise SystemExit(f"{device['label']}: the processors file has no family {device['family']}")
    if device["device_id"].lower().removeprefix("0x") not in family["ids"]:
        raise SystemExit(f"{device['label']}: {device['device_id']} is not an id of {device['family']}")
    return {int(n) for n in family["threads"]}


def write(out: Path = DATA) -> None:
    raw = PROCESSORS.read_bytes()
    families = json.loads(raw)["families"]
    weights = marginal()
    devices = json.loads((DATA / "win_gfx_devices.json").read_text(encoding="utf-8"))["by_renderer"]
    rows = []
    for devs in devices.values():
        for device in devs:
            theirs = counts_of(device, families)
            counts = sorted(weights if theirs is None else theirs & set(weights))
            rows.append({"when": {"gpu.device": device["label"]},
                         "options": [{"value": n, "weight": weights[n]} for n in counts]})
    table = {"_meta": {"source": SOURCE, "sha256": hashlib.sha256(raw).hexdigest(),
                       "sha256 of the weights": hashlib.sha256(MARGINAL.read_bytes()).hexdigest(), "script": SCRIPT},
             "kind": "one", "parents": ["gpu.device"], "rows": rows}
    (out / "threads.json").write_text(json.dumps(table, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                      newline="\n")


if __name__ == "__main__":
    write()
