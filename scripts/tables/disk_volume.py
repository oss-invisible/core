"""The disk of a machine: ``disk_sizes.json`` and ``disk_reserved.json``.

disk_sizes.json is the size a disk is sold with, in GB of 10^9 bytes. The survey
(sources/steam-hardware-survey-disk.json) names its classes in binary units, so a
disk of 256 GB reads 238 and falls in "100 GB to 249 GB", one of 512 GB (476)
in "250 GB to 499 GB", those of 1000 GB (931) and 1024 GB (953) in "750 GB to
999 GB" and one of 2000 GB in "Above 1 TB". Two choices: "500 GB to 749 GB"
counts for 512 GB, and the class of the 1 TB disks is halved between 1000 and
1024 GB. Disks under 100 GB are left out.

Two limits of the source. The survey counts the total space of ALL the drives of
a PC, not of the Windows disk alone, so the share of the class above 1 TB is a
maximum for that disk. The halving between 1000 and 1024 GB is a choice, which no
source measures.

disk_reserved.json is what a Windows installation takes beside the system volume,
in MiB: the EFI partition (100, 200 or 260, each as likely), the 16 MiB reserved
partition and the recovery partition (500 to 1100, each MiB as likely).
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "data" / "machine"
SURVEY = Path(__file__).resolve().parent / "sources" / "steam-hardware-survey-disk.json"
SCRIPT = "scripts/tables/disk_volume.py"
EFI_MIB = (100, 200, 260)
MSR_MIB = 16
RECOVERY_MIB = range(500, 1101)
SIZES_SOURCE = ("the total drive space of sources/steam-hardware-survey-disk.json, each class given to the disk sizes "
                "that read inside it")
RESERVED_SOURCE = ("a Windows installation: an EFI partition of 100, 200 or 260 MiB, the 16 MiB Microsoft reserved "
                   "partition and a recovery partition of 500 to 1100 MiB (our choice of the ranges' shares: uniform)")


def sizes(percent: dict) -> dict:
    """{GB: its share of the machines}."""
    share = {name: Fraction(repr(value)) for name, value in percent.items()}
    one_tb = share["750 GB to 999 GB"] / 2
    return {256: share["100 GB to 249 GB"],
            512: share["250 GB to 499 GB"] + share["500 GB to 749 GB"],
            1000: one_tb, 1024: one_tb,
            2000: share["Above 1 TB"]}


def tables() -> dict:
    """{"disk_sizes": the table, "disk_reserved": the table}."""
    raw = SURVEY.read_bytes()
    meta = {"sha256": hashlib.sha256(raw).hexdigest(), "script": SCRIPT}
    shares = sizes(json.loads(raw)["percent"])
    total = sum(shares.values())
    reserved = Counter(efi + MSR_MIB + recovery for efi in EFI_MIB for recovery in RECOVERY_MIB)
    return {"disk_sizes": {"_meta": {"source": SIZES_SOURCE, **meta}, "kind": "one", "parents": [],
                           "rows": [{"value": gb, "weight": round(float(s / total), 6)} for gb, s in shares.items()]},
            "disk_reserved": {"_meta": {"source": RESERVED_SOURCE, **meta}, "kind": "one", "parents": [],
                              "rows": [{"value": mib, "weight": float(n)} for mib, n in sorted(reserved.items())]}}


def write(out: Path = DATA) -> None:
    for name, table in tables().items():
        (out / f"{name}.json").write_text(json.dumps(table, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                          newline="\n")


if __name__ == "__main__":
    write()
