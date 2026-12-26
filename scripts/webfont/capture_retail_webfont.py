"""What a warm retail Firefox reads of a web font with metric overrides, and of the same font without them.

The page (READ), the fonts (FONTS, build_font), the sizes, the overrides and the formula are copied from the wrapper's
tests/test_web_font_vertical_metrics_are_directwrite_e2e.py. The first visit of the job is the first launch of this retail on this machine (cold);
the two that follow are warm. `line-height: normal` is compared with two forms: `size + max(a + d - size, 0) + gap` (the test's, read on 159) and
`a + d + gap` (no floor at zero, gfxFont SanitizeMetrics and nsFontMetrics of 162).

Use: python capture_retail_webfont.py <folder of firefox.exe> <out folder>
"""
from __future__ import annotations

import base64
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "pixels" / "scripts"))

import capture_retail_pixels as capture  # noqa: E402
from _synthetic_font import UPEM, build_font  # noqa: E402

FONTS = {
    "win": ((700, -100, 30), (600, -300, 90), (900, 400), False),
    "typo": ((700, -100, 30), (600, -300, 90), (900, 400), True),
    "gap": ((900, -300, 0), (800, -200, 0), (700, 200), False),
    "absorbed": ((700, -200, 500), (800, -200, 0), (900, 250), False),
    "typogap": ((950, -350, 70), (750, -250, 333), (1100, 500), True),
    "negative": ((500, -100, 200), (500, -100, 0), (450, 100), False),
    "same": ((800, -200, 0), (800, -200, 0), (800, 200), False),
}
SIZES = (10.0, 13.333, 16.0, 37.0, 72.0)
OVERRIDE_SIZES = (16.0, 20.0, 37.0, 40.0, 72.0)
OVERRIDES = {"tall": (1.5, 0.5, 0.25), "short": (0.5, 0.25, 0.125)}

READ = """async ([name, url, sizes, descriptors]) => {
  const face = new FontFace(name, "url(" + url + ")", descriptors || {});
  await face.load();
  document.fonts.add(face);
  return sizes.map(size => {
    const context = document.createElement("canvas").getContext("2d");
    context.font = size + "px " + name;
    const m = context.measureText("Xp");
    const box = document.createElement("div");
    box.style.cssText = "position:absolute;line-height:normal;font:" + size + "px " + name;
    box.innerHTML = '<span>Xp</span><img style="width:1px;height:1px">';
    document.body.appendChild(box);
    const top = box.getBoundingClientRect().top;
    const out = {ascent: m.fontBoundingBoxAscent, descent: m.fontBoundingBoxDescent, emAscent: m.emHeightAscent, emDescent: m.emHeightDescent,
                 ideographic: m.ideographicBaseline, lineBox: box.getBoundingClientRect().height, baseline: box.lastChild.getBoundingClientRect().bottom - top};
    box.remove();
    return out;
  });
}"""


def data_url(name: str, font: str) -> str:
    hhea, typo, win, use_typo = FONTS[font]
    return "data:font/ttf;base64," + base64.b64encode(build_font(name, hhea=hhea, typo=typo, win=win, use_typo=use_typo)).decode()


def cases() -> list:
    """(key, family, url, sizes, descriptors), the calls the two tests make."""
    out = [("font %s" % name, "v_" + name, data_url(name, name), SIZES, None) for name in FONTS]
    over = data_url("over", "win")
    for name, fractions in OVERRIDES.items():
        descriptors = dict(zip(("ascentOverride", "descentOverride", "lineGapOverride"), ("%g%%" % (100 * f) for f in fractions)))
        out.append(("override %s" % name, "o_" + name, over, OVERRIDE_SIZES, descriptors))
    return out


def page() -> bytes:
    calls = [[key, [family, url, list(sizes), descriptors]] for key, family, url, sizes, descriptors in cases()]
    return (
        "<!doctype html><meta charset=utf-8><body><script>\n"
        "const READ = " + READ + ";\n"
        "const CALLS = " + json.dumps(calls) + ";\n"
        "(async () => { const out = {dpr: devicePixelRatio, cases: {}}; for (const [key, args] of CALLS) out.cases[key] = await READ(args);\n"
        "await fetch('/out', {method: 'POST', body: JSON.stringify(out)}); })()\n"
        ".catch(e => fetch('/out', {method: 'POST', body: JSON.stringify({error: String(e && e.stack || e)})}));\n</script>\n"
    ).encode("utf-8")


def _round(value: float) -> int:
    return math.floor(value + 0.5)


def wanted(size: float, got: dict, font: str, fractions, floor: bool) -> dict:
    """The test's formulas; `floor` is the zero floor of the internal leading."""
    hhea, typo, win, use_typo = FONTS[font]
    if fractions:
        ascent, descent, gap = (f * size for f in fractions)
        own_ascent, own_descent = _round(win[0] * size / UPEM), _round(win[1] * size / UPEM)
        em_ascent = size * own_ascent / (own_ascent + own_descent)
        internal = ascent + descent - size
        line = size + (max(internal, 0) if floor else internal) + gap
        baseline = _round(ascent) + (line - _round(ascent) - _round(descent)) / 2
        em = size
    else:
        em = got["emAscent"] + got["emDescent"]
        units = (typo[0], -typo[1], typo[2]) if use_typo else (win[0], win[1], max(0, hhea[2] - (win[0] + win[1] - (hhea[0] - hhea[1]))))
        ascent, descent, gap = _round(units[0] * size / UPEM), _round(units[1] * size / UPEM), math.ceil(units[2] * size / UPEM)
        em_ascent = em * ascent / (ascent + descent)
        internal = ascent + descent - size
        if floor:
            internal = max(internal, 0)
        line = size * 1.2 if not internal and not gap else size + internal + gap
        baseline = ascent + (line - ascent - descent) / 2
    return {"ascent": ascent, "descent": descent, "emAscent": em_ascent, "emDescent": em - em_ascent, "ideographic": -descent, "lineBox": line, "baseline": baseline}


def report(read_one: dict) -> None:
    for floor in (True, False):
        off = {}
        for key, family, url, sizes, descriptors in cases():
            kind, name = key.split(" ", 1)
            for size, got in zip(sizes, read_one["cases"][key]):
                want = wanted(size, got, "win" if kind == "override" else name, OVERRIDES[name] if kind == "override" else None, floor)
                wrong = {k: (got[k], round(want[k], 4)) for k in want if abs(got[k] - want[k]) > (1 / 60 if k in ("lineBox", "baseline") else 1e-4)}
                if wrong:
                    off["%s %g" % (key, size)] = wrong
        print("  formula %s: %d cases differ (got, wanted): %s" % ("with the floor" if floor else "without the floor", len(off), json.dumps(off)[:3000]))


def main() -> int:
    folder, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    header = {**capture.build_header(folder), "page_sha256": capture.hashlib.sha256(page()).hexdigest()}
    for turn in ("first", "second", "third"):
        for scale in capture.SCALES:
            prefs = {**capture.PREFS, "layout.css.devPixelsPerPx": scale}
            read_one = json.loads(capture.visit(folder / "firefox.exe", {"/": ("text/html; charset=utf-8", page())}, prefs, {}))
            if "error" in read_one:
                raise SystemExit("%s at %s: %s" % (turn, scale, read_one["error"]))
            capture.write(out / ("%s-%s.json" % (turn, scale)), {"header": header, "read": read_one})
            print("%s launch of the job, scale %s, dpr %s" % (turn, scale, read_one["dpr"]))
            report(read_one)
    return 0


if __name__ == "__main__":
    sys.exit(main())
