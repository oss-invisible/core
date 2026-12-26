"""Writes the pixel records of tests/data from retail Firefox: text_leaves_retail_<name>.json and blend_retail_<name>.json (the TEXT and BLEND sections of the host
gate's page) and ab_realm_retail_<name>.json (the canvases of abRealm(), scripts/host_gate/ab/realm.js).

    python scripts/capture_retail_pixels.py read <folder of firefox.exe> <out-dir>
    python scripts/capture_retail_pixels.py compare <read-dir> [--server]
    python scripts/capture_retail_pixels.py records <windows-11 read-dir> <windows-server-2025 read-dir> --name 162
    python scripts/capture_retail_pixels.py realm <folder of firefox.exe> <ja-JP|de-DE> <out-dir>
    python scripts/capture_retail_pixels.py realm-compare <realm-dir>
    python scripts/capture_retail_pixels.py realm-records <windows-11 realm-dir> <windows-server-2025 realm-dir> --name 162

``read`` runs the retail Firefox of the folder, once for each section at each scale (layout.css.devPixelsPerPx 1.0 and 1.5) on a new profile, on a page of this script on
127.0.0.1, and keeps what the page posted, with the version, the build id and the sha256 of firefox.exe and xul.dll, the Windows build, and the sha256 on this Windows of
each font file that the text record names.

``compare`` lists the leaves of a reading that are not those of the records of tests/data (with --server, the Server 2025 values of the text record laid over): the
control that says whether a runner reads what the machine of the records read.

``records`` writes the two files of tests/data from a reading on Windows 11 and one on Windows Server 2025. The fonts of Windows 11 must be those of the record, byte for byte.

``realm`` reads abRealm() in retail Firefox started on a new profile with the accept-language of the language, on a page served with that Content-Language; the job
sets the Windows regional format to the same language first. ``realm-compare`` lists what differs from tests/data/ab_realm_retail_159.json (the control).
``realm-records`` writes the record from both languages read on both Windows, which must read the same: "launch" is the browser of ja-JP, "context" holds the
measures of a document of de-DE and the OffscreenCanvas of ja-JP (the workers of a context follow the browser's language).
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
import time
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
    # Software WebRender and canvas in the content process: how the records of tests/data were read (the study's probe, on a Windows 11 with a GPU) and what the product
    # declares. A runner without a GPU does this by itself; the Windows 11 Arm runner, left to choose, never posts the page.
    "gfx.webrender.software": True,
    "gfx.canvas.accelerated": False,
    "layers.gpu-process.enabled": False,
}
REALM_FILE = ROOT / "scripts" / "host_gate" / "ab" / "realm.js"
#: the languages of abRealm(), with the accept-language of each
LANGUAGES = {"ja-JP": "ja, en-US, en", "de-DE": "de-DE, de, en-US, en"}
REALM_PREFS = {**PREFS, "datareporting.policy.dataSubmissionEnabled": False}
REALM_PAGE = (
    b"<!doctype html><meta charset=utf-8><script src=/realm.js></script><script>\n"
    b"(async () => { let out; try { out = {languages: navigator.languages, dpr: devicePixelRatio, realm: await abRealm()} }\n"
    b"catch (e) { out = {error: String(e && e.stack || e)} } await fetch('/out', {method: 'POST', body: JSON.stringify(out)}) })()\n</script>\n"
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha_of(value) -> str:
    """A leaf as the test hashes it."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def page(section: str, part: str = "") -> bytes:
    source = PAGE_FILE.read_text(encoding="utf-8")
    head = source[: source.index(_BANNER + "TEXT")]
    # Diagnosis only: every item the page puts is told to the server, so a page that never posts shows where it stopped.
    # The request is synchronous: sendBeacon refuses past 64 KiB in flight, and a loop with no await gives none back.
    head = head.replace("const put = (k, v) => { G.items[k] = v; };",
                        "let told = 0;\nconst put = (k, v) => { G.items[k] = v; tell((++told) + ' ' + k); };\nfunction tell(line) { const x = new XMLHttpRequest(); x.open('POST', '/progress', false); x.send(line); }\ntell('0 script started');")
    body = source[source.index(_BANNER + section) : source.index(_BANNER + SECTIONS[section])]
    # Diagnosis: the page stops at the same item whatever script follows it. The fallback loop is read in a visit of its own ("fallback"), and the
    # rest of the section in another ("rest"): a script whose draw never returns hangs the short visit too; something that builds up over the draws does not.
    if part:
        start = body.index("const SCRIPTS = {")
        end = body.index("width); }\n", start) + len("width); }\n")
        body = body[: body.index("for (const f of FONTS)")] + body[start:end] if part == "fallback" else body[:start] + body[end:]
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


def visit(firefox: Path, files: dict, prefs: dict, headers: dict) -> bytes:
    """What the page of `files` posts, in a retail Firefox on a new profile with `prefs`."""
    posted, done, progress, started = [], threading.Event(), [], time.monotonic()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            print("GET %s after %.0f s" % (self.path, time.monotonic() - started), flush=True)
            kind, body = files.get(self.path, files["/"])
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(204)
            self.end_headers()
            if self.path == "/progress":
                progress.append((time.monotonic() - started, data.decode("utf-8", "replace")))
                return
            posted.append(data)
            done.set()

    profile = tempfile.mkdtemp(prefix="retail-pixels-")
    Path(profile, "user.js").write_text("".join("user_pref(%s, %s);\n" % (json.dumps(k), json.dumps(v)) for k, v in prefs.items()), encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/" % server.server_address[1]
    browser = subprocess.Popen([str(firefox), "-no-remote", "-wait-for-browser", "-profile", profile, url])
    try:
        arrived = done.wait(300)
        if not arrived:
            ask = "Get-Process firefox | ForEach-Object { '{0} cpu={1} ws={2}MB responding={3}' -f $_.Id, $_.CPU, [int]($_.WorkingSet64/1MB), $_.Responding }"
            for turn in (1, 2):
                print(subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True).stdout, flush=True)
                time.sleep(20)
            print("dumps: %s" % [str(p.relative_to(profile)) for p in Path(profile).rglob("*.dmp")], flush=True)
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(browser.pid)], capture_output=True)
        browser.wait(30)
        server.shutdown()
        server.server_close()
        shutil.rmtree(profile, ignore_errors=True)
    numbered = sorted((int(k.split(" ", 1)[0]), round(s), k.split(" ", 1)[1]) for s, k in progress)
    seen = {n for n, _, _ in numbered}
    top = numbered[-1][0] if numbered else 0
    print("items told: %d, highest number %d; highest ones: %s; numbers never told: %s" % (len(progress), top, numbered[-4:], [n for n in range(top) if n not in seen][:10]), flush=True)
    if not arrived:
        raise SystemExit("the page posted nothing in 900 s")
    return posted[0]


def build_header(folder: Path) -> dict:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(folder / "application.ini", encoding="utf-8")
    return {
        "Version": ini["App"]["Version"],
        "BuildID": ini["App"]["BuildID"],
        "firefox_exe_sha256": sha256(folder / "firefox.exe"),
        "xul_dll_sha256": sha256(folder / "xul.dll"),
        "windows": windows(),
        "date": datetime.date.today().isoformat(),
    }


def read(folder: Path, out: Path) -> None:
    fonts_dir = Path(os.environ["WINDIR"]) / "Fonts"
    names = json.loads((DATA / "text_leaves_retail_159.json").read_text(encoding="utf-8"))["fonts"]
    header = {
        **build_header(folder),
        "page_sha256": sha256(PAGE_FILE),
        "fonts_of_this_windows": {name: (sha256(fonts_dir / name) if (fonts_dir / name).is_file() else None) for name in sorted(names)},
    }
    out.mkdir(parents=True, exist_ok=True)
    for scale in SCALES:
        reading = {"header": header}
        for section in SECTIONS:
            prefs = {**PREFS, "layout.css.devPixelsPerPx": scale}
            posted, data = b"", None
            for part in tuple(os.environ.get("PIXEL_PARTS", "fallback,rest").split(",")) if section == "TEXT" else ("",):
                print("%s at %s, part %s" % (section, scale, part or "whole"), flush=True)
                one = visit(folder / "firefox.exe", {"/": ("text/html; charset=utf-8", page(section, part))}, prefs, {})
                read_one = json.loads(one)
                if "error" in read_one:
                    raise SystemExit("the page failed (%s at %s): %s" % (section, scale, read_one["error"]))
                if read_one["meta"]["devicePixelRatio"] != float(scale):
                    raise SystemExit("asked scale %s, the page read %s" % (scale, read_one["meta"]["devicePixelRatio"]))
                posted += one
                if data is None:
                    data = read_one
                else:
                    data["items"].update(read_one["items"])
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


def culture() -> str:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\International") as key:
        return winreg.QueryValueEx(key, "LocaleName")[0]


def realm_read(folder: Path, language: str, out: Path) -> None:
    if culture() != language:
        raise SystemExit("the Windows regional format is %s: set it to %s first" % (culture(), language))
    files = {"/": ("text/html; charset=utf-8", REALM_PAGE), "/realm.js": ("text/javascript; charset=utf-8", REALM_FILE.read_bytes())}
    prefs = {**REALM_PREFS, "intl.accept_languages": LANGUAGES[language]}
    data = json.loads(visit(folder / "firefox.exe", files, prefs, {"Content-Language": language}))
    if "error" in data:
        raise SystemExit("the page failed (%s): %s" % (language, data["error"]))
    header = {**build_header(folder), "culture": language, "realm_js_sha256": sha256(REALM_FILE)}
    out.mkdir(parents=True, exist_ok=True)
    (out / ("realm-%s.json" % language)).write_text(json.dumps({"header": header, "read": data}, ensure_ascii=False), encoding="utf-8")
    print("abRealm() of %s: canvas %s, offscreen %s" % (language, data["realm"].get("canvas"), data["realm"].get("offscreen")))


def realm_leaves(folder: Path) -> tuple:
    """The record's reading and the headers, from the two languages read on one Windows."""
    files = {language: json.loads((folder / ("realm-%s.json" % language)).read_text(encoding="utf-8")) for language in LANGUAGES}
    realm = {language: data["read"]["realm"] for language, data in files.items()}
    leaf = lambda language, name: realm[language][name.split(".")[0]][name.split(".")[1]]
    names = ("canvas.measure", "canvas.pixels", "canvas.toDataURL", "offscreen.measure", "offscreen.png")
    reading = {
        "launch": {name: leaf("ja-JP", name) for name in names},
        "context": {name: leaf("de-DE" if name == "canvas.measure" else "ja-JP", name) for name in ("canvas.measure", "offscreen.measure", "offscreen.png")},
    }
    return reading, {language: data["header"] for language, data in files.items()}


def realm_compare(folder: Path) -> None:
    record = json.loads((DATA / "ab_realm_retail_159.json").read_text(encoding="utf-8"))["reading"]
    reading, headers = realm_leaves(folder)
    print("read: Firefox %s on %s" % (headers["ja-JP"]["Version"], headers["ja-JP"]["windows"]))
    for context in ("launch", "context"):
        differing = sorted(name for name in set(record[context]) | set(reading[context]) if record[context].get(name) != reading[context].get(name))
        print("%s: %d leaves, %d differ from the record %s" % (context, len(reading[context]), len(differing), differing))


def realm_records(windows_11: Path, server_2025: Path, name: str, out: Path) -> None:
    (reading, headers), (other, other_headers) = realm_leaves(windows_11), realm_leaves(server_2025)
    same = ("BuildID", "realm_js_sha256")
    if any(headers[language][key] != other_headers[language][key] for language in LANGUAGES for key in same):
        raise SystemExit("the two readings are of another build or of another page")
    if reading != other:
        raise SystemExit("abRealm() does not read the same on the two Windows: the record has one expectation, decide before writing")
    header = headers["ja-JP"]
    retail = {key: header[key] for key in ("Version", "BuildID", "firefox_exe_sha256", "xul_dll_sha256", "date", "windows", "realm_js_sha256")}
    retail["windows_server"] = other_headers["ja-JP"]["windows"]
    about = "Written by scripts/capture_retail_pixels.py. Never edited by hand."
    write(out / ("ab_realm_retail_%s.json" % name), {"about": about, "retail": retail, "reading": reading})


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
    four = commands.add_parser("realm")
    four.add_argument("folder", type=Path)
    four.add_argument("language", choices=sorted(LANGUAGES))
    four.add_argument("out", type=Path)
    five = commands.add_parser("realm-compare")
    five.add_argument("read_dir", type=Path)
    six = commands.add_parser("realm-records")
    six.add_argument("windows_11", type=Path)
    six.add_argument("server_2025", type=Path)
    six.add_argument("--name", required=True)
    six.add_argument("--out", type=Path, default=DATA)
    args = parser.parse_args()
    if args.command == "read":
        read(args.folder.resolve(), args.out.resolve())
    elif args.command == "compare":
        compare(args.read_dir.resolve(), args.server)
    elif args.command == "records":
        records(args.windows_11.resolve(), args.server_2025.resolve(), args.name, args.out.resolve())
    elif args.command == "realm":
        realm_read(args.folder.resolve(), args.language, args.out.resolve())
    elif args.command == "realm-compare":
        realm_compare(args.read_dir.resolve())
    else:
        realm_records(args.windows_11.resolve(), args.server_2025.resolve(), args.name, args.out.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
