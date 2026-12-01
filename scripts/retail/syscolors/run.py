"""One capture of the retail Firefox CSS system colors, with the machinery of retail-capture, plus what the runner says.

    python scripts/retail/syscolors/run.py --install DIR --build build.json --image windows-2022 --out DIR

The launch is the plain one of scripts/retail/run_retail_capture.py (no profile file, no policy, no
Marionette, no MOZ_* variable); only the page differs: scripts/retail/syscolors/page.html (every CSS system
color keyword, in light and in dark, read with getComputedStyle). Without a browser, scripts/retail/syscolors/system.ps1
reads GetSysColor, the Control Panel colors, DWM and Accent registry values and aero.theme.
Writes OUT/result.json (the page's readings), OUT/system.json (the runner), OUT/run-info.json (the machine, the
binaries' sha256, the Authenticode signature and file version of firefox.exe, the build) and OUT/raw/dpr1.json (the raw post).
"""
from __future__ import annotations

import argparse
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


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def ps(script: str, env: dict | None = None, timeout: int = 180) -> str:
    run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         env=env, capture_output=True, text=True, timeout=timeout)
    return (run.stdout + run.stderr).strip()


def authenticode(exe: Path) -> dict:
    script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:FF_EXE; "
              "$v = (Get-Item -LiteralPath $env:FF_EXE).VersionInfo; "
              "[ordered]@{ status = [string]$s.Status; status_message = $s.StatusMessage; "
              "signer_subject = $s.SignerCertificate.Subject; signer_thumbprint = $s.SignerCertificate.Thumbprint; "
              "signer_not_after = $s.SignerCertificate.NotAfter.ToString('o'); "
              "timestamper_subject = $s.TimeStamperCertificate.Subject; "
              "file_version = $v.FileVersion; product_version = $v.ProductVersion; product_name = $v.ProductName; "
              "company_name = $v.CompanyName } | ConvertTo-Json")
    text = ps(script, env=dict(os.environ, FF_EXE=str(exe)))
    try:
        return json.loads(text)
    except ValueError:
        return {"error": text}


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

    info = {"matrix_image": args.image,
            "machine": {"platform": platform.platform(), "version": platform.version(), "ver": ps("cmd /c ver"),
                        "ImageOS": os.environ.get("ImageOS"), "ImageVersion": os.environ.get("ImageVersion")},
            "binaries": {name: {"sha256": sha256(install / name), "bytes": (install / name).stat().st_size}
                         for name in ("firefox.exe", "xul.dll")},
            "firefox_exe_authenticode": authenticode(install / "firefox.exe"),
            "distribution_policies_present": (install / "distribution" / "policies.json").exists(),
            "build": json.loads(args.build.read_text(encoding="utf-8"))}

    # The runner itself, before the browser starts, no browser involved.
    system_text = ps(f"& '{HERE / 'system.ps1'}'")
    try:
        system = json.loads(system_text)
        (out / "system.json").write_text(json.dumps(system, indent=1) + "\n", encoding="utf-8")
        info["system_ok"] = True
    except ValueError:
        (out / "system-raw.txt").write_text(system_text, encoding="utf-8")
        info["system_ok"] = False

    summary = rrc.run(install, out / "raw", ["1"], args.timeout, page=HERE / "page.html")
    info["run"] = summary
    raw = out / "raw" / "dpr1.json"
    ok = rrc.succeeded(summary) and raw.is_file() and info["system_ok"]
    if raw.is_file():
        result = json.loads(raw.read_text(encoding="utf-8"))
        (out / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        ok = ok and "error" not in result
    (out / "run-info.json").write_text(json.dumps(info, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "run": summary, "binaries": info["binaries"],
                      "authenticode": info["firefox_exe_authenticode"]}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
