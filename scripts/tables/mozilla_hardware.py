"""The GPU and screen tables of the generator from Firefox's public hardware report (#419).

    python scripts/tables/mozilla_hardware.py fetch <week> [--from <file>] [--update]   check the figures kept
    python scripts/tables/mozilla_hardware.py                                           write the tables from them
    python scripts/tables/mozilla_hardware.py screens-report                            print the controls of the screens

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

screens.json: one row, no parent (nothing public crosses the screen with the GPU), an option for each pair (resolution,
scale) that Windows offers, weighing P(R) * P(s | R).

  * P(R) is the report's share of the monitor resolution `resolution_<w>x<h>` (`environment.system.gfx.monitors[0]`
    screenWidth/screenHeight, the `rcMonitor` of ScreenHelperWin.cpp: device pixels), renormalised over the 13
    resolutions it names. `resolution_Other` is not a resolution and is left out. Its limits: the marginal is of every
    system (Windows is about 84.6% of it, Mac and Linux are in it), the report groups the resolutions under 1% of the
    clients in `Other`, and it counts the first monitor only.
  * P(s | R) is fitted to StatCounter's desktop screen resolutions, which are CSS pixels (sources/statcounter-desktop-
    worldwide-2026-11-resolutions.csv, worldwide, November 2026, with its sha256 below; CC BY-SA 3.0): the share of a CSS
    size c is the sum over R of P(R) * P(s = R / c | R), on the scales Windows offers for R (window_frame.offered_scales)
    and with the CSS size rounded as Gecko rounds it (a device size over the scale, half up). EM, from a uniform P(s | R)
    on the offered scales, until no probability moves by more than 1e-12. A CSS size that two resolutions produce
    (1280x720: 1080p at 150%, 1440p at 200%) is shared between them by the model; the sizes StatCounter names that no
    resolution gives (1280x1200, 800x600, ...) are left out, and the report prints their share; `Other` of StatCounter
    is not used. A resolution none of whose CSS sizes at a scale above 100% StatCounter names has no data for a scale
    other than 100%, and is at 100% (P(100% | R) = 1): Windows' automatic configuration gives 100% to a monitor under
    116 DPI ("Windows Automatic DPI Configuration", https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/
    windows-8.1-and-8/ff716252(v=win.10), where a 23-inch 1920x1080 at 96 DPI and a 27-inch 2560x1440 at 109 DPI are at
    100%), and the desktop monitors of 1024x768, 1280x1024 and 3440x1440 are of that density; the rule is the
    assumption that those resolutions are. Its limits: a scale whose CSS size StatCounter does not name gets no weight
    (a size it groups in `Other`), so 2560x1600, whose 200% gives the named 1280x800, comes out wholly at 100% (a
    laptop panel of that resolution is at 150% or 200% in practice, and the fit cannot tell it from the 2560x1600 CSS
    of the other systems of StatCounter), and a pair under SCREEN_FLOOR of the screens is not kept (the fit sends the
    others to 0).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import sys
import importlib.util
import urllib.request
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "_fpforge" / "data"
EXTRACT = Path(__file__).resolve().parent / "sources" / "mozilla-hardware-report.json"
REPORT = "https://analysis-output.telemetry.mozilla.org/public-data-report/hardware/hwsurvey-weekly.json"
SCRIPT = "scripts/tables/mozilla_hardware.py"
STATCOUNTER = Path(__file__).resolve().parent / "sources" / "statcounter-desktop-worldwide-2026-11-resolutions.csv"
STATCOUNTER_URL = ("https://gs.statcounter.com/chart.php?device=Desktop&device_hidden=desktop&multi-device=true"
                   "&statType_hidden=resolution&region_hidden=ww&granularity=monthly&statType=Screen%20Resolution"
                   "&region=Worldwide&fromInt=202611&toInt=202611&fromMonthYear=2026-11&toMonthYear=2026-11&csv=1")
#: The share of the screens under which a pair (resolution, scale) is not an option: the fit sends the pairs it does
#: not need to 0 (to 1e-100 and below), and a share of one in a million is none a fleet reaches.
SCREEN_FLOOR = 1e-6
#: EM stops when no P(s | R) moves by more than this.
EM_TOLERANCE = 1e-12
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


def _total(values):
    """The sum from left to right, whatever the Python (3.12 compensates the builtin sum, 3.11 does not)."""
    total = 0.0
    for value in values:
        total = total + value
    return total


def _window_frame():
    """window_frame.py, which imports the standard library only, loaded from this checkout."""
    path = ROOT / "src" / "invisible_core" / "window_frame.py"
    spec = importlib.util.spec_from_file_location("_tables_window_frame", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def css_size(width: int, height: int, percent: int):
    """The CSS size of a screen of this size in device pixels at this scale, rounded as `Panel` rounds it
    (int(device / dpr + 0.5), as Gecko does)."""
    dpr = percent / 100
    return int(width / dpr + 0.5), int(height / dpr + 0.5)


def statcounter():
    """(sha256 of the file, month, {"WxH": percent}) of StatCounter's desktop resolutions, `Other` left out."""
    raw = STATCOUNTER.read_bytes()
    lines = raw.decode("utf-8").splitlines()
    month = lines[0].split("(")[1].split(")")[0]
    shares = {}
    for line in lines[1:]:
        name, percent = line.replace('"', "").split(",")
        if name != "Other":
            shares[name] = Fraction(percent)
    return hashlib.sha256(raw).hexdigest(), month, shares


def screen_model():
    """The screens: P(R) of the report, the scales Windows offers for each R and P(s | R) fitted to StatCounter.

    Returns a dict: `resolutions` ([(width, height, Fraction P(R))], in the order of the report), `scales` ({(width,
    height): [(percent, P(s | R))]}), `fitted` ({"WxH": the model's share of that CSS size, over the sizes it shares
    with StatCounter}), `observed` ({"WxH": the share of StatCounter, over the sizes a resolution produces}),
    `discarded` ({"WxH": StatCounter's percent}, the sizes no resolution produces), `at_100` (the resolutions with no
    data above 100%, put at 100%), `iterations`.
    """
    figures = json.loads(EXTRACT.read_text(encoding="utf-8"))["figures"]
    named = {k[len("resolution_"):]: Fraction(repr(v)) for k, v in figures.items()
             if k.startswith("resolution_") and k != "resolution_Other"}
    total = sum(named.values())
    resolutions = [(*map(int, name.split("x")), share / total) for name, share in named.items()]
    frame = _window_frame()
    offered = {(w, h): frame.offered_scales(w, h) for w, h, _ in resolutions}
    pairs = [(r, p) for r, scales in offered.items() for p in scales]
    weight = {(w, h): float(share) for w, h, share in resolutions}
    producers = {}
    for (w, h), p in pairs:
        producers.setdefault("%dx%d" % css_size(w, h, p), []).append(((w, h), p))
    _, _, counted = statcounter()
    discarded = {c: float(v) for c, v in counted.items() if c not in producers}
    kept = {c: v for c, v in counted.items() if c in producers}
    kept_total = sum(kept.values())
    observed = {c: float(v / kept_total) for c, v in kept.items()}
    prob = {(r, p): 1 / len(scales) for r, scales in offered.items() for p in scales}
    #: The resolutions with no CSS size above 100% in StatCounter: at 100%, as the rule of the docstring says.
    at_100 = [r for r, scales in offered.items()
              if not any("%dx%d" % css_size(*r, p) in observed for p in scales if p > 100)]
    for r in at_100:
        prob.update({(r, p): float(p == 100) for p in offered[r]})
    iterations = 0
    while True:
        iterations += 1
        model = {c: _total(weight[r] * prob[(r, p)] for r, p in pairs_of) for c, pairs_of in producers.items()}
        count = {pair: 0.0 for pair in pairs}
        for c, share in observed.items():
            for r, p in producers[c]:
                count[(r, p)] += share * weight[r] * prob[(r, p)] / model[c]
        moved = 0.0
        fresh = {}
        for r, scales in offered.items():
            if r in at_100:
                fresh.update({(r, p): prob[(r, p)] for p in scales})
                continue
            mine = [(r, p) for p in scales]
            seen = _total(count[pair] for pair in mine)
            for pair in mine:
                fresh[pair] = count[pair] / seen if seen else prob[pair]
                moved = max(moved, abs(fresh[pair] - prob[pair]))
        prob = fresh
        if moved < EM_TOLERANCE:
            break
    model = {c: _total(weight[r] * prob[(r, p)] for r, p in pairs_of) for c, pairs_of in producers.items()}
    fitted_total = _total(model[c] for c in observed)
    return {"resolutions": resolutions,
            "scales": {r: [(p, prob[(r, p)]) for p in scales] for r, scales in offered.items()},
            "fitted": {c: model[c] / fitted_total for c in observed}, "observed": observed, "discarded": discarded,
            "at_100": at_100, "iterations": iterations}


def screen_options(model=None):
    """The options of screens.json, in the order of the report and of the scales: a pair weighs P(R) * P(s | R), the
    pairs under SCREEN_FLOOR left out, the rest to a sum of 1."""
    model = model or screen_model()
    pairs = [({"width": w, "height": h, "dpr": p / 100}, float(share) * q)
             for w, h, share in model["resolutions"] for p, q in model["scales"][(w, h)]]
    kept = [(value, weight) for value, weight in pairs if weight >= SCREEN_FLOOR]
    total = _total(weight for _, weight in kept)
    return [{"value": value, "weight": weight / total} for value, weight in kept]


def screens_report(model=None) -> None:
    """Print the controls of the screens: the fit against StatCounter, the scales of the main resolutions and the
    marginal scale against the figures Mozilla gave for Windows (bug 1974034, which are internal and cannot be
    checked here: a control printed, not an expectation)."""
    model = model or screen_model()
    sha, month, counted = statcounter()
    print(f"StatCounter desktop worldwide {month}, sha256 {sha}")
    print(f"EM: {model['iterations']} iterations, tolerance {EM_TOLERANCE}")
    print("CSS sizes StatCounter names that no resolution gives (left out): "
          + ", ".join(f"{c} {v:.2f}%" for c, v in model["discarded"].items())
          + f" = {_total(model['discarded'].values()):.2f}% of the file's {float(sum(counted.values())):.2f}% named")
    print("share of each CSS size, StatCounter over the named sizes a resolution gives / the model:")
    for c, share in model["observed"].items():
        print(f"  {c:>10}  {share:7.4f}  {model['fitted'][c]:7.4f}")
    marginal = {}
    for w, h, share in model["resolutions"]:
        print(f"P(s | {w}x{h}), P(R) {float(share):.4f}: "
              + ", ".join(f"{p}%: {q:.3f}" for p, q in model["scales"][(w, h)] if q >= SCREEN_FLOOR))
        for p, q in model["scales"][(w, h)]:
            marginal[p] = marginal.get(p, 0.0) + float(share) * q
    print("resolutions with no CSS size above 100% in StatCounter, put at 100%: "
          + ", ".join("%dx%d" % r for r in model["at_100"]))
    print("marginal scale over every resolution: " + ", ".join(f"{p}%: {q * 100:.1f}" for p, q in marginal.items()
                                                               if q * 100 >= 0.05))
    print("Mozilla for Windows, bug 1974034 (control only): 100%: 52.5, 125%: 16.8, 150%: 8.94, 200%: 1.32")
    options = screen_options(model)
    print(f"{len(options)} options in screens.json, the pairs under {SCREEN_FLOOR} of the screens left out")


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
    statcounter_sha, month, _ = statcounter()
    _write(out, "screens", f"{report}: the share of each of the 13 monitor resolutions it names (device pixels, first "
                           "monitor, every system, `Other` left out, renormalised), times the scale of each, fitted by "
                           f"EM to the desktop screen resolutions of StatCounter, worldwide, {month} ({STATCOUNTER_URL}, "
                           f"sha256 {statcounter_sha}, CC BY-SA 3.0) on the scales Windows offers for the resolution "
                           f"(window_frame.offered_scales); a pair under {SCREEN_FLOOR} of the screens is left out",
           sha256, screen_options())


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
    elif sys.argv[1:2] == ["screens-report"] and len(sys.argv) == 2:
        screens_report()
    elif len(sys.argv) == 1:
        write()
    else:
        raise SystemExit(__doc__)
