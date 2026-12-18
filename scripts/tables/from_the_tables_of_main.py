"""The tables of the generator of main (7e81d82) that no public source replaces yet, in the format of #419, with the
shares they give unchanged.

Each table it writes is replaced by the script of its public source (the table of step 0 in #419); until then this is
where it comes from. The GPU personas and devices are mozilla_hardware.py's, the thread counts processor_threads.py's.
What it changes is the shape, not the shares:

  * the screen and the hidden tier: P(screen | class) is the sum over the tiers of P(tier | class) P(screen | class,
    tier), so the tier, whose only other child was the storage quota, a constant now, goes;
  * the render-noise seed is the clean list without its duplicated 5;
  * the Windows thread marginal of main, which processor_threads.py weighs the counts with, is kept whole in
    sources/windows-threads-of-main.json.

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
SOURCES = Path(__file__).resolve().parent / "sources"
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


def screens():
    screen, screen_sha = _read("cpt_screen_given_class_tier.json")
    tiers, _ = _read("cpt_intra_tier_given_class.json")
    rows = []
    for klass, tier_rows in tiers["table"].items():
        shares = defaultdict(Fraction)
        order = []
        for tier in tier_rows:
            for option in screen["table"][json.dumps([klass, tier["value"]])]:
                v = option["value"]
                key = (int(v["w"]), int(v["h"]), float(v["dpr"]))
                if key not in shares:
                    order.append(key)
                shares[key] += _share(tier["prob"]) * _share(option["prob"])
        rows.append({"when": {"gpu.class_tier": klass},
                     "options": _options(({"width": w, "height": h, "dpr": dpr}, shares[(w, h, dpr)])
                                         for w, h, dpr in order)})
    _write("screens", f"{MAIN}: cpt_screen_given_class_tier.json summed over cpt_intra_tier_given_class.json",
           screen_sha, rows, parents=["gpu.class_tier"])


def threads():
    raw = _at_main("src/invisible_core/_fpforge/data/win_hw_marginals.json")
    marginals = json.loads(raw)
    kept = {"_meta": {"source": f"win_hw_marginals.json of {MAIN}, whose _meta says: {marginals['_meta']['source']}",
                      "sha256 of the file": hashlib.sha256(raw).hexdigest(), "script": SCRIPT},
            "cores": [{"value": int(e["value"]), "prob": e["prob"]} for e in marginals["cores"]]}
    SOURCES.joinpath("windows-threads-of-main.json").write_text(json.dumps(kept, indent=1) + "\n", encoding="utf-8",
                                                                newline="\n")


def audio():
    table, sha = _read("cpt_audio_given_class.json")
    rows = [{"when": {"gpu.class_tier": klass},
             "options": _options(({"sample_rate": int(o["value"]["rate"]),
                                   "output_latency_ms": int(o["value"]["latency"]),
                                   "max_channel_count": int(o["value"]["channels"])}, _share(o["prob"]))
                                 for o in options)}
            for klass, options in table["table"].items()]
    _write("audio", f"{MAIN}: cpt_audio_given_class.json", sha, rows, parents=["gpu.class_tier"])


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
    screens()
    threads()
    audio()
    media_enumeration()
    browsing_history()
