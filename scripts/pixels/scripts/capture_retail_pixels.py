"""Writes tests/data/text_leaves_retail_<name>.json and blend_retail_<name>.json: what retail Firefox reads of the TEXT and BLEND sections of the host gate's page.

    python scripts/capture_retail_pixels.py read <folder of firefox.exe> <out-dir>
    python scripts/capture_retail_pixels.py compare <read-dir> [--server]
    python scripts/capture_retail_pixels.py records <windows-11 read-dir> <windows-server-2025 read-dir> --name 162

``read`` runs the retail Firefox of the folder, once for each section at each scale (layout.css.devPixelsPerPx 1.0 and 1.5) on a new profile, on a page of this script on
127.0.0.1, and keeps what the page posted, with the version, the build id and the sha256 of firefox.exe and xul.dll, the Windows build, and the sha256 on this Windows of
each font file that the text record names.

``compare`` lists the leaves of a reading that are not those of the records of tests/data (with --server, the Server 2025 values of the text record laid over): the
control that says whether a runner reads what the machine of the records read.

``records`` writes the two files of tests/data from a reading on Windows 11 and one on Windows Server 2025. The fonts of Windows 11 must be those of the record, byte for byte.
The files are never edited by hand.
"""
from __future__ import annotations

import argparse
import configparser
import datetime
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data"
PAGE_FILE = ROOT / "scripts" / "host_gate" / "host_gate_page.html"
_BANNER = "// ================================================================= "
#: The sections of the page, and the one that follows each (as tests/test_the_text_leaves_are_those_of_retail_e2e.py cuts them).
SECTIONS = {"TEXT": "CONTROL", "BLEND": "SURFACE"}
SCALES = ("1.0", "1.5")
PREFS = {
    "browser.shell.checkDefaultBrowser": False,
    "browser.aboutwelcome.enabled": False,
    "browser.startup.homepage_override.mstone": "ignore",
    "datareporting.policy.dataSubmissionPolicyBypassNotification": True,
    "app.update.disabledForTesting": True,
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha_of(value) -> str:
    """A leaf as the test hashes it."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def page(section: str) -> bytes:
    source = PAGE_FILE.read_text(encoding="utf-8")
    head = source[: source.index(_BANNER + "TEXT")]
    body = source[source.index(_BANNER + section) : source.index(_BANNER + SECTIONS[section])]
    tail = (
        "await fetch('/out', {method: 'POST', body: JSON.stringify(G)});\n"
        "} )().catch(e => fetch('/out', {method: 'POST', body: JSON.stringify({error: String(e && e.stack || e)})}));\n</script>\n"
    )
    return (head + body + tail).encode("utf-8")


def windows() -> str:
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
        product, build, revision = (winreg.QueryValueEx(key, name)[0] for name in ("ProductName", "CurrentBuild", "UBR"))
    return "%s; edition %s; build %s.%s; machine %s" % (product, platform.win32_edition(), build, revision, platform.machine())


def read_one(firefox: Path, section: str, scale: str) -> bytes:
    html, posted, done = page(section), [], threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            posted.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(204)
            self.end_headers()
            done.set()

    profile = tempfile.mkdtemp(prefix="retail-pixels-")
    prefs = {**PREFS, "layout.css.devPixelsPerPx": scale}
    Path(profile, "user.js").write_text("".join("user_pref(%s, %s);\n" % (json.dumps(k), json.dumps(v)) for k, v in prefs.items()), encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/" % server.server_address[1]
    browser = subprocess.Popen([str(firefox), "-no-remote", "-wait-for-browser", "-profile", profile, url])
    try:
        arrived = done.wait(900)
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(browser.pid)], capture_output=True)
        browser.wait(30)
        server.shutdown()
        server.server_close()
        shutil.rmtree(profile, ignore_errors=True)
    if not arrived:
        raise SystemExit("the page posted nothing in 900 s (%s at %s)" % (section, scale))
    return posted[0]


def read(folder: Path, out: Path) -> None:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(folder / "application.ini", encoding="utf-8")
    fonts_dir = Path(os.environ["WINDIR"]) / "Fonts"
    names = json.loads((DATA / "text_leaves_retail_159.json").read_text(encoding="utf-8"))["fonts"]
    header = {
        "Version": ini["App"]["Version"],
        "BuildID": ini["App"]["BuildID"],
        "firefox_exe_sha256": sha256(folder / "firefox.exe"),
        "xul_dll_sha256": sha256(folder / "xul.dll"),
        "windows": windows(),
        "date": datetime.date.today().isoformat(),
        "page_sha256": sha256(PAGE_FILE),
        "fonts_of_this_windows": {name: (sha256(fonts_dir / name) if (fonts_dir / name).is_file() else None) for name in sorted(names)},
    }
    out.mkdir(parents=True, exist_ok=True)
    for scale in SCALES:
        reading = {"header": header}
        for section in SECTIONS:
            posted = read_one(folder / "firefox.exe", section, scale)
            data = json.loads(posted)
            if "error" in data:
                raise SystemExit("the page failed (%s at %s): %s" % (section, scale, data["error"]))
            if data["meta"]["devicePixelRatio"] != float(scale):
                raise SystemExit("asked scale %s, the page read %s" % (scale, data["meta"]["devicePixelRatio"]))
            reading[section] = {"sha256_of_the_posted_bytes": hashlib.sha256(posted).hexdigest(), "meta": data["meta"], "items": data["items"]}
            print("%s at %s: %d leaves" % (section, scale, len(data["items"])), flush=True)
        (out / (scale + ".json")).write_text(json.dumps(reading, ensure_ascii=False), encoding="utf-8")


def load(folder: Path) -> dict:
    return {scale: json.loads((folder / (scale + ".json")).read_text(encoding="utf-8")) for scale in SCALES}


def hashed(reading: dict, scale: str, section: str) -> dict:
    return {name: sha_of(value) for name, value in reading[scale][section]["items"].items()}


def compare(folder: Path, server: bool) -> None:
    reading = load(folder)
    text = json.loads((DATA / "text_leaves_retail_159.json").read_text(encoding="utf-8"))
    blend = json.loads((DATA / "blend_retail_159.json").read_text(encoding="utf-8"))
    header = reading["1.0"]["header"]
    print("read: Firefox %s build %s on %s; records: build %s" % (header["Version"], header["BuildID"], header["windows"], text["retail"]["BuildID"]))
    other = sorted(name for name, sha in text["fonts"].items() if header["fonts_of_this_windows"].get(name) != sha)
    print("fonts of the record that are not on this Windows byte for byte: %d of %d %s" % (len(other), len(text["fonts"]), other[:12]))
    for scale in SCALES:
        for section, record in (("TEXT", text), ("BLEND", blend)):
            expected = dict(record["reading"][scale])
            if server and section == "TEXT":
                expected.update(record["reading_server_2025"][scale])
            live = hashed(reading, scale, section)
            differing = sorted(name for name in set(expected) | set(live) if expected.get(name) != live.get(name))
            print("%s at %s: %d leaves, %d differ from the record" % (section, scale, len(live), len(differing)))
            for name in differing[:60]:
                print("    " + name)


def records(windows_11: Path, server_2025: Path, name: str, out: Path) -> None:
    w11, server = load(windows_11), load(server_2025)
    header, other_header = w11["1.0"]["header"], server["1.0"]["header"]
    if (header["BuildID"], header["page_sha256"]) != (other_header["BuildID"], other_header["page_sha256"]):
        raise SystemExit("the two readings are of another build or of another page")
    fonts = json.loads((DATA / "text_leaves_retail_159.json").read_text(encoding="utf-8"))["fonts"]
    other = sorted(font for font, sha in fonts.items() if header["fonts_of_this_windows"].get(font) != sha)
    if other:
        raise SystemExit("%d fonts of the record are not on the Windows 11 of the reading byte for byte: %s" % (len(other), other[:12]))
    text, over, blended, shas = {}, {}, {}, {}
    for scale in SCALES:
        text[scale] = hashed(w11, scale, "TEXT")
        on_server = hashed(server, scale, "TEXT")
        if set(on_server) != set(text[scale]):
            raise SystemExit("the two readings hold other leaves at %s" % scale)
        over[scale] = {leaf: value for leaf, value in on_server.items() if value != text[scale][leaf]}
        blended[scale] = hashed(w11, scale, "BLEND")
        if hashed(server, scale, "BLEND") != blended[scale]:
            raise SystemExit("the blended canvases are not the same on the two Windows at %s: the blend test has one expectation, decide before writing" % scale)
        shas[scale] = {
            "windows-11": {section: w11[scale][section]["sha256_of_the_posted_bytes"] for section in SECTIONS},
            "windows-server-2025": {section: server[scale][section]["sha256_of_the_posted_bytes"] for section in SECTIONS},
        }
    about = "Written by scripts/capture_retail_pixels.py. Never edited by hand."
    retail = {key: header[key] for key in ("Version", "BuildID", "firefox_exe_sha256", "xul_dll_sha256", "date", "windows", "page_sha256")}
    retail["windows_server"] = other_header["windows"]
    retail["sha256_of_the_readings"] = shas
    write(out / ("text_leaves_retail_%s.json" % name), {"about": about, "retail": retail, "fonts": fonts, "reading": text, "reading_server_2025": over})
    write(out / ("blend_retail_%s.json" % name), {"about": about, "retail": retail, "BuildID": header["BuildID"], "reading": blended})
    print("differences Windows Server 2025 against Windows 11: %s" % {scale: sorted(over[scale]) for scale in SCALES})


def write(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print("%s: %d bytes" % (path, path.stat().st_size))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("read")
    one.add_argument("folder", type=Path)
    one.add_argument("out", type=Path)
    two = commands.add_parser("compare")
    two.add_argument("read_dir", type=Path)
    two.add_argument("--server", action="store_true")
    three = commands.add_parser("records")
    three.add_argument("windows_11", type=Path)
    three.add_argument("server_2025", type=Path)
    three.add_argument("--name", required=True)
    three.add_argument("--out", type=Path, default=DATA)
    args = parser.parse_args()
    if args.command == "read":
        read(args.folder.resolve(), args.out.resolve())
    elif args.command == "compare":
        compare(args.read_dir.resolve(), args.server)
    else:
        records(args.windows_11.resolve(), args.server_2025.resolve(), args.name, args.out.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
