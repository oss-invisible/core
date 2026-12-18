"""The processor family and the thread count of the generator (#419).

    python scripts/tables/processor_threads.py

A machine's processor decides its integrated GPU and its thread count. So the family of the processor is a field of
the profile, `hardware.cpu_family`, and the thread count (navigator.hardwareConcurrency) is its child. A family is the
processors that carry one integrated GPU family, and is named as gpu-db names that GPU family
(sources/integrated-gpu-processors.json).

cpu_families.json gives each device of win_gfx_devices.json the families it comes with:

* an integrated GPU, a device with a family, comes with the processors that carry it: that family alone;
* a card, a device without one, goes with any processor, so its family is drawn on its own: Intel or AMD as the
  report weighs the CPU vendors (cpuVendor), and inside a vendor each family as the report weighs its integrated GPU
  (gpuModel). The report does not cross the GPU with the processor: this takes the machines with a card to have the
  processor families of the machines without one.

threads.json gives each family its thread counts:

* the report counts physical cores (cpuCores), so a count of cores weighs as the report weighs it, among the counts
  the processors of the family have. The counts the report does not name share its "Other" equally;
* the processors of the family with that many cores give the threads, each thread count weighing by the number of
  those processors that have it: 2 cores are 2 threads on a Celeron and 4 on a Core i3. That is the specification of
  each processor, from the pages sources/integrated-gpu-processors.json names;
* a processor with an odd thread count is left out, here the Celeron 7305 with 5: no Windows machine under Firefox's
  userAgent reports an odd count (the invariant of the even count, tests/_no_impossible_value.py).

A device whose family the processors file does not have, or whose PCI id is not one of its family's, stops it.
"""
from __future__ import annotations

import hashlib
import json
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "_fpforge" / "data"
SOURCES = Path(__file__).resolve().parent / "sources"
PROCESSORS = SOURCES / "integrated-gpu-processors.json"
REPORT = SOURCES / "mozilla-hardware-report.json"
SCRIPT = "scripts/tables/processor_threads.py"
#: The PCI vendor of a family's integrated GPU -> the report's figure for that vendor's processors.
CPU_VENDOR = {"0x8086": "cpuVendor_GenuineIntel", "0x1002": "cpuVendor_AuthenticAMD"}
FAMILIES_SOURCE = ("an integrated device: the family of the processors that carry it (win_gfx_devices.json, "
                   "sources/integrated-gpu-processors.json). A card: the family on its own, Intel or AMD by the "
                   "report's cpuVendor and inside a vendor by the report's gpuModel of each family "
                   "(sources/mozilla-hardware-report.json)")
THREADS_SOURCE = ("the processors of each family with their cores and threads (sources/integrated-gpu-processors.json: "
                  "gpu-db's families, the processor lists of Wikipedia and Intel); a count of cores weighs by the "
                  "report's cpuCores (sources/mozilla-hardware-report.json), the counts it does not name sharing its "
                  "Other equally, and its thread counts by the number of processors that have each; the processors "
                  "with an odd thread count left out")


def share(figures: dict, key: str) -> Fraction:
    """A figure of the report as the exact decimal it is written as."""
    return Fraction(repr(figures[key]))


def weight(value: Fraction) -> float:
    return round(float(value), 6)


def kept(family: dict) -> list:
    """The processors of a family that a Windows machine under Firefox can report: those with an even thread count."""
    return [p for p in family["processors"] if p["threads"] % 2 == 0]


def cores_weights(figures: dict, families: dict) -> dict:
    """{a count of cores: its share in the report}, for every count a kept processor has. The counts the report does
    not name share its "Other" equally."""
    counts = sorted({p["cores"] for family in families.values() for p in kept(family)})
    unnamed = [c for c in counts if f"cpuCores_{c}" not in figures]
    return {c: share(figures, f"cpuCores_{c}") if c not in unnamed else share(figures, "cpuCores_Other") / len(unnamed)
            for c in counts}


def threads_of(family: dict, cores: dict) -> dict:
    """{a thread count: its share} for a family: the cores as `cores` weighs them among the family's own, and for
    each count of cores the thread counts by the number of processors that have them."""
    by_cores: dict = {}
    for p in kept(family):
        by_cores.setdefault(p["cores"], []).append(p["threads"])
    total = sum(cores[c] for c in by_cores)
    out: dict = {}
    for c, threads in by_cores.items():
        for t in set(threads):
            out[t] = out.get(t, 0) + cores[c] / total * Fraction(threads.count(t), len(threads))
    return dict(sorted(out.items()))


def families_of(devices: dict, families: dict) -> tuple:
    """({device: its family, None for a card}, {family: the report's figure of its vendor's processors})."""
    family_of, vendor_of = {}, {}
    for devs in devices.values():
        for device in devs:
            name = device["family"]
            family_of[device["label"]] = name or None
            if not name:
                continue
            if name not in families:
                raise SystemExit(f"{device['label']}: the processors file has no family {name}")
            if device["device_id"].lower().removeprefix("0x") not in families[name]["ids"]:
                raise SystemExit(f"{device['label']}: {device['device_id']} is not an id of {name}")
            if device["vendor_id"].lower() not in CPU_VENDOR:
                raise SystemExit(f"{device['label']}: no processor vendor for the PCI vendor {device['vendor_id']}")
            vendor = CPU_VENDOR[device["vendor_id"].lower()]
            if vendor_of.setdefault(name, vendor) != vendor:
                raise SystemExit(f"{name}: its devices are of two vendors")
    return family_of, vendor_of


def on_its_own(figures: dict, vendor_of: dict) -> dict:
    """{family: its share} for a machine with a card: the vendor by cpuVendor, the family inside it by gpuModel."""
    all_vendors = sum(share(figures, vendor) for vendor in set(vendor_of.values()))
    out = {}
    for name, vendor in vendor_of.items():
        inside = sum(share(figures, f"gpuModel_{n}") for n, v in vendor_of.items() if v == vendor)
        out[name] = share(figures, vendor) / all_vendors * share(figures, f"gpuModel_{name}") / inside
    return out


def tables() -> dict:
    """{"cpu_families": the table, "threads": the table}."""
    raw, report = PROCESSORS.read_bytes(), REPORT.read_bytes()
    families, figures = json.loads(raw)["families"], json.loads(report)["figures"]
    devices = json.loads((DATA / "win_gfx_devices.json").read_text(encoding="utf-8"))["by_renderer"]
    family_of, vendor_of = families_of(devices, families)
    own = on_its_own(figures, vendor_of)
    cores = cores_weights(figures, {name: families[name] for name in vendor_of})
    meta = {"sha256": hashlib.sha256(raw).hexdigest(),
            "sha256 of the report's figures": hashlib.sha256(report).hexdigest(), "script": SCRIPT}
    cpu_rows = [{"when": {"gpu.device": label},
                 "options": ([{"value": name, "weight": 1}] if name else
                             [{"value": n, "weight": weight(own[n])} for n in families if n in own])}
                for label, name in family_of.items()]
    thread_rows = [{"when": {"hardware.cpu_family": name},
                    "options": [{"value": t, "weight": weight(w)}
                                for t, w in threads_of(families[name], cores).items()]}
                   for name in families if name in vendor_of]
    return {"cpu_families": {"_meta": {"source": FAMILIES_SOURCE, **meta}, "kind": "one", "parents": ["gpu.device"],
                             "rows": cpu_rows},
            "threads": {"_meta": {"source": THREADS_SOURCE, **meta}, "kind": "one",
                        "parents": ["hardware.cpu_family"], "rows": thread_rows}}


def write(out: Path = DATA) -> None:
    for name, table in tables().items():
        (out / f"{name}.json").write_text(json.dumps(table, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                          newline="\n")


if __name__ == "__main__":
    write()
