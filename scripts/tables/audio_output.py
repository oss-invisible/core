"""The output latency of the generator (#419).

    python scripts/tables/audio_output.py

The latency a session declares to the engine is `audio.output_latency_ms`. Its table is written from
sources/audio-output-latency.json: the number of retail launches that read each latency, in frames, at 48 kHz.
The latency of shared-mode WASAPI is a first fill of 1056 frames plus whole periods of 480, so each count of frames
the source holds is a whole number of milliseconds.

Each latency of the source is one option, weighing its integer number of launches, in the order of the latency.
"""
from __future__ import annotations

import hashlib
import json
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "data" / "machine"
SOURCE = Path(__file__).resolve().parent / "sources" / "audio-output-latency.json"
SCRIPT = "scripts/tables/audio_output.py"
SOURCE_TEXT = ("the output latency of an AudioContext of retail Firefox 159 on Windows 11 at 48 kHz, one reading per "
               "launch (sources/audio-output-latency.json, captured in oss-invisible/RetailCaptures); each option "
               "weighs its launches")


def table() -> dict:
    raw = SOURCE.read_bytes()
    source = json.loads(raw)
    rows = []
    for row in sorted(source["rows"], key=lambda r: r["frames"]):
        ms = Fraction(row["frames"] * 1000, source["sample_rate"])
        if ms.denominator != 1:
            raise ValueError(f"{row['frames']} frames are not a whole number of milliseconds")
        rows.append({"value": ms.numerator, "weight": row["launches"]})
    return {"_meta": {"source": SOURCE_TEXT, "sha256": hashlib.sha256(raw).hexdigest(), "script": SCRIPT},
            "kind": "one", "parents": [], "rows": rows}


def write(out: Path = DATA) -> None:
    (out / "audio_output_latency.json").write_text(json.dumps(table(), indent=1, ensure_ascii=False) + "\n",
                                                   encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write()
