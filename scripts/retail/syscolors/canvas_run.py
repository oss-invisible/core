"""One capture of a 2D canvas drawing by the retail Firefox, with the machinery of retail-capture, plus the runner's fonts.

    python scripts/retail/syscolors/canvas_run.py --install DIR --build build.json --image windows-2022 --out DIR

The launch is the plain one of scripts/retail/run_retail_capture.py (no profile file, no policy, no Marionette, no MOZ_*
variable), display scale 1 only: that launcher sets no scale and refuses a user.js. The page is scripts/retail/syscolors/canvas.html.
Writes OUT/result.json (the page's hashes and the data URLs), OUT/fonts.json (the file version and sha256 of DWrite.dll, arial.ttf,
segoeui.ttf and seguiemj.ttf, and the Windows build) and OUT/run-info.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run_retail_capture as rrc  # noqa: E402
from run import authenticode, ps, sha256  # noqa: E402

WINDIR = Path(os.environ.get("WINDIR", r"C:\Windows"))
FILES = {"DWrite.dll": WINDIR / "System32" / "DWrite.dll", "arial.ttf": WINDIR / "Fonts" / "arial.ttf",
         "segoeui.ttf": WINDIR / "Fonts" / "segoeui.ttf", "seguiemj.ttf": WINDIR / "Fonts" / "seguiemj.ttf"}


def sfnt_names(path: Path) -> dict:
    """The version string (name id 5), the full name (id 4) and the head table's fontRevision of a TrueType file."""
    data = path.read_bytes()
    tables = {}
    num = struct.unpack(">H", data[4:6])[0]
    for i in range(num):
        tag, _chk, off, length = struct.unpack(">4sIII", data[12 + 16 * i:28 + 16 * i])
        tables[tag.decode("latin-1")] = (off, length)
    out = {}
    if "head" in tables:
        rev = struct.unpack(">I", data[tables["head"][0] + 4:tables["head"][0] + 8])[0]
        out["font_revision"] = round(rev / 65536, 5)
    if "name" in tables:
        off, _ = tables["name"]
        count, string_off = struct.unpack(">HH", data[off + 2:off + 6])
        for i in range(count):
            pid, eid, lang, nid, length, soff = struct.unpack(">HHHHHH", data[off + 6 + 12 * i:off + 18 + 12 * i])
            if nid in (4, 5) and (pid, lang) in ((3, 0x409), (1, 0)):
                raw = data[off + string_off + soff:off + string_off + soff + length]
                out["version_string" if nid == 5 else "full_name"] = raw.decode("utf-16-be" if pid == 3 else "mac_roman")
    return out


def file_facts(name: str, path: Path) -> dict:
    if not path.is_file():
        return {"present": False}
    facts = {"present": True, "bytes": path.stat().st_size, "sha256": sha256(path)}
    script = ("$v = (Get-Item -LiteralPath $env:PROBE_FILE).VersionInfo; "
              "[ordered]@{ file_version = $v.FileVersion; product_version = $v.ProductVersion; "
              "file_version_raw = ('{0}.{1}.{2}.{3}' -f $v.FileMajorPart, $v.FileMinorPart, $v.FileBuildPart, $v.FilePrivatePart) } | ConvertTo-Json")
    text = ps(script, env=dict(os.environ, PROBE_FILE=str(path)))
    try:
        facts["version_info"] = json.loads(text)
    except ValueError:
        facts["version_info"] = {"error": text}
    if name.endswith(".ttf"):
        try:
            facts["sfnt"] = sfnt_names(path)
        except (OSError, struct.error, ValueError) as exc:
            facts["sfnt"] = {"error": str(exc)}
    return facts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--timeout", type=float, default=600.0)
    args = ap.parse_args()
    install = args.install.resolve()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    fonts = {"windows": {"platform": platform.platform(), "version": platform.version(), "ver": ps("cmd /c ver"),
                         "ImageOS": os.environ.get("ImageOS"), "ImageVersion": os.environ.get("ImageVersion"),
                         "ubr": ps(r"(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').UBR")},
             "files": {name: file_facts(name, path) for name, path in FILES.items()}}
    (out / "fonts.json").write_text(json.dumps(fonts, indent=1, sort_keys=True) + "\n", encoding="utf-8")

    info = {"matrix_image": args.image, "scales": ["1"],
            "scale_note": "display scale 1 only: run_retail_capture sets no scale (no user.js, no preference)",
            "binaries": {name: {"sha256": sha256(install / name), "bytes": (install / name).stat().st_size}
                         for name in ("firefox.exe", "xul.dll")},
            "firefox_exe_authenticode": authenticode(install / "firefox.exe"),
            "distribution_policies_present": (install / "distribution" / "policies.json").exists(),
            "build": json.loads(args.build.read_text(encoding="utf-8"))}
    summary = rrc.run(install, out / "raw", ["1"], args.timeout, page=HERE / "canvas.html")
    info["run"] = summary
    raw = out / "raw" / "dpr1.json"
    ok = rrc.succeeded(summary) and raw.is_file()
    if raw.is_file():
        result = json.loads(raw.read_text(encoding="utf-8"))
        (out / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        ok = ok and "error" not in result
    (out / "run-info.json").write_text(json.dumps(info, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "run": summary, "files": {k: v.get("sha256") for k, v in fonts["files"].items()}}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
