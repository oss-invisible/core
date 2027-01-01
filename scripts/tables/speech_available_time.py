"""How long `SpeechRecognition.available({processLocally: true})` takes on the persona when the engine answers it
itself, the fields `hardware.speech_available_first_ms` and `hardware.speech_available_ms`.

    python scripts/tables/speech_available_time.py

Retail Firefox 162 answers that call, for a language whose model is not installed, with one HEAD to Mozilla's model hub:
the first one sets up the connection (name lookup, TCP, TLS), the later ones go on the connection already open, and take
another time each. While a context has a proxy of its own the engine does not send that request and answers after the
declared time (`dom/media/webspeech/recognition/StealthSpeechRoad.h`):

    first = a whole millisecond between the smallest and the largest HEAD on a new connection measured
            (speech_available_first_ms.json)
    later = every HEAD on an open connection measured, each time in whole milliseconds with the calls that took it
            (speech_available_ms.json); the core draws sixteen of them for a seed, in streams of their own, and at each
            call the engine takes one of those at random

The time is that of a home line, whatever the line of the context: no page knows how far the person is from Mozilla's
model hub, so behind a slow proxy a page still reads a time a real machine takes.

Its limits, from sources/speech-available-time.json: one PC on one line, one day, curl and not Firefox.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "data" / "machine"
SOURCE = Path(__file__).resolve().parent / "sources" / "speech-available-time.json"
SCRIPT = "scripts/tables/speech_available_time.py"


def first_call(source: dict) -> range:
    """The whole milliseconds of a HEAD that sets up its connection."""
    firsts = source["new_connection_ms"]
    return range(round(min(firsts)), round(max(firsts)) + 1)


def later_calls(source: dict) -> list:
    """The HEADs on an open connection: each time in whole milliseconds, with how many calls took it."""
    calls = Counter(round(ms) for ms in source["open_connection_ms"])
    return [{"ms": ms, "calls": calls[ms]} for ms in sorted(calls)]


def meta(what: str) -> dict:
    raw = SOURCE.read_bytes()
    measured = json.loads(raw)["_meta"]
    return {"source": f"{what}; {measured['what']}; {measured['machine']}; {measured['tool']}; limit: "
                      f"{measured['limit']} (sources/speech-available-time.json)",
            "sha256": hashlib.sha256(raw).hexdigest(), "script": SCRIPT}


def first_table(times: range) -> dict:
    return {"_meta": meta("every whole millisecond from the smallest to the largest HEAD on a new connection"),
            "kind": "one", "parents": [], "rows": [{"value": ms, "weight": 1} for ms in times]}


def write(out: Path = DATA) -> None:
    source = json.loads(SOURCE.read_bytes())
    later = {"_meta": meta("every HEAD on an open connection, in whole milliseconds"), "times": later_calls(source)}
    tables = (("speech_available_first_ms", first_table(first_call(source))), ("speech_available_ms", later))
    for name, data in tables:
        (out / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n",
                                          encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write()
