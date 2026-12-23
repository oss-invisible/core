"""The restored (not maximized) main window of the official retail Firefox on a Windows runner, per display scale.

Per scale: fresh profile, retail launched with -marionette (chrome-privileged readings need it). Steps, each read by the page, by the
chrome and by Windows, with the page's events in order: `first` (as it came up), `maximize`, `restore`, `bigger` and `smaller`
(SetWindowPos on the window, as a resize done by the system), `taller_than_work` (height = work area + 200 device px),
`to_resize_to` (window.resizeTo from the chrome with a height above the work area), `same_size_from_maximized` (maximize, then restore
after resizing the normal rect to the maximized one). usage: measure_restored.py --install DIR --dpr 1.25 --out DIR
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes as w
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import display  # noqa: E402
from marionette import Client  # noqa: E402

PAGE = b"""<!doctype html><meta charset=utf-8><title>restored</title><body style="margin:0">
<script>
window.__events = [];
const snap = () => ({iw: innerWidth, ih: innerHeight, ow: outerWidth, oh: outerHeight, sx: screenX, sy: screenY,
  mx: mozInnerScreenX, my: mozInnerScreenY, dpr: devicePixelRatio, aw: screen.availWidth, ah: screen.availHeight,
  al: screen.availLeft, at: screen.availTop, vw: visualViewport.width, vh: visualViewport.height});
const log = (type) => window.__events.push(Object.assign({type, t: performance.now()}, snap()));
for (const type of ['resize', 'scroll', 'focus', 'blur', 'pageshow', 'mozfullscreenchange', 'fullscreenchange']) addEventListener(type, () => log(type));
document.addEventListener('visibilitychange', () => log('visibilitychange:' + document.visibilityState));
visualViewport.addEventListener('resize', () => log('visualViewport.resize'));
visualViewport.addEventListener('scroll', () => log('visualViewport.scroll'));
matchMedia('(orientation: portrait)').addEventListener('change', () => log('media.orientation'));
matchMedia('(min-width: 1200px)').addEventListener('change', () => log('media.min-width-1200'));
window.__snap = snap;
</script>"""

CHROME = """
const tb = document.getElementById('navigator-toolbox'), bm = document.getElementById('PersonalToolbar');
const r = gBrowser.selectedBrowser.getBoundingClientRect();
return {state: window.windowState, sizemode: document.documentElement.getAttribute('sizemode'), outerW: window.outerWidth,
  outerH: window.outerHeight, innerW: window.innerWidth, innerH: window.innerHeight, screenX: window.screenX, screenY: window.screenY,
  toolboxH: tb.getBoundingClientRect().height, bookmarksShown: !bm.collapsed, browser: [r.x, r.y, r.width, r.height],
  notifications: document.querySelectorAll('notification-message, notification').length, dpr: window.devicePixelRatio};
"""

PREFS = {"datareporting.policy.dataSubmissionPolicyBypassNotification": True, "browser.aboutwelcome.enabled": False,
         "startup.homepage_welcome_url": "", "startup.homepage_welcome_url.additional": "", "browser.shell.checkDefaultBrowser": False,
         "marionette.port": 2828}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", w.UINT), ("flags", w.UINT), ("showCmd", w.UINT), ("ptMin", w.POINT), ("ptMax", w.POINT), ("rc", w.RECT)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
user32.MonitorFromWindow.restype = w.HMONITOR
user32.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
user32.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


def rect(r):
    return [r.left, r.top, r.right, r.bottom]


def find_window(pid):
    found = []

    def each(hwnd, _):
        owner = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, 64)
        if name.value == "MozillaWindowClass" and user32.IsWindowVisible(hwnd):
            found.append((owner.value, hwnd))
        return True

    user32.EnumWindows(ENUM(each), 0)
    mine = [h for p, h in found if p == pid] or [h for _, h in found]
    return mine[0]


def native(hwnd):
    window, client, frame = w.RECT(), w.RECT(), w.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(window))
    user32.GetClientRect(hwnd, ctypes.byref(client))
    dwmapi.DwmGetWindowAttribute(w.HWND(hwnd), 9, ctypes.byref(frame), ctypes.sizeof(frame))
    origin = w.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    placement = WINDOWPLACEMENT(length=ctypes.sizeof(WINDOWPLACEMENT))
    user32.GetWindowPlacement(hwnd, ctypes.byref(placement))
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
    return {"window": rect(window), "client": rect(client), "client_origin": [origin.x, origin.y], "extended_frame": rect(frame),
            "showCmd": placement.showCmd, "normal_position": rect(placement.rc), "monitor": rect(info.rcMonitor), "work": rect(info.rcWork)}


class Run:
    def __init__(self, client, hwnd):
        self.client, self.hwnd = client, hwnd

    def read(self):
        page = self.client.execute_script("return (window.wrappedJSObject || window).__snap();", context="content")
        chrome = self.client.execute_script(CHROME, context="chrome")
        return {"page": page, "chrome": chrome, "native": native(self.hwnd)}

    def step(self, action=None):
        self.client.execute_script("(window.wrappedJSObject || window).__events.length = 0;", context="content")
        before = native(self.hwnd)
        if action:
            action()
        # settled: the same readings and no new event for 1.5 s
        last, since, end = None, time.monotonic(), time.monotonic() + 30
        while time.monotonic() < end:
            now = json.dumps([self.read(), self.client.execute_script("return (window.wrappedJSObject || window).__events.length;", context="content")])
            if now != last:
                last, since = now, time.monotonic()
            elif time.monotonic() - since >= 1.5:
                break
            time.sleep(0.2)
        out = self.read()
        out["events"] = self.client.execute_script("return JSON.parse(JSON.stringify((window.wrappedJSObject || window).__events));", context="content")
        out["native_before"] = before
        return out

    def chrome(self, script, *args):
        self.client.execute_script(script, list(args), context="chrome")

    def set_size(self, width, height):
        user32.SetWindowPos(self.hwnd, None, 0, 0, width, height, 0x0002 | 0x0004 | 0x0010)  # NOMOVE | NOZORDER | NOACTIVATE


def steps(run):
    out = {"first": run.step()}
    out["maximize"] = run.step(lambda: run.chrome("window.maximize();"))
    out["restore"] = run.step(lambda: run.chrome("window.restore();"))
    left, top, right, bottom = native(run.hwnd)["window"]
    width, height = right - left, bottom - top
    out["smaller"] = run.step(lambda: run.set_size(width - 160, height - 120))
    out["bigger"] = run.step(lambda: run.set_size(width - 40, height - 30))
    work = native(run.hwnd)["work"]
    out["taller_than_work"] = run.step(lambda: run.set_size(width - 40, work[3] - work[1] + 200))
    out["wider_than_work"] = run.step(lambda: run.set_size(work[2] - work[0] + 200, height - 30))
    out["resize_to_taller"] = run.step(lambda: run.chrome("window.resizeTo(900, screen.availHeight + 150);"))
    out["resize_to_small"] = run.step(lambda: run.chrome("window.resizeTo(1000, 700);"))
    out["maximize_again"] = run.step(lambda: run.chrome("window.maximize();"))
    out["restore_again"] = run.step(lambda: run.chrome("window.restore();"))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--dpr", type=float, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    raw = {"dpr": options.dpr, "prefs": PREFS, "display": display.apply(options.dpr, (1920, 1080))}
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/" % server.server_address[1]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        profile = Path(tmp) / "profile"
        profile.mkdir()
        (profile / "user.js").write_text("".join("user_pref(%s, %s);\n" % (json.dumps(k), json.dumps(v)) for k, v in PREFS.items()), "utf-8")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("MOZ_")}
        env["MOZ_REMOTE_ALLOW_SYSTEM_ACCESS"] = "1"
        process = subprocess.Popen([str(options.install / "firefox.exe"), "-no-remote", "-profile", str(profile), "-marionette", url],
                                   env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        client = Client(2828)
        try:
            client.connect()
            client.new_session()
            client.navigate(url)
            time.sleep(3)
            raw["steps"] = steps(Run(client, find_window(process.pid)))
        except Exception as error:  # noqa: BLE001 - the record says why a step could not be read
            raw["error"] = "%s: %s" % (type(error).__name__, error)
        finally:
            client.close()
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
            subprocess.run(["taskkill", "/T", "/F", "/IM", "firefox.exe"], capture_output=True)
    (options.out / "restored.json").write_text(json.dumps(raw, indent=1), "utf-8")
    server.shutdown()
    for name, step in raw.get("steps", {}).items():
        page, chrome, system = step["page"], step["chrome"], step["native"]
        print(name, "outer-inner=%dx%d" % (page["ow"] - page["iw"], page["oh"] - page["ih"]), "state=%s" % chrome["state"],
              "page=%s" % [page[k] for k in ("sx", "sy", "ow", "oh", "iw", "ih", "mx", "my")], "win=%s" % system["window"],
              "work=%s" % system["work"], "events=%s" % [e["type"] for e in step["events"]])
    print("display", json.dumps(raw["display"].get("effective_dpi")), raw["display"].get("reason", ""))
    if "error" in raw:
        print("ERROR", raw["error"])
        sys.exit(1)


if __name__ == "__main__":
    main()
