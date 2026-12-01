"""One measurement: retail Firefox, one window, maximized.

    python scripts/retail/window_geometry/measure.py --install DIR --build build.json --dpr 1 --launch a
        --resolution 1920x1080 --out DIR [--mode devPixelsPerPx]

The launch is `firefox.exe -no-remote -profile <fresh empty directory> -marionette <page url>`: a profile whose
only file is a user.js with `marionette.port` (and, for the derived path, `layout.css.devPixelsPerPx`), nothing
in distribution/policies.json, and no MOZ_* variable but MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1, without which Marionette refuses
the chrome context. Marionette is the one difference from retail-capture.yml; why it is allowed is in the header of
.github/workflows/retail-window-geometry.yml.

Steps (plan.py says which launch takes which). `maximized` has the same fields as every full record (what the page reads, what the
chrome reads, what Windows says about the top-level window, and a real mouse move over the content), and what the page read in
its first moments: `content.early` (parse, DOMContentLoaded, the first and second animation frame, load; page.html's first inline
script, which is the one of surface.html). The steps of plan.ROUND5_STEPS, taken on launches a and b (p and q where no display launch could be made), in
this order: on the maximized window, element fullscreen entered by a REAL click (SendInput on #fs, whose handler calls
requestFullscreen; Marionette cannot give the user activation) and left by document.exitFullscreen() (`fullscreen_max_in`,
`fullscreen_max_out`), F11-style fullscreen by window.fullScreen in the chrome (`f11_max_in`, `f11_max_out`), the main page with a
same-origin and a cross-site iframe, each recording its own content record after real mouse moves over it (`iframes_max`), the same
two origins as four iframes under CSS transforms (a container with scale(1.5), one with rotate(10deg), each holding a 300x120 frame,
one at a time; every mouse event a frame saw at three points of its transformed area is kept: `iframes_transformed`), and two popups
opened by a real click on #open, the second with left and top (`popup`, `popup_pos`), and between them two popups at once, the
first kept open while the second opens (`popup_second`: the second popup's record, and the first's screenX/Y and rect; the popup page records its content
record, its first moments (`content.early`) and Windows' rects of its window are kept; it is closed), and last, the page zoom of the
maximized window by REAL keys sent through SendInput (`zoom`, round 9: Ctrl+=, then Ctrl+0 and Ctrl+-, then Ctrl+0; each moment is read
back as devicePixelRatio = scale x zoom, else that moment is `not_possible`), and, after it, `drag` (the drag round: two REAL drags with the OS
mouse, SendInput, from a box of the top document into a frame of another site and into the top document; both documents record every drag
event, and the chrome's reading of fission and of the process of each document is kept), and, after it, `rollup` (round 10: twelve cases on a
fresh load of rollup.html, each a real press, double click, right press or wheel with SendInput while the select's dropdown, the datalist's popup
or the context menu is open; the page's events and the popups' states 50 ms after the press, 50 ms after the release and a second later are
kept; and five cases with the select in a frame of another site, on a fresh load of rollup_cross.html), and, after it, `popup_sizes` (the main
page loaded again, a popup opened by a real click with each of nine window.open features, read at its first script, 1.0 s after it reported
load and once settled), `stencil` (stencil.html: the WebGL stencil masks a page reads after it sets them) and, last of all, `edge_probe` (the
press on the anchor's last device pixel and a plain click on a button, each with the evidence of a stuck input). Launch f (a fresh profile)
takes `popup_fresh` first, before `maximized`: a popup from the main window as it came up and after two resizes of it. A step this browser did not
allow is `{"not_possible": reason}`.
Writes OUT/raw.json. The result is valid only when no process of the install folder is left.
"""
from __future__ import annotations

import argparse
import ctypes
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from ctypes import wintypes as w
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import display  # noqa: E402
import drag_record  # noqa: E402
import environment  # noqa: E402
import marionette  # noqa: E402
import plan  # noqa: E402
import rollup_record  # noqa: E402
import surfaces  # noqa: E402
import run_retail_capture as launcher  # noqa: E402
from native import GUITHREADINFO, INPUT, MONITORINFO, POINT, RECT, WINDOWPLACEMENT, api, guarded  # noqa: E402

FORMAT = "retail-window-geometry/1"
PAGE = HERE / "page.html"
#: What PageServer serves, by path: the main page, the script every page runs, the page of an iframe and of a popup, and the two pages of
#: the drag (the top page and its frame), the page of the rollup, the top page and the frame of the rollup with the select in a frame of
#: another site and their recorder, and the page of the stencil.
SERVED = {"/": ("page.html", "text/html; charset=utf-8"), "/page.js": ("page.js", "text/javascript; charset=utf-8"),
          "/surface.html": ("surface.html", "text/html; charset=utf-8"), "/drag.html": ("drag.html", "text/html; charset=utf-8"),
          "/drag_frame.html": ("drag_frame.html", "text/html; charset=utf-8"), "/rollup.html": ("rollup.html", "text/html; charset=utf-8"),
          "/rollup_cross.html": ("rollup_cross.html", "text/html; charset=utf-8"),
          "/rollup_frame.html": ("rollup_frame.html", "text/html; charset=utf-8"),
          "/rollup_events.js": ("rollup_events.js", "text/javascript; charset=utf-8"),
          "/stencil.html": ("stencil.html", "text/html; charset=utf-8"), "/probe.html": ("probe.html", "text/html; charset=utf-8")}
HOLD_SECONDS, SETTLE_TIMEOUT, POLL_SECONDS = 1.0, 20.0, 0.25
#: Where the mouse goes, as fractions of the content area.
MOUSE_FRACTIONS = ((0.25, 0.3), (0.5, 0.5), (0.75, 0.7))
#: The one variable the launch sets: Marionette refuses chrome-context script without it (Firefox 159).
MARIONETTE_ENV = {"MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"}
CLASS_NAME = "MozillaWindowClass"
DWMWA_EXTENDED_FRAME_BOUNDS, GWL_STYLE, GWL_EXSTYLE, MONITOR_DEFAULTTONEAREST = 9, -16, -20, 2
MOUSEEVENTF_MOVE, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x1, 0x8000, 0x4000
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x2, 0x4
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_WHEEL = 0x8, 0x10, 0x800
#: The two button events of each button the rollup presses.
BUTTON_FLAGS = {"left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP), "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)}
KEYEVENTF_KEYUP = 0x2
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79

CHROME_STATE = """
const rect = (r) => ({x: r.x, y: r.y, width: r.width, height: r.height});
return {windowState: window.windowState, maximized: window.windowState === window.STATE_MAXIMIZED,
  screenX: window.screenX, screenY: window.screenY, outerWidth: window.outerWidth, outerHeight: window.outerHeight,
  innerWidth: window.innerWidth, innerHeight: window.innerHeight, devicePixelRatio: window.devicePixelRatio,
  stack: rect(gBrowser.selectedBrowser.closest('.browserStack').getBoundingClientRect()),
  browser: rect(gBrowser.selectedBrowser.getBoundingClientRect()),
  sizemode: document.documentElement.getAttribute('sizemode')};"""
CONTENT_STATE = """
const m = (window.wrappedJSObject || window).__m;
return {innerWidth: window.innerWidth, innerHeight: window.innerHeight, outerWidth: window.outerWidth,
  outerHeight: window.outerHeight, screenX: window.screenX, screenY: window.screenY, screenLeft: window.screenLeft,
  screenTop: window.screenTop, mozInnerScreenX: window.mozInnerScreenX, mozInnerScreenY: window.mozInnerScreenY,
  devicePixelRatio: window.devicePixelRatio,
  screen: {width: screen.width, height: screen.height, availWidth: screen.availWidth, availHeight: screen.availHeight,
           availLeft: screen.availLeft, availTop: screen.availTop},
  events: {count: m.count, dx: m.dx, dy: m.dy},
  probe: JSON.parse((window.wrappedJSObject || window).__probe())};"""
CONTENT_SIZE = "return [window.outerWidth, window.outerHeight, window.innerWidth, window.innerHeight];"
CHROME_SIZE = ("return [window.windowState === window.STATE_MAXIMIZED, window.innerWidth, window.innerHeight, window.outerWidth, "
               "window.outerHeight, document.documentElement.getAttribute('sizemode')];")
PAGE_READY = "return !!(window.wrappedJSObject || window).__m;"
RESET_EVENTS = "(window.wrappedJSObject || window).__reset(); return true;"
TWO_FRAMES = ("const done = arguments[arguments.length - 1]; let once = false; "
              "const end = (v) => { if (!once) { once = true; done(v); } }; setTimeout(() => end(false), 2000); "
              "requestAnimationFrame(() => requestAnimationFrame(() => end(true)));")


class MeasureError(Exception):
    """The measurement could not be taken as asked."""


# --------------------------------------------------------------------------- the launch


def launch_command(firefox_exe: Path, profile: Path, url: str) -> List[str]:
    return [str(firefox_exe), "-no-remote", "-profile", str(profile), "-marionette", url]


def launch_env(base: Dict[str, str]) -> Dict[str, str]:
    """The runner's environment without any MOZ_* variable, plus MARIONETTE_ENV."""
    env = {k: v for k, v in base.items() if not k.upper().startswith("MOZ_")}
    env.update(MARIONETTE_ENV)
    return env


def user_js(prefs: Dict[str, Any]) -> str:
    return "".join(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n" for name, value in sorted(prefs.items()))


def assert_launch(command: Sequence[str], profile: Path, install_dir: Path, env: Dict[str, str],
                  prefs: Dict[str, Any]) -> None:
    """Refuse anything but the declared launch: this command, a profile of one user.js with exactly `prefs`, no policy, no MOZ_* but MARIONETTE_ENV."""
    problems: List[str] = []
    if len(command) != 6 or list(command[1:5]) != ["-no-remote", "-profile", str(profile), "-marionette"]:
        problems.append(f"the command is {list(command)}")
    names = sorted(p.name for p in profile.iterdir())
    if names != ["user.js"]:
        problems.append(f"the profile holds {names}, not just user.js")
    elif (profile / "user.js").read_text(encoding="utf-8") != user_js(prefs):
        problems.append("user.js is not exactly the declared prefs")
    for relative in launcher.FORBIDDEN_IN_INSTALL:
        if (install_dir / relative).exists():
            problems.append(f"the install folder has {relative.as_posix()}")
    moz = sorted(k for k in env if k.upper().startswith("MOZ_") and (k, env[k]) not in MARIONETTE_ENV.items())
    if moz:
        problems.append(f"the environment sets {moz}")
    if problems:
        raise MeasureError("not the declared launch: " + "; ".join(problems))


class PageServer:
    """Serves the pages of SERVED on 127.0.0.1 and nothing else (and on ::1 at the same port when `also_ipv6`, for a page reached
    as `localhost`)."""

    def __init__(self, folder: Path = HERE, also_ipv6: bool = False) -> None:
        files = {path: ((folder / name).read_bytes(), kind) for path, (name, kind) in SERVED.items()}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                served = files.get(self.path.split("?")[0])
                body = served[0] if served else b""
                self.send_response(200 if served else 404)
                self.send_header("Content-Type", served[1] if served else "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        class Server6(http.server.ThreadingHTTPServer):
            address_family = socket.AF_INET6

        self.httpds = [http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)]
        self.port = self.httpds[0].server_address[1]
        if also_ipv6:
            try:
                self.httpds.append(Server6(("::1", self.port), Handler))
            except OSError:
                pass  # no IPv6 loopback on this machine: localhost falls back to 127.0.0.1
        for httpd in self.httpds:
            threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        for httpd in self.httpds:
            httpd.shutdown()
            httpd.server_close()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# --------------------------------------------------------------------------- waiting


def wait_stable(read: Callable[[], Any], ready: Callable[[Any], bool] = lambda v: True, hold: float = HOLD_SECONDS,
                timeout: float = SETTLE_TIMEOUT, poll: float = POLL_SECONDS, clock: Callable[[], float] = time.monotonic,
                sleep: Callable[[float], None] = time.sleep) -> Tuple[Any, bool]:
    """Poll `read` until it is `ready` and has not changed for `hold` seconds. Returns (last value, settled)."""
    start = clock()
    last, since = None, start
    while clock() - start <= timeout:
        now = read()
        if now != last:
            last, since = now, clock()
        if ready(now) and clock() - since >= hold:
            return now, True
        sleep(poll)
    return last, False


# --------------------------------------------------------------------------- Windows


def find_windows(pids: Sequence[int]) -> List[int]:
    """Every visible top-level window of class MozillaWindowClass owned by one of `pids` (the popup is one besides the main window)."""
    a, found = api(), []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd: int, _: int) -> bool:
        pid, name = w.DWORD(), ctypes.create_unicode_buffer(64)
        a.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        a.user32.GetClassNameW(hwnd, name, 64)
        if pid.value in pids and name.value == CLASS_NAME and a.user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    a.user32.EnumWindows(visit, 0)
    return found


def find_window(pids: Sequence[int]) -> Optional[int]:
    """The first visible top-level window of class MozillaWindowClass owned by one of `pids`."""
    found = find_windows(pids)
    return found[0] if found else None


def window_record(hwnd: int) -> Dict[str, Any]:
    """What Windows says about the top-level window, in device pixels."""
    a = api()

    def rect_of(fn: Callable[[Any, Any], Any]) -> List[int]:
        r = RECT()
        fn(hwnd, ctypes.byref(r))
        return r.list()

    frame = RECT()
    hresult = a.dwm.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(frame), ctypes.sizeof(frame))
    origin, placement, info = POINT(0, 0), WINDOWPLACEMENT(), MONITORINFO()
    a.user32.ClientToScreen(hwnd, ctypes.byref(origin))
    placement.length = ctypes.sizeof(placement)
    a.user32.GetWindowPlacement(hwnd, ctypes.byref(placement))
    info.cbSize = ctypes.sizeof(info)
    a.user32.GetMonitorInfoW(a.user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), ctypes.byref(info))
    return {"window_rect": rect_of(a.user32.GetWindowRect), "extended_frame_bounds": frame.list(),
            "extended_frame_bounds_hresult": hresult, "client_rect": rect_of(a.user32.GetClientRect),
            "client_origin": [origin.x, origin.y],
            "placement": {"showCmd": placement.showCmd, "rcNormalPosition": placement.rcNormalPosition.list()},
            "dpi": a.user32.GetDpiForWindow(hwnd),
            "style": a.user32.GetWindowLongPtrW(hwnd, GWL_STYLE) & 0xFFFFFFFF,
            "exstyle": a.user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF,
            "monitor_rect": info.rcMonitor.list(), "work_rect": info.rcWork.list()}


def class_name(hwnd: Any) -> Optional[str]:
    """The window class of `hwnd` (None for no window)."""
    if not hwnd:
        return None
    buffer = ctypes.create_unicode_buffer(256)
    api().user32.GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def window_facts(hwnd: Any, browser: Any) -> Dict[str, Any]:
    """A window as the evidence of a popup that did not open keeps it: its handle, class, root window and root owner (GetAncestor), whether
    it is the browser window and whether its root is."""
    a = api()
    root = a.user32.GetAncestor(hwnd, surfaces.GA_ROOT) if hwnd else None
    owner = a.user32.GetAncestor(hwnd, surfaces.GA_ROOTOWNER) if hwnd else None
    return {"hwnd": hwnd, "class": class_name(hwnd), "root": root, "root_class": class_name(root), "root_owner": owner,
            "root_owner_class": class_name(owner), "is_browser": bool(hwnd) and hwnd == browser,
            "root_is_browser": bool(root) and root == browser, "root_owner_is_browser": bool(owner) and owner == browser}


def foreground_facts(browser: Any) -> Dict[str, Any]:
    """The window that has the foreground (GetForegroundWindow)."""
    return window_facts(api().user32.GetForegroundWindow(), browser)


def point_facts(point: Tuple[int, int], browser: Any) -> Dict[str, Any]:
    """The window under `point` (device px, WindowFromPoint)."""
    return dict(window_facts(api().user32.WindowFromPoint(POINT(int(point[0]), int(point[1]))), browser), point=[int(point[0]), int(point[1])])


def cursor_facts() -> List[int]:
    """Where the cursor is (GetCursorPos)."""
    at = POINT()
    api().user32.GetCursorPos(ctypes.byref(at))
    return [at.x, at.y]


def gui_thread_facts(browser: Any) -> Dict[str, Any]:
    """GetGUIThreadInfo for the thread of the browser window: the active, focus, capture, menu-owner and move-size windows (each with its
    class, whether it is the browser window and whether it belongs to the browser's process), the raw flags and the flags decoded."""
    a = api()
    pid = w.DWORD()
    thread = a.user32.GetWindowThreadProcessId(browser, ctypes.byref(pid))
    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(info)
    ok = a.user32.GetGUIThreadInfo(thread, ctypes.byref(info))

    def window(hwnd: Any) -> Any:
        if not hwnd:
            return None
        other = w.DWORD()
        a.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(other))
        return {"hwnd": hwnd, "class": class_name(hwnd), "is_browser": hwnd == browser, "in_browser_process": other.value == pid.value}

    return {"ok": bool(ok), "thread": thread, "flags": info.flags, "flags_decoded": [n for bit, n in surfaces.GUI_FLAGS if info.flags & bit],
            "hwndActive": window(info.hwndActive), "hwndFocus": window(info.hwndFocus), "hwndCapture": window(info.hwndCapture),
            "hwndMenuOwner": window(info.hwndMenuOwner), "hwndMoveSize": window(info.hwndMoveSize)}


def buttons_facts() -> Dict[str, Any]:
    """The state of the mouse buttons Windows has (GetAsyncKeyState: the raw value and whether the button is down) and whether the buttons
    are swapped (GetSystemMetrics SM_SWAPBUTTON)."""
    a = api()
    out: Dict[str, Any] = {}
    for name, key in (("left", surfaces.VK_LBUTTON), ("right", surfaces.VK_RBUTTON), ("middle", surfaces.VK_MBUTTON)):
        raw = a.user32.GetAsyncKeyState(key) & 0xFFFF
        out[name] = {"raw": raw, "down": bool(raw & 0x8000)}
    out["swapped"] = bool(a.user32.GetSystemMetrics(surfaces.SM_SWAPBUTTON))
    return out


def part(read: Callable[[], Any]) -> Any:
    """One part of the evidence: what `read` returns, or the error as a string; a part that fails never hides the others or the reason."""
    try:
        return read()
    except Exception as exc:  # noqa: BLE001 - recorded, never raised
        return f"error: {type(exc).__name__}: {exc}"[:300]


def mouse_points(chrome: Dict[str, Any], native: Dict[str, Any]) -> List[Tuple[int, int]]:
    """Screen points (device pixels) inside the content area: the browser's rect in the chrome, scaled, from the client origin."""
    ox, oy = native["client_origin"]
    rect, scale = chrome["browser"], chrome["devicePixelRatio"]
    return [(round(ox + (rect["x"] + fx * rect["width"]) * scale), round(oy + (rect["y"] + fy * rect["height"]) * scale))
            for fx, fy in MOUSE_FRACTIONS]


def move_mouse(points: Sequence[Tuple[int, int]], pause: float = 0.2) -> List[Dict[str, Any]]:
    """Real absolute mouse moves with SendInput; reports where the cursor was after each."""
    a, out = api(), []
    vx, vy = a.user32.GetSystemMetrics(SM_XVIRTUALSCREEN), a.user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw, vh = a.user32.GetSystemMetrics(SM_CXVIRTUALSCREEN), a.user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    for x, y in points:
        item = INPUT(type=0)
        item.mi.dx, item.mi.dy = round((x - vx) * 65535 / (vw - 1)), round((y - vy) * 65535 / (vh - 1))
        item.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        sent = a.user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT))
        time.sleep(pause)
        at = POINT()
        a.user32.GetCursorPos(ctypes.byref(at))
        out.append({"asked": [x, y], "sent": sent, "cursor": [at.x, at.y]})
    return out


def mouse_button(flag: int, data: int = 0) -> int:
    """One real mouse button or wheel event with SendInput (MOUSEEVENTF_LEFTDOWN, LEFTUP, RIGHTDOWN, RIGHTUP at the cursor, or WHEEL with
    `data` as mouseData, a signed wheel delta); what SendInput took."""
    item = INPUT(type=0)
    item.mi.dwFlags = flag
    item.mi.mouseData = data & 0xFFFFFFFF
    return api().user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT))


def wheel(point: Tuple[int, int], delta: int = surfaces.ROLLUP_WHEEL_DELTA, pause: float = 0.2) -> Dict[str, Any]:
    """A real wheel event with SendInput: the mouse moves to `point`, then MOUSEEVENTF_WHEEL with mouseData `delta` (-120: one notch
    down) goes to the window under the cursor. Reports where the cursor was and what SendInput took."""
    moved = move_mouse([point], pause)[0]
    return dict(moved, delta=delta, wheel_sent=mouse_button(MOUSEEVENTF_WHEEL, delta))


def client_area_animation() -> Dict[str, Any]:
    """SystemParametersInfo SPI_GETCLIENTAREAANIMATION (animations in the client area, the setting reduced motion reads) and the
    double-click time Windows has (GetDoubleClickTime, milliseconds)."""
    a, flag = api(), w.BOOL()
    ok = a.user32.SystemParametersInfoW(surfaces.SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(flag), 0)
    return {"ok": bool(ok), "enabled": bool(flag.value), "double_click_ms": a.user32.GetDoubleClickTime()}


def click(point: Tuple[int, int], pause: float = 0.2) -> Dict[str, Any]:
    """A real click with SendInput: the mouse moves there, then the left button goes down and up (a page gets the user
    activation fullscreen and a popup need). Reports where the cursor was and what SendInput took."""
    moved = move_mouse([point], pause)[0]
    sent = []
    for flag in (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP):
        sent.append(mouse_button(flag))
        time.sleep(0.05)
    return dict(moved, buttons_sent=sent)


def drag_mouse(start: Tuple[int, int], end: Tuple[int, int], steps: int = surfaces.DRAG_STEPS, down_pause: float = surfaces.DRAG_DOWN_PAUSE,
               step_pause: float = surfaces.DRAG_STEP_PAUSE, hold: float = surfaces.DRAG_HOLD) -> Dict[str, Any]:
    """A real drag with SendInput, the real cursor and the real left button: the mouse moves to `start`, the left button goes down, a
    pause, `steps` absolute moves in a straight line to `end` with `step_pause` after each (the cursor is read back after each), a
    hold on `end`, and the left button goes up. The button goes up even when a move raised. Reports where the cursor was and what
    SendInput took for each event."""
    start_move = move_mouse([start])[0]
    down = mouse_button(MOUSEEVENTF_LEFTDOWN)
    up = None
    try:
        time.sleep(down_pause)
        moves = move_mouse(surfaces.drag_path(start, end, steps), step_pause)
        time.sleep(hold)
    finally:
        up = mouse_button(MOUSEEVENTF_LEFTUP)
    return {"start": start_move, "down_sent": down, "moves": moves, "hold": hold, "up_sent": up, "cursor_at_up": moves[-1]["cursor"]}


def press(chord: Sequence[int], pause: float = 0.1) -> List[int]:
    """A real key chord with SendInput (virtual-key codes): each key goes down in order, then all come up in reverse order.
    Reports what SendInput took for each event."""
    a, sent = api(), []
    for flag in (0, KEYEVENTF_KEYUP):
        for vk in (chord if flag == 0 else reversed(chord)):
            item = INPUT(type=1)
            item.ki.wVk = vk
            item.ki.dwFlags = flag
            sent.append(a.user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT)))
            time.sleep(pause)
    return sent


# --------------------------------------------------------------------------- the steps


class Session:
    """One running browser: its Marionette client and the install folder whose processes are its own."""

    def __init__(self, client: marionette.Client, install_dir: Path, table: launcher.ProcessTable,
                 urls: Optional[Dict[str, str]] = None) -> None:
        self.client, self.install_dir, self.table = client, install_dir, table
        #: The pages the surfaces load: `popup`, and the iframes `same` and `cross`.
        self.urls = urls or {}

    def chrome(self, script: str, args: Optional[list] = None) -> Any:
        return self.client.execute_script(script, args, context="chrome")

    def content(self, script: str, args: Optional[list] = None) -> Any:
        return self.client.execute_script(script, args, context="content")

    def chrome_read(self, script: str) -> Any:
        """A read in the chrome scope that leaves Marionette in the content context, even when the script raised: the commands that
        are only supported there (WebDriver:Navigate) follow it."""
        try:
            return self.chrome(script)
        finally:
            self.client.set_context("content")

    def navigate(self, url: str) -> Any:
        """Load `url` in the selected tab, in the content context (WebDriver:Navigate is not supported in the chrome one)."""
        self.client.set_context("content")
        return self.client.navigate(url)

    def hwnd(self) -> int:
        hwnd = find_window(self.table.under(self.install_dir))
        if hwnd is None:
            raise MeasureError("no visible MozillaWindowClass window of the launched firefox")
        return hwnd

    def windows(self) -> List[int]:
        return find_windows(self.table.under(self.install_dir))

    def native(self, hwnd: int) -> Dict[str, Any]:
        return guarded(lambda: window_record(hwnd))

    def foreground(self, hwnd: int) -> None:
        api().user32.SetForegroundWindow(hwnd)

    def click(self, point: Tuple[int, int]) -> Dict[str, Any]:
        return click(point)

    def move(self, points: Sequence[Tuple[int, int]]) -> List[Dict[str, Any]]:
        return move_mouse(points)

    def drag_mouse(self, start: Tuple[int, int], end: Tuple[int, int]) -> Dict[str, Any]:
        return drag_mouse(start, end)

    def button(self, flag: int) -> int:
        return mouse_button(flag)

    def wheel(self, point: Tuple[int, int]) -> Dict[str, Any]:
        return wheel(point)

    def type_letter(self) -> List[int]:
        return press((surfaces.VK_A,))

    def record(self) -> Dict[str, Any]:
        """The full record of the window as it is now, then a real mouse move over the content and what the page saw."""
        chrome = self.chrome(CHROME_STATE)
        hwnd = self.hwnd()
        native = self.native(hwnd)
        self.foreground(hwnd)
        self.content(RESET_EVENTS)
        moves = self.move(mouse_points(chrome, native))
        self.client.execute_async_script(TWO_FRAMES, context="content")
        return {"chrome": chrome, "native": native, "input": moves, "content": self.content(CONTENT_STATE)}

    def maximized(self) -> Dict[str, Any]:
        self.chrome("window.maximize(); return true;")

        def read() -> Any:
            return [self.chrome(CHROME_SIZE), self.content(CONTENT_SIZE)]

        # `settled` describes the window: its state is maximized and its sizes have not changed for a second. The chrome's sizemode attribute
        # turns after the state, and in some runs never does; it is waited for a while on its own and recorded (`sizemode_settled`), and the
        # judge prints it as information (a page cannot read it).
        _, settled = wait_stable(read, ready=lambda v: v[0][0] is True)
        sizemode, sizemode_settled = wait_stable(lambda: self.chrome(CHROME_SIZE)[5], ready=lambda v: v == "maximized", hold=0,
                                                 timeout=surfaces.SIZEMODE_TIMEOUT)
        step = dict(self.record(), settled=settled, sizemode_settled=bool(sizemode_settled))
        step["content"] = dict(step["content"], early=json.loads(self.content(surfaces.EARLY)))
        return step

    # ----- round 5: fullscreen, popups, iframes (the scripts and the points are in surfaces.py)

    def surface(self, names: Sequence[str], run: Callable[[], Sequence[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
        """{name: step} from `run()`, which returns the steps in the order of `names`. A step this browser did not allow
        (StepNotPossible, or a command Marionette answered with an error) is `{"not_possible": reason}` in each of `names`, after
        putting the window back; a closed connection is not that: it ends the launch."""
        try:
            return dict(zip(names, run()))
        except marionette.ConnectionClosed:
            raise
        except (surfaces.StepNotPossible, marionette.MarionetteError) as exc:
            self.leave_surfaces()
            return {name: self.not_possible(exc) for name in names}

    def foreground_facts(self, hwnd: Any) -> Dict[str, Any]:
        return foreground_facts(hwnd)

    def point_facts(self, point: Tuple[int, int], hwnd: Any) -> Dict[str, Any]:
        return point_facts(point, hwnd)

    def cursor_facts(self) -> List[int]:
        return cursor_facts()

    def gui_thread_facts(self, hwnd: Any) -> Dict[str, Any]:
        return gui_thread_facts(hwnd)

    def buttons_facts(self) -> Dict[str, Any]:
        return buttons_facts()

    def parent_input_install(self) -> Any:
        """Install the chrome-level input counter once (it does nothing when it is there); a failure is recorded as a string."""
        return part(lambda: self.chrome_read(surfaces.PARENT_INPUT_INSTALL))

    def parent_input_reset(self) -> Any:
        """Forget what the chrome-level counter has seen (the start of a case)."""
        return part(lambda: self.chrome_read(surfaces.PARENT_INPUT_RESET))

    def evidence(self, point: Optional[Sequence[int]] = None, frame: bool = False) -> Dict[str, Any]:
        """What Windows, the chrome and the page say right when a real click opened nothing, for the `not_possible` record: `foreground`
        (the window that has the foreground: handle, class, root, root owner, and whether each is the browser window), `at_point` (the
        window under the click point), `chrome_popups` (every menupopup and panel that is not closed, and what the focus manager says),
        `page_events` (the page's focus, active element and recorded events; with `frame` the events of the frame of another site too) and
        `cursor`, and four reads that tell a state stuck inside Firefox from the system's: `gui_thread` (GetGUIThreadInfo of the browser's
        thread: active, focus, capture, menu-owner and move-size windows, the flags raw and decoded), `buttons` (GetAsyncKeyState of the
        three buttons and SM_SWAPBUTTON), `drag` (the drag service's current session, from the chrome) and `parent_input` (what the chrome
        window's own capture listeners counted since the case began). Each part is read on its own: one that fails is a string and the
        others stay."""
        browser = part(self.hwnd)
        browser = None if isinstance(browser, str) else browser
        page = part(lambda: json.loads(self.content(surfaces.EVIDENCE_PAGE)))
        if frame and isinstance(page, dict):
            page["frame"] = part(lambda: self.rollup_frame_ask("record"))
        return {"foreground": part(lambda: self.foreground_facts(browser)),
                "at_point": part(lambda: self.point_facts(point, browser)) if point is not None else "no point",
                "chrome_popups": part(lambda: self.chrome_read(surfaces.EVIDENCE_CHROME)),
                "page_events": page, "cursor": part(self.cursor_facts),
                "gui_thread": part(lambda: self.gui_thread_facts(browser)), "buttons": part(self.buttons_facts),
                "drag": part(lambda: self.chrome_read(surfaces.EVIDENCE_DRAG)),
                "parent_input": part(lambda: self.chrome_read(surfaces.PARENT_INPUT_READ))}

    @staticmethod
    def not_possible(exc: Exception) -> Dict[str, Any]:
        """The record of a step, a case or a variant this browser did not allow: its reason, and the evidence when the failure carries it."""
        if not isinstance(exc, surfaces.StepNotPossible):
            return {"not_possible": f"marionette: {exc}"[:300]}
        record: Dict[str, Any] = {"not_possible": str(exc)}
        if exc.evidence is not None:
            record["evidence"] = exc.evidence
        return record

    def leave_surfaces(self) -> None:
        """Best effort after a failed step: leave fullscreen, close a popup, remove the iframes."""
        for script, context in ((surfaces.EXIT_FULLSCREEN, "content"), (surfaces.WINDOW_FULLSCREEN_OFF, "chrome"),
                                (surfaces.POPUP_CLOSE, "content"), (surfaces.REMOVE_FRAMES, "content"),
                                (surfaces.REMOVE_TRANSFORMED, "content")):
            try:
                self.client.execute_script(script, context=context)
            except Exception:  # noqa: BLE001 - cleanup only; the next step says what is wrong
                pass

    def fullscreen_read(self) -> Any:
        return [self.chrome(surfaces.FULLSCREEN_CHROME), self.content(surfaces.FULLSCREEN_CONTENT)]

    def fullscreen_facts(self) -> Dict[str, Any]:
        chrome, content = self.fullscreen_read()
        return {"window_fullScreen": chrome[0], "windowState": chrome[1], "document_fullscreen": content[0]}

    def element_fullscreen(self) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """(entered, left): a REAL click (SendInput) on #fs, whose handler calls document.documentElement.requestFullscreen();
        the full record in fullscreen; document.exitFullscreen(); the full record once it has settled."""
        rect = self.content(surfaces.ELEMENT_RECT, ["fs"])
        chrome = self.chrome(CHROME_STATE)
        hwnd = self.hwnd()
        native = self.native(hwnd)
        self.foreground(hwnd)
        clicked = self.click(surfaces.region_points(chrome, native, rect, surfaces.CLICK_FRACTION)[0])
        last, settled = wait_stable(self.fullscreen_read, ready=lambda v: v[1][0] is True, timeout=surfaces.FULLSCREEN_TIMEOUT)
        if not (last and last[1][0] is True):
            error = self.content(surfaces.FULLSCREEN_ERROR)
            raise surfaces.StepNotPossible("document.fullscreenElement stayed null after a real click on the button"
                                           + (f" (requestFullscreen rejected: {error})" if error else ""))
        entered = dict(self.record(), settled=settled, click=clicked, fullscreen=self.fullscreen_facts())
        self.content(surfaces.EXIT_FULLSCREEN)
        forced = False
        _, settled = wait_stable(self.fullscreen_read, ready=lambda v: v[1][0] is False and v[0][0] is False,
                                 timeout=surfaces.FULLSCREEN_TIMEOUT)
        if not settled:  # still fullscreen: force the window out so the next step starts from the same state
            forced = True
            self.chrome(surfaces.WINDOW_FULLSCREEN_OFF)
            _, settled = wait_stable(self.fullscreen_read, ready=lambda v: v[1][0] is False and v[0][0] is False,
                                     timeout=surfaces.FULLSCREEN_TIMEOUT)
        left = dict(self.record(), settled=settled, forced_exit=forced, fullscreen=self.fullscreen_facts())
        return entered, left

    def window_fullscreen(self) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """(entered, left): F11-style fullscreen of the window, `window.fullScreen = true` and then false from the chrome, the
        full record after each."""
        self.chrome(surfaces.WINDOW_FULLSCREEN_ON)
        last, settled = wait_stable(self.fullscreen_read, ready=lambda v: v[0][0] is True, timeout=surfaces.FULLSCREEN_TIMEOUT)
        if not (last and last[0][0] is True):
            raise surfaces.StepNotPossible("window.fullScreen stayed false after setting it")
        entered = dict(self.record(), settled=settled, fullscreen=self.fullscreen_facts())
        self.chrome(surfaces.WINDOW_FULLSCREEN_OFF)
        _, settled = wait_stable(self.fullscreen_read, ready=lambda v: v[0][0] is False, timeout=surfaces.FULLSCREEN_TIMEOUT)
        return entered, dict(self.record(), settled=settled, fullscreen=self.fullscreen_facts())

    def fullscreen(self) -> Dict[str, Dict[str, Any]]:
        """The four fullscreen steps of the maximized window: fullscreen_max_in/out by a real click, f11_max_in/out by
        window.fullScreen."""
        steps = self.surface(("fullscreen_max_in", "fullscreen_max_out"), self.element_fullscreen)
        steps.update(self.surface(("f11_max_in", "f11_max_out"), self.window_fullscreen))
        return steps

    def new_windows(self, before: set) -> List[int]:
        return sorted(set(self.windows()) - before)

    def open_by_click(self, features: str) -> Tuple[set, Dict[str, Any]]:
        """What opens a popup of the main page: the windows there are now, window.open's url and features stored for #open's handler, a
        REAL click on #open. Returns (the windows before the click, what the click did)."""
        if "popup" not in self.urls:
            raise surfaces.StepNotPossible("no popup page was served")
        before = set(self.windows())
        self.content(surfaces.SET_POPUP, [self.urls["popup"], features])
        rect = self.content(surfaces.ELEMENT_RECT, ["open"])
        chrome = self.chrome(CHROME_STATE)
        hwnd = self.hwnd()
        main_native = self.native(hwnd)
        self.foreground(hwnd)
        return before, self.click(surfaces.region_points(chrome, main_native, rect, surfaces.CLICK_FRACTION)[0])

    def popup(self, features: str) -> Dict[str, Any]:
        """A popup from the main page: a REAL click on #open, whose handler calls window.open(url, '_blank', features). Its
        page records its full content record (inner, outer, screenX/Y, mozInnerScreen, probe) after real mouse moves over its
        content, and what it read in its first moments (`content.early`, surface.html's first inline script); Windows' rects of
        the popup window are recorded; the popup is closed."""
        before, clicked = self.open_by_click(features)
        opened, _ = wait_stable(lambda: self.new_windows(before), ready=bool, hold=0.5, timeout=surfaces.POPUP_TIMEOUT)
        if not opened:
            raise surfaces.StepNotPossible("no popup window opened after a real click on the button")
        loaded, _ = wait_stable(lambda: self.content(surfaces.POPUP_READY), ready=bool, hold=0, timeout=surfaces.POPUP_TIMEOUT)
        if not loaded:
            raise surfaces.StepNotPossible("the popup window opened but its page did not load")
        _, settled = wait_stable(lambda: self.content(surfaces.POPUP_SIZE))
        popup_hwnd = opened[0]
        native = self.native(popup_hwnd)
        self.foreground(popup_hwnd)
        self.content(surfaces.POPUP_RESET)
        moves = self.move(surfaces.client_points(native)) if "client_rect" in native else []
        time.sleep(0.3)
        content = json.loads(self.content(surfaces.POPUP_STATE))
        content["early"] = json.loads(self.content(surfaces.POPUP_EARLY))
        step = {"features": features, "windows_opened": len(opened), "native": native, "input": moves, "settled": settled,
                "click": clicked, "content": content}
        self.content(surfaces.POPUP_CLOSE)
        _, closed = wait_stable(lambda: self.new_windows(before), ready=lambda v: not v, hold=0.3, timeout=surfaces.POPUP_TIMEOUT)
        step["closed"] = closed
        return step

    def popup_second(self) -> Dict[str, Any]:
        """Two popups from the main page, the second while the first stays open. A REAL click on #open opens p1 (window.open with
        the target name p1 and width and height, no left or top); p1's screenX/Y and its window's rect are read and it stays open;
        a second REAL click on #open opens p2 the same way. p2 records what `popup` records (its content record after real mouse
        moves over it, its window's rects, what it read in its first moments). Where Windows puts p2 against p1 is what is recorded,
        not assumed: Firefox staggers a new window when another window is within round(4 * scale) device px of its position. Both
        are closed."""
        if "popup" not in self.urls:
            raise surfaces.StepNotPossible("no popup page was served")
        before = set(self.windows())
        names = surfaces.SECOND_POPUP_NAMES
        chrome = self.chrome(CHROME_STATE)
        hwnd = self.hwnd()
        main_native = self.native(hwnd)
        point = surfaces.region_points(chrome, main_native, self.content(surfaces.ELEMENT_RECT, ["open"]),
                                       surfaces.CLICK_FRACTION)[0]
        try:
            self.content(surfaces.SET_POPUP, [self.urls["popup"], surfaces.SECOND_POPUP_FEATURES, names[0]])
            self.foreground(hwnd)
            first_click = self.click(point)
            opened, _ = wait_stable(lambda: self.new_windows(before), ready=bool, hold=0.5, timeout=surfaces.POPUP_TIMEOUT)
            if not opened:
                raise surfaces.StepNotPossible("no first popup window opened after a real click on the button")
            loaded, _ = wait_stable(lambda: self.content(surfaces.POPUP_READY), ready=bool, hold=0, timeout=surfaces.POPUP_TIMEOUT)
            if not loaded:
                raise surfaces.StepNotPossible("the first popup window opened but its page did not load")
            first_size, first_settled = wait_stable(lambda: self.content(surfaces.POPUP_SIZE))
            first_screen = first_size[4:6]
            first = {"name": names[0], "features": surfaces.SECOND_POPUP_FEATURES, "click": first_click, "settled": first_settled,
                     "windows_opened": len(opened), "screenX": first_screen[0], "screenY": first_screen[1],
                     "native": self.native(opened[0])}
            self.content(surfaces.KEEP_POPUP)
            self.content(surfaces.SET_POPUP, [self.urls["popup"], surfaces.SECOND_POPUP_FEATURES, names[1]])
            self.foreground(hwnd)
            second_click = self.click(point)
            both, _ = wait_stable(lambda: self.new_windows(before), ready=lambda v: len(v) >= 2, hold=0.5,
                                  timeout=surfaces.POPUP_TIMEOUT)
            fresh = [h for h in both if h not in opened]
            if len(fresh) != 1:
                raise surfaces.StepNotPossible("no second popup window opened after a real click on the button")
            loaded, _ = wait_stable(lambda: self.content(surfaces.POPUP_READY), ready=bool, hold=0, timeout=surfaces.POPUP_TIMEOUT)
            if not loaded:
                raise surfaces.StepNotPossible("the second popup window opened but its page did not load")
            _, settled = wait_stable(lambda: self.content(surfaces.POPUP_SIZE))
            native = self.native(fresh[0])
            self.foreground(fresh[0])
            self.content(surfaces.POPUP_RESET)
            moves = self.move(surfaces.client_points(native)) if "client_rect" in native else []
            time.sleep(0.3)
            content = json.loads(self.content(surfaces.POPUP_STATE))
            content["early"] = json.loads(self.content(surfaces.POPUP_EARLY))
            step = {"features": surfaces.SECOND_POPUP_FEATURES, "name": names[1], "first": first, "windows_opened": len(fresh),
                    "native": native, "input": moves, "settled": settled, "click": second_click, "content": content}
        finally:
            for script in (surfaces.POPUP_CLOSE, surfaces.KEPT_CLOSE):
                try:
                    self.content(script)
                except Exception:  # noqa: BLE001 - cleanup only; the closed reading below says what is left
                    pass
        _, closed = wait_stable(lambda: self.new_windows(before), ready=lambda v: not v, hold=0.3, timeout=surfaces.POPUP_TIMEOUT)
        step["closed"] = closed
        return step

    def popup_move_resize(self) -> Dict[str, Any]:
        """A popup opened by a REAL click on #open (window.open with the target name pm and width and height, no left or top). Its
        window is resized and moved by calls on it, in order: resizeBy(0, 0), moveBy(10, 10), moveTo(99999, 0). The popup's sizes,
        screenX/Y, screen.availLeft and availWidth and its window's native rect are read once the page has settled, before the first
        call (`initial`) and after each (`resized`, `moved`, `moved_to`). The popup is closed. Printed, not judged (round 9)."""
        if "popup" not in self.urls:
            raise surfaces.StepNotPossible("no popup page was served")
        before = set(self.windows())
        self.content(surfaces.SET_POPUP, [self.urls["popup"], surfaces.MOVE_POPUP_FEATURES, surfaces.MOVE_POPUP_NAME])
        rect = self.content(surfaces.ELEMENT_RECT, ["open"])
        chrome = self.chrome(CHROME_STATE)
        hwnd = self.hwnd()
        main_native = self.native(hwnd)
        self.foreground(hwnd)
        clicked = self.click(surfaces.region_points(chrome, main_native, rect, surfaces.CLICK_FRACTION)[0])
        moments: Dict[str, Any] = {}
        opened: List[int] = []
        try:
            opened, _ = wait_stable(lambda: self.new_windows(before), ready=bool, hold=0.5, timeout=surfaces.POPUP_TIMEOUT)
            if not opened:
                raise surfaces.StepNotPossible("no popup window opened after a real click on the button")
            loaded, _ = wait_stable(lambda: self.content(surfaces.POPUP_READY), ready=bool, hold=0, timeout=surfaces.POPUP_TIMEOUT)
            if not loaded:
                raise surfaces.StepNotPossible("the popup window opened but its page did not load")
            for label, call in surfaces.MOVE_MOMENTS:
                if call is not None:
                    self.content(call)
                last, settled = wait_stable(lambda: self.content(surfaces.POPUP_MOVE_STATE), timeout=surfaces.POPUP_TIMEOUT)
                moments[label] = dict(last, settled=settled, native=self.native(opened[0]))
        finally:
            try:
                self.content(surfaces.POPUP_CLOSE)
            except Exception:  # noqa: BLE001 - cleanup only; the closed reading below says what is left
                pass
        _, closed = wait_stable(lambda: self.new_windows(before), ready=lambda v: not v, hold=0.3, timeout=surfaces.POPUP_TIMEOUT)
        return {"features": surfaces.MOVE_POPUP_FEATURES, "name": surfaces.MOVE_POPUP_NAME, "windows_opened": len(opened),
                "click": clicked, "moments": moments, "closed": closed}

    def zoom(self) -> Dict[str, Any]:
        """The page zoom of the maximized main window by REAL keys (round 9). The scale is the devicePixelRatio before any key;
        each moment of surfaces.ZOOM_MOMENTS sends its chords (Ctrl+= ; Ctrl+0 then Ctrl+- ; Ctrl+0) and waits until the page's
        devicePixelRatio is scale x zoom. Reached: the page's record, the window's rects and client origin, and the keys. Not
        reached (the devicePixelRatio stayed where it was): `{"not_possible": reason}` for that moment only."""
        hwnd = self.hwnd()
        self.foreground(hwnd)
        scale = self.content(surfaces.ZOOM_STATE)["devicePixelRatio"]
        moments = {}
        for label, zoom, chords in surfaces.ZOOM_MOMENTS:
            self.foreground(hwnd)
            sent = {name: press(keys) for name, keys in chords}
            expected = scale * zoom
            reached = lambda v: abs(v["devicePixelRatio"] - expected) < surfaces.ZOOM_TOLERANCE  # noqa: E731
            last, settled = wait_stable(lambda: self.content(surfaces.ZOOM_STATE), ready=reached, timeout=surfaces.ZOOM_TIMEOUT)
            keys = [name for name, _ in chords]
            if not (last and reached(last)):
                got = last["devicePixelRatio"] if last else None
                moments[label] = {"not_possible": f"devicePixelRatio is {got} after {' then '.join(keys)} (sent {sent}), not scale {scale:g} "
                                                  f"x zoom {zoom:g} = {expected:g}: the page zoom did not change"}
                continue
            moments[label] = dict(last, zoom=zoom, keys=keys, sent=sent, settled=settled, native=self.native(hwnd))
        return {"scale": scale, "moments": moments}

    def drag_events(self, document: str) -> List[Dict[str, Any]]:
        """The events the top document heard, or (`frame`) the events the frame of another site answers with by postMessage; [] when
        the frame did not answer."""
        if document == "top":
            return json.loads(self.content(surfaces.DRAG_TOP_EVENTS))
        self.content(surfaces.DRAG_ASK_FRAME)
        got, _ = wait_stable(lambda: self.content(surfaces.DRAG_FRAME_EVENTS), ready=lambda v: v != "null", hold=0,
                             timeout=surfaces.DRAG_DROP_TIMEOUT)
        return [] if got in (None, "null") else json.loads(got)

    def drag_once(self, kind: str, hwnd: int) -> Dict[str, Any]:
        """One REAL drag (SendInput: the real cursor and the real left button) on a fresh load of drag.html: the mouse goes down on the
        dragged box and moves in surfaces.DRAG_STEPS moves, with a real pause after each, to the middle of the drop target (`frame`: in
        the frame of another site; `top`: the drop box of the top document), holds there and goes up. The chrome reads fission and the
        process of the top document and of the frame before the drag and after it. Both documents' events are kept whole (`raw`) and as
        drag_record.summary; Esc is sent if dragend is not heard after the button is up (and the record says so)."""
        self.navigate(self.urls["drag"])
        ready, _ = wait_stable(lambda: self.content(surfaces.DRAG_READY), ready=bool, hold=0, timeout=surfaces.DRAG_LOAD_TIMEOUT)
        if not ready:
            raise surfaces.StepNotPossible("the drag page or its frame of another site did not load")
        self.client.execute_async_script(TWO_FRAMES, context="content")
        rects = self.content(surfaces.DRAG_RECTS)
        if (rects["frame"]["x"], rects["frame"]["y"]) != surfaces.DRAG_FRAME_AT:
            raise surfaces.StepNotPossible(f"the frame is at {[rects['frame']['x'], rects['frame']['y']]} in the top document, "
                                           f"not at {list(surfaces.DRAG_FRAME_AT)}")
        chrome = self.chrome_read(CHROME_STATE)
        points = surfaces.drag_points(chrome, self.native(hwnd), rects)
        before = self.chrome_read(surfaces.DRAG_PROCESSES)
        self.foreground(hwnd)
        moved = self.drag_mouse(points["source"], points[kind])
        heard, _ = wait_stable(lambda: drag_record.heard(self.drag_events("top")), hold=0.5, timeout=surfaces.DRAG_END_TIMEOUT,
                               ready=lambda t: "dragend" in t or "dragstart" not in t)
        escape = None
        if "dragstart" in heard and "dragend" not in heard:  # the OS drag loop is still running: cancel it
            escape = press((surfaces.VK_ESCAPE,))
            heard, _ = wait_stable(lambda: drag_record.heard(self.drag_events("top")), hold=0.5, timeout=surfaces.DRAG_END_TIMEOUT,
                                   ready=lambda t: "dragend" in t)
        if "dragstart" in heard:  # a drop is heard where the drag ended (stock may drop nothing: the record then says so)
            wait_stable(lambda: drag_record.heard(self.drag_events("frame" if kind == "frame" else "top")), hold=0,
                        timeout=surfaces.DRAG_DROP_TIMEOUT, ready=lambda t: "drop" in t)
        raw = {"top": self.drag_events("top"), "frame": self.drag_events("frame")}
        summary = drag_record.summary(raw["top"], raw["frame"])
        ends = [e for e in raw["top"] if e["type"] == "dragend"]
        return {"kind": kind, "points": {name: list(p) for name, p in points.items()}, "rects": rects, "mouse": moved, "escape_sent": escape,
                "processes": before, "processes_after": self.chrome_read(surfaces.DRAG_PROCESSES),
                "out_of_process": drag_record.out_of_process(before),
                "heard": {name: drag_record.heard(events) for name, events in raw.items()},
                "dragend": {"client": [ends[-1]["cx"], ends[-1]["cy"]], "screen": [ends[-1]["sx"], ends[-1]["sy"]]} if ends else None,
                "summary": summary, "raw": raw}

    def drag(self) -> Dict[str, Any]:
        """A real drag with the OS mouse (the `drag` step) from a draggable box of the top document, twice, each on a fresh load of the
        page: into a target in a frame of another site (retail puts it out of process: `processes` has both remote types), and into a
        drop box of the top document. Printed and compared a with b, never judged."""
        if "drag" not in self.urls:
            raise surfaces.StepNotPossible("no drag page was served")
        hwnd = self.hwnd()
        self.foreground(hwnd)
        scale = self.chrome_read(CHROME_STATE)["devicePixelRatio"]
        drops = {kind: self.drag_once(kind, hwnd) for kind in surfaces.DRAG_DROPS}
        return {"scale": scale, "native": self.native(hwnd), "drops": drops}

    # ----- the `rollup` step: what retail does with a press or a wheel while a popup is open

    def popup_states(self) -> Dict[str, Any]:
        return self.chrome_read(surfaces.POPUP_STATES)

    def rollup_moment(self, began: float, delay: float = surfaces.ROLLUP_READ_DELAY) -> Dict[str, Any]:
        """The popups' states `delay` seconds from now, stamped with the milliseconds since `began` (the read itself takes a few more)."""
        time.sleep(delay)
        states = self.popup_states()
        return dict(states, t_ms=round((time.monotonic() - began) * 1000))

    def rollup_open(self, popup: str) -> bool:
        """Wait for a popup of rollup_record.POPUPS to be open (its state `open`), then let it settle."""
        last, _ = wait_stable(lambda: self.popup_states().get(popup) == "open", ready=bool, hold=0, timeout=surfaces.ROLLUP_OPEN_TIMEOUT)
        if last:
            time.sleep(surfaces.ROLLUP_SETTLE)
        return bool(last)

    def rollup_page(self, hwnd: int) -> Dict[str, Any]:
        """A fresh load of rollup.html and what the case needs of it: the chrome and window readings, the CSS rectangles of #s, #i and
        #box and the screen points (surfaces.rollup_points)."""
        self.navigate(self.urls["rollup"])
        ready, _ = wait_stable(lambda: self.content(surfaces.ROLLUP_READY), ready=bool, hold=0, timeout=surfaces.ROLLUP_LOAD_TIMEOUT)
        if not ready:
            raise surfaces.StepNotPossible("the rollup page did not load")
        self.client.execute_async_script(TWO_FRAMES, context="content")
        chrome, native = self.chrome_read(CHROME_STATE), self.native(hwnd)
        rects = {name: self.content(surfaces.ELEMENT_RECT, [name]) for name in ("s", "i", "box")}
        self.foreground(hwnd)
        return {"chrome": chrome, "native": native, "rects": rects, "points": surfaces.rollup_points(chrome, native, rects)}

    def rollup_open_select(self, points: Dict[str, Any], frame: bool = False) -> Dict[str, Any]:
        """Open the select with a real click on its anchor's centre; not possible when its dropdown does not open (with the evidence, and
        with `frame`, the events of the frame of another site too)."""
        clicked = self.click(tuple(points["anchor"]["center"]))
        if not self.rollup_open("select"):
            raise surfaces.StepNotPossible(f"the select did not open after a real click on its anchor (states {self.popup_states()})",
                                           self.evidence(points["anchor"]["center"], frame))
        return {"by": "click", "clicked": clicked, "states": self.popup_states()}

    def rollup_open_datalist(self, points: Dict[str, Any], typed: bool) -> Dict[str, Any]:
        """Open the datalist: a real click on the input (it focuses it), and, when `typed` or the click did not open the list, one real
        letter typed. `by` says which opened it (`click`, or `typed`); not possible when it did not open."""
        clicked = self.click(tuple(points["input"]))
        opened = self.rollup_open("autocomplete")
        sent = None
        if typed or not opened:
            sent = self.type_letter()
            opened = self.rollup_open("autocomplete")
        if not opened:
            raise surfaces.StepNotPossible(f"the datalist did not open by a click on the input and a typed letter (states {self.popup_states()})",
                                           self.evidence(points["input"]))
        return {"by": "typed" if sent else "click", "clicked": clicked, "typed": sent, "states": self.popup_states()}

    def rollup_open_context(self, points: Dict[str, Any]) -> Dict[str, Any]:
        """Open the page context menu with a real right click on the plain box."""
        moved = self.move([tuple(points["box"])])[0]
        sent = [self.button(flag) for flag in BUTTON_FLAGS["right"]]
        if not self.rollup_open("context"):
            raise surfaces.StepNotPossible(f"the context menu did not open after a real right click (states {self.popup_states()})",
                                           self.evidence(points["box"]))
        return {"by": "right click", "clicked": dict(moved, buttons_sent=sent), "states": self.popup_states()}

    def rollup_press(self, point: Tuple[int, int], button: str = "left", presses: int = 1) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """`presses` real presses and releases of `button` at `point` (the mouse moves there first; the second press follows the first
        release by the reads between them, well inside the double-click time). The popups are read 50 ms after each press (`press`,
        `press_2`) and each release (`release`, `release_2`) and a second after the last one (`reopen`). The button goes up even when a
        read raised. Returns (what SendInput took, the states by moment)."""
        down, up = BUTTON_FLAGS[button]
        mouse: Dict[str, Any] = {"move": self.move([point])[0], "button": button, "sent": []}
        states: Dict[str, Any] = {}
        began = time.monotonic()
        for n in range(presses):
            suffix = "" if n == 0 else f"_{n + 1}"
            mouse["sent"].append(self.button(down))
            try:
                states["press" + suffix] = self.rollup_moment(began)
            finally:
                mouse["sent"].append(self.button(up))
            states["release" + suffix] = self.rollup_moment(began)
        states["reopen"] = self.rollup_moment(began, surfaces.ROLLUP_REOPEN_DELAY)
        mouse["seconds"] = round(time.monotonic() - began, 3)
        return mouse, states

    def rollup_wheel(self, point: Tuple[int, int]) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        """One real wheel notch down at `point`. The popups are read 50 ms after it (`wheel`) and a second after it (`reopen`), and the
        page's scrollY before, at the first reading and at the second. Returns (what SendInput took, the states by moment, the scrollY)."""
        before = json.loads(self.content(surfaces.ROLLUP_STATE))["scrollY"]
        began = time.monotonic()
        mouse = self.wheel(point)
        states = {"wheel": self.rollup_moment(began)}
        after_50 = json.loads(self.content(surfaces.ROLLUP_STATE))["scrollY"]
        states["reopen"] = self.rollup_moment(began, surfaces.ROLLUP_REOPEN_DELAY)
        after_1s = json.loads(self.content(surfaces.ROLLUP_STATE))["scrollY"]
        return mouse, states, {"before": before, "after_50ms": after_50, "after_1s": after_1s}

    def rollup_case(self, name: str, hwnd: int) -> Dict[str, Any]:
        """One case of the step on a fresh load of rollup.html: open the popup the case needs by a real click, clear the page's events,
        do what the case does with the real mouse (a press, a double click, a right press or a wheel), read the popups 50 ms after each
        event and a second after the last. Returns the case's record; a StepNotPossible raised is that case alone."""
        if name in rollup_record.FRAME_CASES:
            return self.rollup_cross_case(name, hwnd)
        page = self.rollup_page(hwnd)
        points = page["points"]
        anchor = points["anchor"]
        scroll, button, count, watch = None, "left", 1, "select"
        if name.startswith("a_"):
            opened = self.rollup_open_select(points)
            target = {"a_center": anchor["center"], "a_edge_in": anchor["edge_in"], "a_edge_out": anchor["edge_out"],
                      "a_right": anchor["center"], "a_dbl": anchor["center"], "a_outside": points["box"]}[name]
            button, count = ("right" if name == "a_right" else "left"), (2 if name == "a_dbl" else 1)
        elif name.startswith("b_"):
            opened, watch = self.rollup_open_datalist(points, typed=name == "b_toggle"), "autocomplete"
            target = points["input"]
        elif name == "c_ctx":
            opened, watch = self.rollup_open_context(points), "context"
            target = points["page"]
        elif name in ("c_page", "c_anchor"):
            opened = self.rollup_open_select(points)
            target = points["page"] if name == "c_page" else anchor["center"]
        else:  # d_item: the second item of the open dropdown
            opened = self.rollup_open_select(points)
            info = self.chrome_read(surfaces.SELECT_POPUP)
            target, unit = surfaces.popup_item_point(info or {}, page["chrome"]["devicePixelRatio"], anchor["rect"])
            opened["item"] = {"popup": info, "unit": unit}
        self.content(surfaces.ROLLUP_RESET)
        before = json.loads(self.content(surfaces.ROLLUP_STATE))
        if name.startswith("c_"):
            mouse, states, scroll = self.rollup_wheel(tuple(target))
        else:
            mouse, states = self.rollup_press(tuple(target), button, count)
        after = json.loads(self.content(surfaces.ROLLUP_STATE))
        events = json.loads(self.content(surfaces.ROLLUP_EVENTS))
        return {"points": {"target": list(target), "anchor": anchor, "input": list(points["input"]), "box": list(points["box"]),
                           "page": list(points["page"])},
                "rects": page["rects"], "open": opened, "mouse": mouse, "states": states, "page_before": before, "page_after": after,
                "events": events, "summary": rollup_record.summary(events, states, watch, before["now"], scroll, before, after)}

    def rollup(self) -> Dict[str, Any]:
        """The `rollup` step: what retail does with each press or wheel event while a popup is open (the eleven cases of
        rollup_record.PAGE_CASES, each on a fresh load of rollup.html, then the five of rollup_record.FRAME_CASES, the select in a frame of
        another site), printed and compared a with b, never judged. A case this browser did
        not allow is `{"not_possible": reason}` and the others still run."""
        if "rollup" not in self.urls:
            raise surfaces.StepNotPossible("no rollup page was served")
        hwnd = self.hwnd()
        self.foreground(hwnd)
        chrome = self.chrome_read(CHROME_STATE)
        animation = dict(guarded(client_area_animation), prefers_reduced_motion=self.content(surfaces.REDUCED_MOTION))
        cases: Dict[str, Any] = {}
        self.parent_input_install()
        for name in rollup_record.CASES:
            try:
                self.parent_input_reset()
                cases[name] = self.rollup_case(name, hwnd)
            except marionette.ConnectionClosed:
                raise
            except (surfaces.StepNotPossible, marionette.MarionetteError) as exc:
                cases[name] = self.not_possible(exc)
        return {"scale": chrome["devicePixelRatio"], "native": self.native(hwnd), "animation": animation, "cases": cases}

    # ----- the `rollup` step with the select in a frame of another site (the cases of rollup_record.FRAME_CASES)

    def rollup_frame_ask(self, cmd: str) -> Dict[str, Any]:
        """Ask the frame of another site (by postMessage through the top page) to `reset` its events or to `record` (its events and its
        state), and its answer. Not possible when it does not answer."""
        self.content(surfaces.ROLLUP_ASK_FRAME, [cmd])
        got, _ = wait_stable(lambda: self.content(surfaces.ROLLUP_FRAME_REPLY), ready=lambda v: v not in (None, "null"), hold=0,
                             timeout=surfaces.ROLLUP_FRAME_TIMEOUT, poll=surfaces.ROLLUP_FRAME_POLL)
        if got in (None, "null"):
            raise surfaces.StepNotPossible(f"the frame of another site did not answer {cmd!r}")
        return json.loads(got)

    def rollup_cross_page(self, hwnd: int) -> Dict[str, Any]:
        """A fresh load of rollup_cross.html (the frame of another site in it) and what a case needs of it: the chrome and window readings,
        the rectangles of the frame and of the plain box, the screen points (surfaces.rollup_cross_points) and the chrome's reading of the
        process of the top document and of the frame (before any input)."""
        self.navigate(self.urls["rollup_cross"])
        ready, _ = wait_stable(lambda: self.content(surfaces.ROLLUP_CROSS_READY), ready=bool, hold=0, timeout=surfaces.ROLLUP_LOAD_TIMEOUT)
        if not ready:
            raise surfaces.StepNotPossible("the cross-site rollup page or its frame did not load")
        self.client.execute_async_script(TWO_FRAMES, context="content")
        rects = self.content(surfaces.ROLLUP_CROSS_RECTS)
        if (rects["frame"]["x"], rects["frame"]["y"]) != surfaces.ROLLUP_CROSS_FRAME_AT:
            raise surfaces.StepNotPossible(f"the frame is at {[rects['frame']['x'], rects['frame']['y']]} in the top document, "
                                           f"not at {list(surfaces.ROLLUP_CROSS_FRAME_AT)}")
        chrome, native = self.chrome_read(CHROME_STATE), self.native(hwnd)
        processes = self.chrome_read(surfaces.DRAG_PROCESSES)
        self.foreground(hwnd)
        return {"chrome": chrome, "native": native, "rects": rects, "processes": processes,
                "points": surfaces.rollup_cross_points(chrome, native, rects)}

    def rollup_cross_case(self, name: str, hwnd: int) -> Dict[str, Any]:
        """One case with the select in a frame of another site, on a fresh load of rollup_cross.html: open the select's dropdown by a real
        click on its anchor (in the frame), clear the events of both documents, do what the case does with the real mouse (a press and
        release on the anchor's centre, on a point of the top document outside the frame, a right press and release on the anchor, a double
        click on it, or a press and release on the second item of the open dropdown), read the dropdown's state 50 ms after each event and
        a second after the last. The events the frame heard come by postMessage (rollup_frame_ask). Returns the case's record: the top
        document's events (`events`), the frame's (`frame_events`), the states of both documents before and after, and whether the frame
        is out of process."""
        if "rollup_cross" not in self.urls:
            raise surfaces.StepNotPossible("no cross-site rollup page was served")
        page = self.rollup_cross_page(hwnd)
        points = page["points"]
        anchor = points["anchor"]
        opened = self.rollup_open_select(points, frame=True)
        button, count = ("right" if name == "f_right" else "left"), (2 if name == "f_dbl" else 1)
        if name == "f_item":  # the second item of the open dropdown
            info = self.chrome_read(surfaces.SELECT_POPUP)
            target, unit = surfaces.popup_item_point(info or {}, page["chrome"]["devicePixelRatio"], anchor["rect"])
            opened["item"] = {"popup": info, "unit": unit}
        else:
            target = points["outside"] if name == "f_outside" else anchor["center"]
        self.content(surfaces.ROLLUP_RESET)
        self.rollup_frame_ask("reset")
        top_before = json.loads(self.content(surfaces.ROLLUP_STATE))
        frame_before = self.rollup_frame_ask("record")["state"]
        mouse, states = self.rollup_press(tuple(target), button, count)
        top_after = json.loads(self.content(surfaces.ROLLUP_STATE))
        top_events = json.loads(self.content(surfaces.ROLLUP_EVENTS))
        frame = self.rollup_frame_ask("record")
        return {"points": {"target": list(target), "anchor": anchor, "outside": list(points["outside"])}, "rects": page["rects"],
                "open": opened, "mouse": mouse, "states": states, "page_before": top_before, "page_after": top_after, "events": top_events,
                "frame_before": frame_before, "frame_after": frame["state"], "frame_events": frame["events"],
                "processes": page["processes"], "out_of_process": drag_record.out_of_process(page["processes"]),
                "summary": rollup_record.frame_summary(top_events, frame["events"], states, "select", top_before, top_after,
                                                       frame_before, frame["state"])}

    # ----- the `popup_sizes` step: window.open with each of nine features, from the main page

    def popup_sizes_variant(self, features: str, reads: Optional[Tuple[str, str, Sequence[str]]] = None) -> Dict[str, Any]:
        """One popup of the step: a REAL click on #open opens it with window.open(url, '_blank', features). The page reports load (the first
        poll that finds POPUP_READY; the poll is surfaces.POPUP_SIZES_POLL) and the popup's `early` reads (surface.html's first script) are
        taken; its innerWidth, innerHeight, outerWidth, outerHeight, screenX and screenY are read surfaces.POPUP_SIZES_DELAY seconds after that
        poll (`at_1s`, with the popup's own clock: `since_load_ms` is its clock less the clock of its `load` moment) and again once they
        have settled (`settled_reading`). For a window, `chrome_at_1s` (the popup's own browser window: windowState, sizemode, sizes, place) and
        `native_at_1s` (Windows' placement and rects of its handle) are read right after the 1.0 s read, and `native` once it has settled. Whether a window or a tab opened is what the windows of the install folder and the main window's
        tabs say (`kind`: `window`, `tab`, `none`); with features "" Firefox opens a tab, and its page is read through window.open's return
        value like a window's. The native window and client rects are read when it is a window. It is closed, and the step waits for it
        to be. `reads` are the scripts of the 1.0 s read (it also answers `now`), of the settled read (a list) and the names of that list's
        values; they are the sizes and the screen position unless the caller asks for more (`popup_fresh`)."""
        now_script, size_script, names = reads or (surfaces.POPUP_SIZES_NOW, surfaces.POPUP_SIZE, surfaces.POPUP_SIZE_NAMES)
        tabs_before = self.chrome_read(surfaces.TAB_COUNT)
        before, clicked = self.open_by_click(features)
        step: Dict[str, Any] = {"features": features, "click": clicked}
        try:
            loaded, _ = wait_stable(lambda: self.content(surfaces.POPUP_READY), ready=bool, hold=0, timeout=surfaces.POPUP_TIMEOUT,
                                    poll=surfaces.POPUP_SIZES_POLL)
            if not loaded:
                raise surfaces.StepNotPossible("nothing opened after a real click on the button, or its page did not load",
                                               self.evidence((clicked or {}).get("asked")))
            began = time.monotonic()
            early = json.loads(self.content(surfaces.POPUP_EARLY))
            time.sleep(max(0.0, surfaces.POPUP_SIZES_DELAY - (time.monotonic() - began)))
            read = self.content(now_script)
            loaded_at = ((early or {}).get("load") or {}).get("now")
            now = read.pop("now", None)
            step["early"] = early
            clocks = isinstance(now, (int, float)) and isinstance(loaded_at, (int, float))
            step["at_1s"] = dict(read, since_load_ms=round(now - loaded_at) if clocks else None)
            tabs = self.chrome_read(surfaces.TAB_COUNT)
            opened = self.new_windows(before)
            if not opened and tabs <= tabs_before:  # neither yet: a window may be a moment behind its page
                opened, _ = wait_stable(lambda: self.new_windows(before), ready=bool, hold=0, timeout=surfaces.POPUP_SIZES_WINDOW_WAIT)
            step["windows_opened"], step["tabs"] = len(opened), {"before": tabs_before, "during": tabs}
            step["kind"] = "window" if opened else ("tab" if tabs > tabs_before else "none")
            # what the popup's window is, at this moment (the 1.0 s read has been taken): the chrome's windowState and sizemode of the popup's
            # own browser window and Windows' placement of its handle (showCmd, rcNormalPosition) next to its rects; null for a tab
            step["chrome_at_1s"] = part(lambda: self.chrome_read(surfaces.popup_chrome_script(self.urls["popup"]))) if opened else None
            step["native_at_1s"] = self.native(opened[0]) if opened else None
            last, settled = wait_stable(lambda: self.content(size_script))
            step["settled_reading"], step["settled"] = dict(zip(names, last or [])), settled
            step["native"] = self.native(opened[0]) if opened else None
        finally:
            try:
                self.content(surfaces.POPUP_CLOSE)
            except Exception:  # noqa: BLE001 - cleanup only; the closed reading below says what is left
                pass
        closed, _ = wait_stable(lambda: [self.new_windows(before), self.content(surfaces.POPUP_CLOSED)],
                                ready=lambda v: not v[0] and v[1] is True, hold=0.3, timeout=surfaces.POPUP_TIMEOUT)
        step["closed"] = bool(closed and not closed[0] and closed[1] is True)
        return step

    def popup_sizes(self) -> Dict[str, Any]:
        """The `popup_sizes` step: the main page (page.html, loaded again here: the steps before it leave the page of the launch) opens a
        popup by a REAL click on #open with each of surfaces.POPUP_SIZES_VARIANTS in turn (window.open's features), and reads it as
        popup_sizes_variant does; each is closed before the next. A variant this browser did not allow is `{"not_possible": reason}` for
        that variant alone. Printed and compared a with b, never judged."""
        if "popup" not in self.urls or "main" not in self.urls:
            raise surfaces.StepNotPossible("no popup page was served")
        self.navigate(self.urls["main"])
        ready, _ = wait_stable(lambda: self.content(PAGE_READY), ready=bool, hold=0, timeout=20)
        if not ready:
            raise surfaces.StepNotPossible("the main page did not load again")
        self.client.execute_async_script(TWO_FRAMES, context="content")
        hwnd = self.hwnd()
        self.foreground(hwnd)
        scale = self.chrome_read(CHROME_STATE)["devicePixelRatio"]
        variants: Dict[str, Any] = {}
        for name, features in surfaces.POPUP_SIZES_VARIANTS:
            try:
                variants[name] = self.popup_sizes_variant(features)
            except marionette.ConnectionClosed:
                raise
            except (surfaces.StepNotPossible, marionette.MarionetteError) as exc:
                self.leave_surfaces()
                variants[name] = dict(self.not_possible(exc), features=features)
                try:  # the next variant opens after this popup is gone
                    wait_stable(lambda: self.content(surfaces.POPUP_CLOSED), ready=bool, hold=0.3, timeout=surfaces.POPUP_TIMEOUT)
                except marionette.MarionetteError:
                    pass
        return {"scale": scale, "native": self.native(hwnd), "variants": variants}

    # ----- the `popup_fresh` step: a popup from a main window that has not been moved, resized or maximized, and after two resizes

    def fresh_main(self, hwnd: int) -> Dict[str, Any]:
        """The main window as it is now: the chrome's reading (state, size mode, sizes, what the profile's xulstore keeps for it), the
        main page's (sizes, screen.availWidth and availHeight, devicePixelRatio, visual viewport) and Windows' rects of the window."""
        return {"chrome": self.chrome_read(surfaces.FRESH_CHROME), "page": self.content(surfaces.FRESH_PAGE), "native": self.native(hwnd)}

    def fresh_popup(self, features: str = surfaces.POPUP_FRESH_FEATURES) -> Dict[str, Any]:
        """The popup of a phase of `popup_fresh`: window.open(url, '_blank', features) by a real click on #open ('width=500,height=400', or
        'popup' alone in phase `fresh_popup_feature`), read as popup_sizes_variant reads it, with the visual viewport in the 1.0 s and the
        settled reads."""
        return self.popup_sizes_variant(features, (surfaces.POPUP_FRESH_NOW, surfaces.POPUP_FRESH_SIZE, surfaces.POPUP_FRESH_NAMES))

    def fresh_resize(self, hwnd: int, wanted: int, height: int) -> Dict[str, Any]:
        """Resize the main window from the chrome (taken out of the maximized state first when it is in it): window.resizeTo(FRESH_WIDTH, H), wait
        FRESH_PERSIST_WAIT for the persistence (debounced by 500 ms) to have fired and read the height the profile stores. H starts at
        `height` and goes up by one until the stored height, in CSS px, is `wanted` modulo 4 (at most FRESH_ATTEMPTS asks); every ask is
        kept in `asks` with what the profile stored after it. Returns {"wanted_mod4", "asks", "reached"}."""
        if self.chrome_read(surfaces.FRESH_CHROME)["maximized"]:
            self.chrome_read(surfaces.FRESH_RESTORE)
            wait_stable(lambda: self.chrome_read(surfaces.FRESH_RESTORED), ready=bool, hold=0, timeout=surfaces.FRESH_RESTORE_TIMEOUT)
        asks: List[Dict[str, Any]] = []
        reached = False
        for n in range(surfaces.FRESH_ATTEMPTS):
            asked = height + n
            self.chrome_read(surfaces.fresh_resize_script(surfaces.FRESH_WIDTH, asked))
            time.sleep(surfaces.FRESH_PERSIST_WAIT)
            read = self.chrome_read(surfaces.FRESH_CHROME)
            stored = read["xulStore"]
            try:
                mod = int(float(stored["height"])) % 4
            except (TypeError, ValueError):
                mod = None
            asks.append({"asked": [surfaces.FRESH_WIDTH, asked], "stored": stored, "stored_height_mod4": mod,
                         "outer": [read["outerWidth"], read["outerHeight"]], "windowState": read["windowState"]})
            if mod == wanted:
                reached = True
                break
        return {"wanted_mod4": wanted, "asks": asks, "reached": reached}

    def popup_fresh(self) -> Dict[str, Any]:
        """The `popup_fresh` step, on a launch with a fresh profile (an empty folder: no xulstore.json) and before anything moves, resizes
        or maximizes the main window. Phase `fresh`: the main window as it came up (`fresh_main`), then a popup (`fresh_popup`). Phase
        `fresh_popup_feature`, right after it and still before the window is touched: the main window read again, then a popup opened with
        the feature `popup` alone (no width, no height), read the same way. Phases `control_h2` and `control_h0`: the main window resized from the chrome (`fresh_resize`) so that the height the profile stores is 2
        and then 0 modulo 4, waited for, read again (`fresh_main`), then the same popup. A phase this browser did not allow is
        `{"not_possible": reason}` for that phase alone. Printed, not judged."""
        if "popup" not in self.urls:
            raise surfaces.StepNotPossible("no popup page was served")
        hwnd = self.hwnd()
        self.foreground(hwnd)
        phases: Dict[str, Any] = {}
        controls = {name: (wanted, height) for name, wanted, height in surfaces.FRESH_CONTROLS}
        for name in surfaces.FRESH_PHASES:
            try:
                phase: Dict[str, Any] = {}
                if name in controls:
                    phase["resize"] = self.fresh_resize(hwnd, *controls[name])
                phase["main"] = self.fresh_main(hwnd)
                phase["popup"] = self.fresh_popup(surfaces.FRESH_FEATURES[name])
                phases[name] = phase
            except marionette.ConnectionClosed:
                raise
            except (surfaces.StepNotPossible, marionette.MarionetteError) as exc:
                self.leave_surfaces()
                phases[name] = self.not_possible(exc)
        return {"phases": phases}

    # ----- the `edge_probe` step: the press on the anchor's last device pixel, and a plain click, with what tells a stuck input apart

    def edge_button_probe(self, hwnd: int) -> Dict[str, Any]:
        """A fresh load of probe.html (one button) and a plain REAL left click on the middle of the button. The evidence (self.evidence: the
        foreground, the window under the point, the chrome's popups, the page, the cursor, the GUI thread, the buttons, the drag session and
        the chrome-level input counter) is read BEFORE the click, right AFTER it and surfaces.PROBE_AFTER_DELAY later; the events the button's
        page heard are kept whole."""
        self.navigate(self.urls["probe"])
        ready, _ = wait_stable(lambda: self.content(surfaces.ROLLUP_READY), ready=bool, hold=0, timeout=surfaces.ROLLUP_LOAD_TIMEOUT)
        if not ready:
            raise surfaces.StepNotPossible("the probe page did not load")
        self.client.execute_async_script(TWO_FRAMES, context="content")
        chrome, native = self.chrome_read(CHROME_STATE), self.native(hwnd)
        rect = self.content(surfaces.ELEMENT_RECT, ["b"])
        point = surfaces.edge_points(surfaces.device_rect(chrome, native, rect))["center"]
        self.foreground(hwnd)
        self.content(surfaces.ROLLUP_RESET)
        self.parent_input_reset()
        before = self.evidence(point)
        clicked = self.click(point)
        after = self.evidence(point)
        time.sleep(surfaces.PROBE_AFTER_DELAY)
        later = self.evidence(point)
        events = json.loads(self.content(surfaces.ROLLUP_EVENTS))
        return {"point": list(point), "rect": rect, "before": before, "click": clicked, "after": after, "after_1s": later, "events": events,
                "heard": rollup_record.order(events)}

    def edge_probe(self) -> Dict[str, Any]:
        """The `edge_probe` step, the last of the launch: the press on the anchor's last device pixel (`a_edge_in`, no longer among the
        cases of `rollup`), with what tells an input stuck inside Firefox apart from the system's button state. `before`: the evidence on a
        fresh load of rollup.html, before anything. `case`: the a_edge_in case exactly as the rollup records a case. `probe`: a plain click
        on a button of probe.html (edge_button_probe). Printed and compared a with b, never judged."""
        if "rollup" not in self.urls or "probe" not in self.urls:
            raise surfaces.StepNotPossible("no rollup page or probe page was served")
        hwnd = self.hwnd()
        self.foreground(hwnd)
        self.parent_input_install()
        self.parent_input_reset()
        page = self.rollup_page(hwnd)
        before = self.evidence(page["points"]["anchor"]["center"])
        self.parent_input_reset()
        try:
            case = self.rollup_case(rollup_record.EDGE_CASE, hwnd)
        except marionette.ConnectionClosed:
            raise
        except (surfaces.StepNotPossible, marionette.MarionetteError) as exc:
            case = self.not_possible(exc)
        try:
            probe = self.edge_button_probe(hwnd)
        except marionette.ConnectionClosed:
            raise
        except (surfaces.StepNotPossible, marionette.MarionetteError) as exc:
            probe = self.not_possible(exc)
        return {"scale": page["chrome"]["devicePixelRatio"], "native": self.native(hwnd), "before": before, "case": case, "probe": probe}

    # ----- the `stencil` step: what a page reads of the WebGL stencil masks after it sets them

    def stencil(self) -> Dict[str, Any]:
        """The `stencil` step: load stencil.html, which on load makes the WebGL contexts of stencil_record.CONTEXTS and records what each
        step reads of the stencil masks (stencil_record.STEPS, cumulative and isolated), and keep its record. Printed and compared a with
        b, never judged."""
        if "stencil" not in self.urls:
            raise surfaces.StepNotPossible("no stencil page was served")
        self.navigate(self.urls["stencil"])
        ready, _ = wait_stable(lambda: self.content(surfaces.STENCIL_READY), ready=bool, hold=0, timeout=surfaces.STENCIL_TIMEOUT)
        if not ready:
            raise surfaces.StepNotPossible("the stencil page did not finish")
        contexts = json.loads(self.content(surfaces.STENCIL_RESULT))
        return {"scale": self.chrome_read(CHROME_STATE)["devicePixelRatio"], "contexts": contexts}

    def iframes(self) -> Dict[str, Any]:
        """The main page with a same-origin and a cross-site iframe (both local): each frame records its full content record
        (inner, outer, screenX/Y, mozInnerScreen, devicePixelRatio, probe, the mouse events) after real mouse moves over it, and what the
        frame read in its first moments (`early`: parse, DOMContentLoaded, the first and second animation frame, load; surface.html's
        first inline script). The frames are added fresh at each step (new iframe elements, so each is a new document, the parse
        reading its first moment) and removed afterwards."""
        if not all(name in self.urls for name in surfaces.FRAME_NAMES):
            raise surfaces.StepNotPossible("no iframe page was served")
        names = sorted(surfaces.FRAME_NAMES)
        self.content(surfaces.ADD_FRAMES, [self.urls["same"], self.urls["cross"]])
        try:
            hello, _ = wait_stable(lambda: self.content(surfaces.FRAMES_HELLO), ready=lambda v: v == names, hold=0,
                                   timeout=surfaces.FRAME_TIMEOUT)
            if hello != names:
                raise surfaces.StepNotPossible(f"an iframe did not load (hello from {hello})")
            self.client.execute_async_script(TWO_FRAMES, context="content")
            chrome = self.chrome(CHROME_STATE)
            hwnd = self.hwnd()
            native = self.native(hwnd)
            self.foreground(hwnd)
            rects = self.content(surfaces.FRAME_RECTS)
            self.content(surfaces.ASK_FRAMES, ["reset"])
            time.sleep(0.3)
            moves = {name: self.move(surfaces.region_points(chrome, native, rects[name], surfaces.FRAME_FRACTIONS))
                     for name in surfaces.FRAME_NAMES}
            self.client.execute_async_script(TWO_FRAMES, context="content")
            self.content(surfaces.ASK_FRAMES, ["record"])

            def answered() -> Any:
                return sorted(json.loads(self.content(surfaces.FRAME_RECORDS)))

            got, _ = wait_stable(answered, ready=lambda v: v == names, hold=0, timeout=surfaces.FRAME_TIMEOUT)
            if got != names:
                raise surfaces.StepNotPossible(f"an iframe did not answer the record request (answers from {got})")
            records = json.loads(self.content(surfaces.FRAME_RECORDS))
            return {"chrome": chrome, "native": native, "content": self.content(CONTENT_STATE), "settled": True,
                    "frames": {name: {"kind": surfaces.FRAME_KINDS[name], "rect": rects[name], "input": moves[name],
                                      "state": records[name]} for name in surfaces.FRAME_NAMES}}
        finally:
            self.content(surfaces.REMOVE_FRAMES)

    def iframe_transformed(self, name: str, transform: str, chrome: Dict[str, Any], native: Dict[str, Any]) -> Dict[str, Any]:
        """One iframe (`name` = <origin>_<transform>) in a container with `transform` (origin 0 0), fixed at left 10, top 200 of the
        page: the frame answers after real mouse moves at three points of its transformed area, with its record and every
        mouse event it saw (client and screen point, and their difference). The container is removed afterwards."""
        self.content(surfaces.ADD_TRANSFORMED, [name, self.urls[name], transform])
        try:
            hello, _ = wait_stable(lambda: self.content(surfaces.FRAME_HELLO_OF, [name]), ready=bool, hold=0,
                                   timeout=surfaces.FRAME_TIMEOUT)
            if not hello:
                raise surfaces.StepNotPossible(f"the iframe {name} did not load")
            self.client.execute_async_script(TWO_FRAMES, context="content")
            geometry = self.content(surfaces.TRANSFORMED_GEOMETRY)
            points = surfaces.transformed_points(chrome, native, geometry)
            vw, vh = geometry["viewport"]
            if not all(0 <= p["css"][0] <= vw and 0 <= p["css"][1] <= vh for p in points):
                raise surfaces.StepNotPossible(f"a point of the transformed iframe {name} is outside the viewport {[vw, vh]}")
            self.content(surfaces.ASK_TRANSFORMED, [name, "reset"])
            time.sleep(0.3)
            moves = self.move([tuple(p["device"]) for p in points])
            self.client.execute_async_script(TWO_FRAMES, context="content")
            self.content(surfaces.ASK_TRANSFORMED, [name, "record"])
            state, _ = wait_stable(lambda: self.content(surfaces.FRAME_RECORD_OF, [name]), ready=lambda v: v != "null", hold=0,
                                   timeout=surfaces.FRAME_TIMEOUT)
            if state in (None, "null"):
                raise surfaces.StepNotPossible(f"the iframe {name} did not answer the record request")
            return {"kind": surfaces.FRAME_KINDS[name.split("_")[0]], "transform": transform, "geometry": geometry,
                    "points": points, "input": moves, "state": json.loads(state)}
        finally:
            self.content(surfaces.REMOVE_TRANSFORMED)

    def iframes_transformed(self) -> Dict[str, Any]:
        """The cross-site and the same-origin iframe under scale(1.5) and under rotate(10deg), one at a time (they would cover each
        other), each a 300 x 120 frame in a container fixed at left 10, top 200: what each frame reads about itself and, per point
        of three spread over its transformed area, the client and screen point of the real mouse move it received."""
        if not all(name in self.urls for name in surfaces.TRANSFORMED_NAMES):
            raise surfaces.StepNotPossible("no iframe page was served")
        chrome = self.chrome(CHROME_STATE)
        hwnd = self.hwnd()
        native = self.native(hwnd)
        self.foreground(hwnd)
        transforms = dict(surfaces.TRANSFORMS)
        frames = {name: self.iframe_transformed(name, transforms[name.split("_")[1]], chrome, native)
                  for name in surfaces.TRANSFORMED_NAMES}
        return {"chrome": chrome, "native": native, "content": self.content(CONTENT_STATE), "settled": True, "frames": frames}


def measure(install_dir: Path, dpr: float, launch: str, resolution: Sequence[int], display_result: Dict[str, Any],
            build: Dict[str, Any], mode: str = "display", prefs: Optional[Dict[str, Any]] = None,
            table: Optional[launcher.ProcessTable] = None,
            steps_wanted: Sequence[str] = plan.CORE_STEPS) -> Dict[str, Any]:
    """One launch, measured. Returns the raw record; it never raises for a failure of the browser (`error` says it).
    `maximized` is always taken first; the other steps are those of `steps_wanted`."""
    table = table or launcher.ProcessTable()
    exe = install_dir / "firefox.exe"
    marionette_port = free_port()
    all_prefs = dict(prefs or {}, **{"marionette.port": marionette_port})
    raw: Dict[str, Any] = {"format": FORMAT, "firefox_version": build.get("firefox_version"), "build_id": build.get("build_id"),
                           "installer_sha256": build.get("installer_sha256"), "dpr_asked": dpr, "mode": mode,
                           "launch": launch, "resolution": list(resolution), "display": display_result,
                           "environment": guarded(lambda: environment.collect(display_result.get("effective_dpi"))),
                           "prefs_declared": {k: v for k, v in all_prefs.items() if k != "marionette.port"},
                           "dev_px_per_px": (prefs or {}).get("layout.css.devPixelsPerPx"),
                           "steps_planned": list(steps_wanted), "steps": {}, "error": None}
    server, cross, process, client = PageServer(), PageServer(also_ipv6=True), None, marionette.Client(marionette_port)
    urls = dict(surfaces.frame_urls(server.port, cross.port), popup=surfaces.popup_url(server.port),
                drag=surfaces.drag_url(server.port, cross.port), rollup=surfaces.rollup_url(server.port),
                rollup_cross=surfaces.rollup_cross_url(server.port, cross.port), stencil=surfaces.stencil_url(server.port),
                probe=surfaces.probe_url(server.port),
                main=f"http://127.0.0.1:{server.port}/",
                **surfaces.transformed_urls(server.port, cross.port))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        profile = Path(tmp) / "profile"
        profile.mkdir()
        (profile / "user.js").write_text(user_js(all_prefs), encoding="utf-8")
        command = launch_command(exe, profile, f"http://127.0.0.1:{server.port}/")
        raw["command"] = command
        try:
            env = launch_env(dict(os.environ))
            raw["env_set"] = dict(MARIONETTE_ENV)
            assert_launch(command, profile, install_dir, env, all_prefs)
            process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            client.connect()
            client.new_session()
            client.navigate(command[-1])
            ready, _ = wait_stable(lambda: client.execute_script(PAGE_READY, context="content"), ready=bool, hold=0, timeout=20)
            if not ready:
                raise MeasureError("page.html did not load")
            session = Session(client, install_dir, table, urls)
            steps = raw["steps"]
            if "popup_fresh" in steps_wanted:  # launch f: before anything moves, resizes or maximizes the main window
                steps.update(session.surface(("popup_fresh",), lambda: (session.popup_fresh(),)))
            steps["maximized"] = session.maximized()
            # Round 5, on the maximized window: fullscreen (a real click; then F11-style), the iframes, the two popups.
            if "fullscreen_max_in" in steps_wanted:
                steps.update(session.fullscreen())
            if "iframes_max" in steps_wanted:
                steps.update(session.surface(("iframes_max",), lambda: (session.iframes(),)))
            if "iframes_transformed" in steps_wanted:
                steps.update(session.surface(("iframes_transformed",), lambda: (session.iframes_transformed(),)))
            for name, features in surfaces.POPUP_FEATURES:
                if name in steps_wanted:
                    steps.update(session.surface((name,), lambda features=features: (session.popup(features),)))
                if name == "popup" and "popup_second" in steps_wanted:
                    steps.update(session.surface(("popup_second",), lambda: (session.popup_second(),)))
            if "popup_move_resize" in steps_wanted:  # round 9: after popup_pos, the popup resized and moved by calls on it
                steps.update(session.surface(("popup_move_resize",), lambda: (session.popup_move_resize(),)))
            if "zoom" in steps_wanted:  # round 9: last, so the page zoom it leaves at 100% is what every step before it saw
                steps.update(session.surface(("zoom",), lambda: (session.zoom(),)))
            if "drag" in steps_wanted:  # the `drag` round: last of all, it leaves the page of the launch for the page of the drag
                steps.update(session.surface(("drag",), lambda: (session.drag(),)))
            if "rollup" in steps_wanted:  # after the drag: each of its cases loads its own page
                steps.update(session.surface(("rollup",), lambda: (session.rollup(),)))
            if "popup_sizes" in steps_wanted:  # after the rollup: it loads the main page again, and opens its popups from there
                steps.update(session.surface(("popup_sizes",), lambda: (session.popup_sizes(),)))
            if "stencil" in steps_wanted:  # it leaves the main page for the page of the stencil
                steps.update(session.surface(("stencil",), lambda: (session.stencil(),)))
            if "edge_probe" in steps_wanted:  # last of all: after it nothing else runs, in case a press leaves the input stuck
                steps.update(session.surface(("edge_probe",), lambda: (session.edge_probe(),)))
            client.delete_session()
        except Exception as exc:  # noqa: BLE001 - the record says what failed
            raw["error"] = f"{type(exc).__name__}: {exc}"
            raw["traceback"] = traceback.format_exc()[-2000:]
        finally:
            client.close()
            left = launcher.end_all(table, install_dir, getattr(process, "pid", None))
            server.close()
            cross.close()
    raw["processes_left"] = len(left)
    return raw


def write_raw(raw: Dict[str, Any], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "raw.json"
    path.write_text(json.dumps(raw, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--dpr", type=float, required=True)
    ap.add_argument("--launch", required=True)
    ap.add_argument("--resolution", required=True, help="WxH, as asked of the display (recorded, not set)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--mode", choices=["display", "devPixelsPerPx"], default="display")
    ap.add_argument("--steps", default=",".join(plan.CORE_STEPS), help="comma-separated steps after `maximized`")
    args = ap.parse_args(argv)
    display.enable_dpi_awareness()
    dpi = display.effective_dpi()
    shown = {"dpr": args.dpr, "effective_dpi": dpi, "resolution_now": display.current_resolution(),
             "dpi_reached": dpi == round(96 * args.dpr)}
    prefs = {"layout.css.devPixelsPerPx": "%g" % args.dpr} if args.mode == "devPixelsPerPx" else {}
    raw = measure(args.install.resolve(), args.dpr, args.launch, [int(n) for n in args.resolution.split("x")], shown,
                  json.loads(args.build.read_text(encoding="utf-8")), args.mode, prefs,
                  steps_wanted=[n for n in args.steps.split(",") if n])
    print(write_raw(raw, args.out))
    return 0 if raw["error"] is None and raw["processes_left"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
