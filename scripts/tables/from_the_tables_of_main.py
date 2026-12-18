"""The tables of the generator of main (7e81d82), in the format of #419, with the shares they give unchanged.

Each table it writes is replaced by the script of its public source (the table of step 0 in #419); until then this is
where it comes from. What it changes is the shape, not the shares:

  * the 14 Windows slots of webgl_gpu_pool.json are 4 personas: the slots of one renderer and vendor carry the same
    prefs, so their weights add up;
  * the device is a child of the persona: each slot that names its device gives it its weight, and the others share
    theirs out over the devices of the bucket by their weights, as `choose_gfx_device` did;
  * the screen and the hidden tier: P(screen | class) is the sum over the tiers of P(tier | class) P(screen | class,
    tier), so the tier, whose only other child was the storage quota, a constant now, goes;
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


def gpu():
    pool, pool_sha = _read("webgl_gpu_pool.json")
    devices, devices_sha = _read("win_gfx_devices.json")
    slots = pool["win"]
    personas = defaultdict(Fraction)
    for slot in slots:
        key = (slot["prefs"]["zoom.stealth.webgl.renderer"], slot["prefs"]["zoom.stealth.webgl.vendor"])
        personas[key] += _share(slot["prob"])
    _write("gpu_personas", f"{MAIN}: webgl_gpu_pool.json, its 14 Windows slots as 4 personas", pool_sha,
           _options(({"renderer": r, "vendor": v}, w) for (r, v), w in personas.items()))
    rows = []
    for (renderer, _), total in personas.items():
        bucket = devices["by_renderer"][renderer]
        drawable = [d for d in bucket if not d.get("slot_only")]
        sum_drawable = sum(_share(d["weight"]) for d in drawable)
        mix = defaultdict(Fraction)
        for slot in slots:
            if slot["prefs"]["zoom.stealth.webgl.renderer"] != renderer:
                continue
            share = _share(slot["prob"]) / total
            if slot.get("device"):
                mix[slot["device"]] += share
            else:
                for d in drawable:
                    mix[d["label"]] += share * _share(d["weight"]) / sum_drawable
        rows.append({"when": {"gpu.renderer": renderer},
                     "options": _options((label, mix[label]) for label in [d["label"] for d in bucket] if mix[label])})
    _write("gpu_devices", f"{MAIN}: win_gfx_devices.json, the devices of each persona as choose_gfx_device and the "
                          "slots of webgl_gpu_pool.json declared them", devices_sha, rows, parents=["gpu.renderer"])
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
    marginals, sha = _read("win_hw_marginals.json")
    rows = [(int(e["value"]), _share(e["prob"])) for e in marginals["cores"]
            if 2 <= int(e["value"]) <= 64 and e["prob"] >= 0.004]
    _write("threads", f"{MAIN}: the cores of win_hw_marginals.json from 2 to 64 with a share of 0.004 or more, as "
                      "_sampler read them", sha, _options(rows))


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
    gpu()
    screens()
    threads()
    audio()
    media_enumeration()
    browsing_history()
