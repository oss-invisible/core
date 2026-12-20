"""The tables of the generator of main (7e81d82) that no public source replaces yet, in the format of #419, with the
shares they give unchanged.

Each table it writes is replaced by the script of its public source (the table of step 0 in #419); until then this is
where it comes from. The GPU personas and devices are mozilla_hardware.py's, the processor families and the thread
counts processor_threads.py's, the screens mozilla_hardware.py's.
What it changes is the shape, not the shares:

  * the render-noise seed is the clean list without its duplicated 5.

    python scripts/tables/from_the_tables_of_main.py

It reads them from the commit of main, not from the working tree, where they are gone.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "_fpforge" / "data"
SCRIPT = "scripts/tables/from_the_tables_of_main.py"
COMMIT = "7e81d82"
MAIN = f"the generator of main {COMMIT}"
#: `CLEAN_RENDER_SEEDS` of _webgl_personas.py on main, whose second 5 only kept the slots of a cumulative walk.
CLEAN_RENDER_SEEDS = [5, 5, 6, 9, 11, 16, 19, 20, 28]


def _at_main(path):
    return subprocess.run(["git", "-C", str(ROOT), "show", f"{COMMIT}:{path}"], check=True, capture_output=True).stdout


def _read(name):
    raw = _at_main(f"src/invisible_core/_fpforge/data/{name}")
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def _share(value):
    return Fraction(Decimal(repr(value)))


def _weight(fraction):
    """A weight in the JSON: the shortest decimal that reads back as the same float."""
    return float(fraction)


def _write(name, source, sha256, rows, parents=(), kind="one"):
    table = {"_meta": {"source": source, "sha256": sha256, "script": SCRIPT}, "kind": kind,
             "parents": list(parents), "rows": rows}
    (DATA / f"{name}.json").write_text(json.dumps(table, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                       newline="\n")


def _options(shares):
    return [{"value": value, "weight": _weight(share)} for value, share in shares]


def render_noise_seeds():
    seeds = sorted(set(CLEAN_RENDER_SEEDS))
    source_sha = hashlib.sha256(_at_main("src/invisible_core/_webgl_personas.py")).hexdigest()
    _write("webgl_render_noise_seeds", f"{MAIN}: CLEAN_RENDER_SEEDS of _webgl_personas.py, a calibrated list and not a "
                                       "share of users, without its duplicated 5", source_sha,
           _options((s, 1) for s in seeds))


def media_enumeration():
    sha = hashlib.sha256(_at_main("src/invisible_core/_fpforge/_sampler.py")).hexdigest()
    _write("media_enumeration_ms", f"{MAIN}: derive_media_enumeration_ms of _sampler.py, every millisecond from 240 to "
                                   "640, the range of one machine on retail Firefox 151", sha,
           _options((ms, 1) for ms in range(240, 641)))


def browsing_history():
    pool, pool_sha = _read("browsing_pool.json")
    table, _ = _read("cpt_browsing_given_class.json")
    rows = [{"when": {"gpu.class_tier": klass},
             "options": [{"value": site, "weight": table["table"][klass].get(site["name"], 0)}
                         for site in pool["entries"]]}
            for klass in table["table"]]
    _write("browsing_history", f"{MAIN}: browsing_pool.json, each site with its probability of "
                               "cpt_browsing_given_class.json", pool_sha, rows, parents=["gpu.class_tier"], kind="each")


if __name__ == "__main__":
    render_noise_seeds()
    media_enumeration()
    browsing_history()
