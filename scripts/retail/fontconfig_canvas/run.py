"""One capture of the retail Firefox canvas text, opaque against default, with the machinery of retail-capture.

    python scripts/retail/fontconfig_canvas/run.py --install DIR --build build.json --out DIR

The launch is the plain one of scripts/retail/run_retail_capture.py (no profile file, no policy, no
Marionette, no MOZ_* variable); only the page differs: scripts/retail/fontconfig_canvas/page.html.
Writes OUT/result.json (the page's rows and probes, without the images), OUT/png/<id>.png, OUT/run-info.json
(the machine, the two binaries' sha256, the fonts on disk) and OUT/dpr1.json (the raw post).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run_retail_capture as rrc  # noqa: E402

WANT_FONTS = ("arial.ttf", "segoeui.ttf", "msgothic.ttc", "simsun.ttc", "simsunb.ttf", "simsun-extb.ttf")
CAPABILITIES = ("Language.Fonts.Jpan~~~und-JPAN~0.0.1.0", "Language.Fonts.Hans~~~und-HANS~0.0.1.0")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def ps(script: str, timeout: int = 120) -> str:
    run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, text=True, timeout=timeout)
    return (run.stdout + run.stderr).strip()


def fonts_on_disk() -> dict:
    root = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    found = {}
    for name in WANT_FONTS:
        p = root / name
        found[name] = {"present": p.is_file()}
        if p.is_file():
            found[name].update(bytes=p.stat().st_size, sha256=sha256(p))
    return found


def registry_names() -> list:
    out = ps(r"(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts').PSObject.Properties"
             r" | Where-Object { $_.Name -match 'Gothic|SimSun|Arial|Segoe UI' } | ForEach-Object { $_.Name + ' = ' + $_.Value }")
    return [line for line in out.splitlines() if line.strip()]


def registry_smoothing() -> dict:
    keys = {}
    for label, path, names in (("desktop", r"HKCU:\Control Panel\Desktop", ("FontSmoothing", "FontSmoothingType", "FontSmoothingGamma")),
                               ("avalon", r"HKCU:\Software\Microsoft\Avalon.Graphics", ("PixelStructure", "TextContrastLevel"))):
        script = f"$k = Get-ItemProperty '{path}' -ErrorAction SilentlyContinue; " + "; ".join(
            f"'{n}=' + $k.{n}" for n in names)
        keys[label] = ps(script)
    return keys


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--timeout", type=float, default=600.0)
    args = ap.parse_args()
    install = args.install.resolve()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    info = {"fonts_before": fonts_on_disk(), "registry_font_names_before": registry_names(), "capability_install": []}
    if not all(info["fonts_before"][n]["present"] for n in ("msgothic.ttc", "simsun.ttc")):
        # The Windows optional font packs that carry MS Gothic and SimSun; recorded either way.
        for cap in CAPABILITIES:
            try:
                info["capability_install"].append({"capability": cap, "output": ps(
                    f"Add-WindowsCapability -Online -Name '{cap}' | Out-String", timeout=900)[-600:]})
            except subprocess.SubprocessError as exc:
                info["capability_install"].append({"capability": cap, "error": str(exc)})
    info["fonts"] = fonts_on_disk()
    info["registry_font_names"] = registry_names()
    info["smoothing_registry"] = registry_smoothing()
    info["machine"] = {"platform": platform.platform(), "version": platform.version(),
                       "ver": ps("cmd /c ver"), "ImageOS": os.environ.get("ImageOS"),
                       "ImageVersion": os.environ.get("ImageVersion"),
                       "ubr": ps(r"(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').UBR")}
    info["binaries"] = {name: {"sha256": sha256(install / name), "bytes": (install / name).stat().st_size}
                        for name in ("firefox.exe", "xul.dll")}
    info["distribution_policies_present"] = (install / "distribution" / "policies.json").exists()
    info["build"] = json.loads(args.build.read_text(encoding="utf-8"))

    summary = rrc.run(install, out / "raw", ["1"], args.timeout, page=HERE / "page.html")
    info["run"] = summary
    raw = out / "raw" / "dpr1.json"
    ok = rrc.succeeded(summary) and raw.is_file()
    if ok:
        result = json.loads(raw.read_text(encoding="utf-8"))
        pngs = result.pop("pngs", {})
        (out / "png").mkdir(exist_ok=True)
        for key, url in pngs.items():
            (out / "png" / f"{key}.png").write_bytes(base64.b64decode(url.split(",", 1)[1]))
        (out / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        ok = "error" not in result
    (out / "run-info.json").write_text(json.dumps(info, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "run": summary, "binaries": info["binaries"]}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
