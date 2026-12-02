"""The system colors of a Windows 11 CLIENT image, with and without the browser.

    python scripts/retail/syscolors/arm_run.py --image windows-11-arm --version 159.0 --work DIR --out DIR

1. Without a browser: scripts/retail/syscolors/system.ps1 (GetSysColor, Control Panel colors, DWM, Accent, aero.theme, and the
   edition fields of the registry: InstallationType, EditionID, ProductName, CurrentBuild, UBR) -> OUT/system.json, always.
2. The retail Firefox of the image's architecture (win64-aarch64) is fetched, verified and extracted by firefox_build.py; if that works,
   scripts/retail/syscolors/run.py runs the same plain launch and page as the Server captures -> OUT/browser/.
3. OUT/notes.json says plainly whether Firefox ran ("run" or "not run", and why) and keeps the sha256 of every binary used.
Exit 0 when system.json was written; Firefox not running is a recorded result, not a failure of the measurement.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import firefox_build as fb  # noqa: E402

MACHINES = {0x8664: "x64", 0xAA64: "arm64", 0x14C: "x86"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def pe_machine(path: Path) -> str:
    with open(path, "rb") as f:
        head = f.read(4096)
    offset = struct.unpack_from("<I", head, 0x3C)[0]
    code = struct.unpack_from("<H", head, offset + 4)[0]
    return MACHINES.get(code, hex(code))


def ps(args: list[str], timeout: int = 300) -> str:
    run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", *args], capture_output=True, text=True, timeout=timeout)
    return (run.stdout + run.stderr).strip()


def ci_get(mapping: dict, key: str):
    for k, v in mapping.items():
        if k.lower() == key.lower():
            return v
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    notes: dict = {"matrix_image": args.image, "firefox_version": args.version,
                   "machine": {"platform": platform.platform(), "version": platform.version(), "machine": platform.machine(),
                               "python_arch": platform.architecture()[0], "ver": ps(["-Command", "cmd /c ver"]),
                               "PROCESSOR_ARCHITECTURE": os.environ.get("PROCESSOR_ARCHITECTURE"),
                               "ImageOS": os.environ.get("ImageOS"), "ImageVersion": os.environ.get("ImageVersion")},
                   "tools": {"7z": shutil.which("7z"), "gpg": shutil.which("gpg")}}

    # 1. the machine itself, no browser involved
    text = ps(["-File", str(HERE / "system.ps1")])
    try:
        system = json.loads(text)
    except ValueError:
        (out / "system-raw.txt").write_text(text, encoding="utf-8")
        notes["system_ok"] = False
        (out / "notes.json").write_text(json.dumps(notes, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print("system.ps1 did not give JSON")
        return 1
    (out / "system.json").write_text(json.dumps(system, indent=1) + "\n", encoding="utf-8")
    notes["system_ok"] = True
    hl = system["getsyscolor"]["COLOR_HIGHLIGHT"]
    notes["getsyscolor_color_highlight"] = hl
    notes["hilight_registry"] = {"hku_default": ci_get(system["hku_default_control_panel_colors"], "Hilight"),
                                 "hkcu": ci_get(system["hkcu_control_panel_colors"], "Hilight")}
    notes["os"] = system["os"]
    print("OS:", json.dumps(system["os"]))
    print("GetSysColor(COLOR_HIGHLIGHT):", hl)
    print("Hilight registry:", notes["hilight_registry"])

    # 2. the retail Firefox of this architecture
    notes["firefox"] = "not run"
    notes["firefox_reason"] = None
    try:
        info = fb.fetch(args.version, args.work, platform="win64-aarch64")
        notes["build"] = info
        install = args.work / info["install_dir"]
        exe = args.work / info["binary"]
        notes["binaries"] = {name: {"sha256": sha256(install / name), "bytes": (install / name).stat().st_size,
                                    "pe_machine": pe_machine(install / name)} for name in ("firefox.exe", "xul.dll")}
        print("binaries:", json.dumps(notes["binaries"]))
        run = subprocess.run([sys.executable, str(HERE / "run.py"), "--install", str(install), "--build", str(args.work / "build.json"),
                              "--image", args.image, "--out", str(out / "browser")], capture_output=True, text=True, timeout=900)
        notes["run_exit_code"] = run.returncode
        notes["run_stdout_tail"] = run.stdout[-2000:]
        notes["run_stderr_tail"] = run.stderr[-2000:]
        print(run.stdout[-1500:], run.stderr[-1500:])
        result_path = out / "browser" / "result.json"
        if run.returncode == 0 and result_path.is_file():
            result = json.loads(result_path.read_text(encoding="utf-8"))
            light = result["element"]["light"]
            notes["firefox"] = "run"
            notes["page_read"] = {"userAgent": result["env"]["userAgent"], "platform": result["env"]["platform"],
                                  "Highlight_light": ci_get(light, "Highlight"), "SelectedItem_light": ci_get(light, "SelectedItem")}
            print("page read:", json.dumps(notes["page_read"]))
        else:
            notes["firefox_reason"] = f"run.py exit code {run.returncode}; see run_stdout_tail and run_stderr_tail"
    except Exception as exc:  # noqa: BLE001 (recorded, not hidden)
        notes["firefox_reason"] = f"{type(exc).__name__}: {exc}"
        notes["firefox_traceback"] = traceback.format_exc()[-2000:]
        print("Firefox not run:", notes["firefox_reason"])
    if notes["firefox"] == "not run":
        notes["capture_note"] = "GetSysColor direct, Firefox not run"
    (out / "notes.json").write_text(json.dumps(notes, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"### {args.image}\n\n```json\n{json.dumps({k: notes.get(k) for k in ('os', 'getsyscolor_color_highlight', 'hilight_registry', 'firefox', 'firefox_reason', 'page_read', 'binaries')}, indent=1)}\n```\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
