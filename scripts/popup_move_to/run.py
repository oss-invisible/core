"""Retail Firefox, the popup sequence of a wrapper test, call for call: a popup opened by a real click, then moveBy(10, 10) and moveTo(99999, 0) called inside it.

    python scripts/popup_move_to/run.py --core CORE_CHECKOUT --install DIR --build build.json --out DIR

The wrapper test tests/test_a_popup_moves_and_resizes_as_declared_e2e.py has three phases, each in a popup of its own opened by a click on a
button, ``window.open(url, '_blank', 'width=500,height=400')``, the calls made INSIDE the popup (``popup.evaluate``):

  phase 1  resizeBy(0, 0)                                  (the size read for 1.5 s after the call)
  phase 2  moveBy(10, 10)
  phase 3  moveBy(10, 10), then moveTo(99999, 0)           (a popup opened fresh: no resizeBy before it)

The earlier retail capture of these moves (round 9 onward of the window-geometry capture, step `popup_move_resize`) ran resizeBy(0, 0), moveBy(10, 10)
and moveTo(99999, 0) on ONE popup, the calls made from the opener's script, in a window that had been through many steps before. This capture
runs the test's sequence: the same two pages byte for byte (TOP and POPUP below are the test's strings; the sha256 of what is served is recorded),
the same features, the same order of phases, the same calls made inside the popup, the same reads (innerWidth, innerHeight, outerWidth, outerHeight,
screenX, screenY, screen.availLeft, screen.availWidth). Two things are the capture's, not the test's: the click is a REAL one (SendInput on the
button, as in the window-geometry capture, in place of the client's synthesized click), and the popup's window is reached through a wrapper of
window.open installed in the opener that keeps its return value (the page's own click handler is the test's, untouched) and is called through
``popup.eval(...)``, whose code runs in the popup's own global, as ``popup.evaluate`` does.

Per display scale (1, 1.25, 1.5 at 1920x1080, 2 at 1600x1200, the four cases of the test): the display resolution and scale are set for real, then

  launch a  a fresh browser, the main window maximized, phases 1, 2 and 3 in this order, each with its own popup (the test's order: phase 1 is the first popup of the browser)
  launch b  a fresh browser, the main window maximized, phase 3 alone (phase 3 as the first popup)
  launch c  a fresh browser, the main window maximized, a throwaway popup opened and closed first (no call), then phases 1, 2 and 3 (phase 1 as a LATER popup, the position the
            window-geometry capture had: its step popup_move_resize ran after other popups)
  launch d  a fresh browser, the main window maximized, phase 2 alone (phase 2 as the first popup)

Mode ``second-session`` (``--mode second-session``): the same phases, but in the SECOND session of a profile. Per display scale one NEW profile (user.js only), session 1 launched, the
main window ready and maximized, the main-window entry of the XUL store recorded (in memory and on disk), session 1 closed cleanly (``Marionette:Quit``, ``eAttemptQuit``, so that the
store is written), the SAME profile launched again (session 2), and in session 2 the phases of launch a (resize_by_zero, move_by, move_to_far_right, each in a popup of its own).
Before EACH popup the main-window entry is recorded again (width, height, sizemode, screenX, screenY: the value in the running store, which is what the popup reads, and the file's).
Writes OUT/dpr<x>/<W>x<H>/second-session/raw.json (format ``retail-popup-second-session/1``).

Every phase is thus recorded both as the first popup of a browser (phase 1: a, phase 2: d, phase 3: b) and as a later popup (phase 1: c, phase 2: a and c, phase 3: a and c); each step carries
its ordinal in the launch (``ordinal``, 1 for the first popup the browser opens).

The launch is the one of the window-geometry capture (``firefox.exe -no-remote -profile <empty dir> -marionette <page>``, MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1
the only MOZ_* variable), run by the machinery of oss-invisible/core at the pinned commit (scripts/retail/window_geometry: display, native,
marionette, measure's launch helpers). Writes OUT/dpr<x>/<W>x<H>/<launch>/raw.json (format ``retail-popup-move-to/1``) and OUT/dpr<x>/meta.json.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import http.server
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

FORMAT = "retail-popup-move-to/1"
FORMAT_SECOND = "retail-popup-second-session/1"
STORE_URI = "chrome://browser/content/browser.xhtml"
STORE_ID = "main-window"
STORE_ATTRS = ("width", "height", "sizemode", "screenX", "screenY")
#: The four display cases of the test (CASES of tests/_window_origin.py): display scale and panel.
CASES: Tuple[Tuple[float, Tuple[int, int]], ...] = ((1.0, (1920, 1080)), (1.25, (1920, 1080)), (1.5, (1920, 1080)), (2.0, (1600, 1200)))
FEATURES = "width=500,height=400"
#: How long the window is watched after resizeBy(0, 0), in seconds (WATCH_S of the test).
WATCH_S = 1.5
#: The test's two pages, character for character (TOP and POPUP of the test file).
TOP = """<!doctype html><meta charset=utf-8><title>popup</title>
<style>html,body{margin:0;padding:0;height:100%}
#open{position:fixed;left:20px;top:20px;width:160px;height:40px;margin:0}</style>
<body><button id=open>popup</button><script>
document.getElementById('open').addEventListener('click', () => { window.open(window.__popupUrl, '_blank', window.__popupFeatures); });
</script>"""
POPUP = "<!doctype html><meta charset=utf-8><title>popup</title><body style=margin:0>x"
ROUTES = {"/page": TOP.encode("utf-8"), "/popup": POPUP.encode("utf-8")}
#: READ of the test, run inside the popup, as JSON.
READ = ("JSON.stringify((() => ({iw: innerWidth, ih: innerHeight, ow: outerWidth, oh: outerHeight, sx: screenX, sy: screenY, "
        "availL: screen.availLeft, availW: screen.availWidth}))())")
SIZE = "JSON.stringify([innerWidth, innerHeight, outerWidth, outerHeight])"
POPUP_TIMEOUT = 20.0
#: The launches of one display case: name and the popups it opens in order (``throwaway``: a popup opened and closed with no call, so that the phase after it is not the first popup of the browser).
LAUNCHES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("a", ("resize_by_zero", "move_by", "move_to_far_right")),
    ("b", ("move_to_far_right",)),
    ("c", ("throwaway", "resize_by_zero", "move_by", "move_to_far_right")),
    ("d", ("move_by",)),
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def pages_sha256() -> Dict[str, str]:
    return {path: sha256_bytes(body) for path, body in ROUTES.items()}


# --------------------------------------------------------------------------- the scripts (content context of the opener)

_W = "const w = window.wrappedJSObject || window; "
#: Keep what window.open returns, the page's handler untouched: the page calls window.open, which is now this wrapper around the real one.
HOOK = (_W + "const src = '(function () { var o = window.open; window.open = function () { var r = o.apply(this, arguments); "
        "window.__popup = r; return r; }; })()'; "
        "try { w.eval(src); return 'eval'; } catch (e) { "
        "const s = document.createElement('script'); s.textContent = src; document.documentElement.appendChild(s); s.remove(); return 'script'; }")
SET_POPUP = _W + "w.__popupUrl = arguments[0]; w.__popupFeatures = arguments[1]; w.__popup = null; return true;"
#: The popup is open and its page (the url asked) has loaded.
POPUP_READY = (_W + "const p = w.__popup; try { return !!(p && !p.closed && p.location.href === arguments[0] && p.document.readyState === 'complete'); } "
               "catch (e) { return false; }")
#: Run code inside the popup's own global and return its string result.
POPUP_EVAL = _W + "const p = w.__popup; return String(p.eval(arguments[0]));"
POPUP_CLOSE = _W + "const p = w.__popup; try { if (p && !p.closed) p.close(); } catch (e) {} return true;"
POPUP_CLOSED = _W + "const p = w.__popup; return !p || p.closed;"
ELEMENT_RECT = ("const r = document.getElementById(arguments[0]).getBoundingClientRect(); "
                "return {x: r.x, y: r.y, width: r.width, height: r.height};")
#: The main-window entry of the XUL store as the running browser holds it (what a new window reads).
STORE_MEMORY = ("try { const st = Cc['@mozilla.org/xul/xulstore;1'].getService(Ci.nsIXULStore); const o = {}; "
                "for (const a of %s) { o[a] = st.hasValue(%s, %s, a) ? st.getValue(%s, %s, a) : null; } return o; } "
                "catch (e) { return {error: String(e)}; }"
                % (json.dumps(list(STORE_ATTRS)), json.dumps(STORE_URI), json.dumps(STORE_ID), json.dumps(STORE_URI), json.dumps(STORE_ID)))
PAGE_READY = "return document.readyState === 'complete' && !!document.getElementById('open');"
MAIN_READ = ("return {innerWidth: window.innerWidth, innerHeight: window.innerHeight, outerWidth: window.outerWidth, outerHeight: window.outerHeight, "
             "screenX: window.screenX, screenY: window.screenY, devicePixelRatio: window.devicePixelRatio, "
             "availLeft: screen.availLeft, availTop: screen.availTop, availWidth: screen.availWidth, availHeight: screen.availHeight, "
             "width: screen.width, height: screen.height};")


# --------------------------------------------------------------------------- the pages

class Pages:
    """The test's two pages on 127.0.0.1 at /page and /popup, served with Cache-Control no-store (as the test's server does)."""

    def __init__(self) -> None:
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                body = ROUTES.get(self.path.split("?")[0])
                self.send_response(200 if body is not None else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body or b"")))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body or b"")

            def log_message(self, *args: Any) -> None:
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path: str) -> str:
        return "http://127.0.0.1:%d%s" % (self.port, path)

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# --------------------------------------------------------------------------- the capture


def load_core(core: Path) -> Dict[str, Any]:
    """Import the machinery of the pinned core checkout (scripts/retail and scripts/retail/window_geometry)."""
    retail = core / "scripts" / "retail"
    wg = retail / "window_geometry"
    sys.path[:0] = [str(wg), str(retail)]
    import capture_request  # noqa: E402
    import display  # noqa: E402
    import environment  # noqa: E402
    import marionette  # noqa: E402
    import measure  # noqa: E402
    import run_retail_capture as launcher  # noqa: E402
    import surfaces  # noqa: E402
    return dict(capture_request=capture_request, display=display, environment=environment, marionette=marionette, measure=measure,
                launcher=launcher, surfaces=surfaces)


class Capture:
    """One browser: Marionette for the chrome and the opener's content, SendInput for the click, the opener's own script for the calls on the popup."""

    PHASES = {
        "throwaway": (),
        "resize_by_zero": (("resized", "window.resizeBy(0, 0)"),),
        "move_by": (("moved", "window.moveBy(10, 10)"),),
        "move_to_far_right": (("moved", "window.moveBy(10, 10)"), ("moved_to", "window.moveTo(99999, 0)")),
    }

    def __init__(self, m: Dict[str, Any], session: Any, pages: Pages, store_probe: Any = None) -> None:
        self.m, self.s, self.pages = m, session, pages
        self.store_probe = store_probe  # called right before each popup's click (second-session mode)
        self.wait_stable = m["measure"].wait_stable

    def popup_eval(self, code: str) -> Any:
        return self.s.content(POPUP_EVAL, [code])

    def popup_read(self) -> Dict[str, Any]:
        return json.loads(self.popup_eval(READ))

    def open_popup(self) -> Tuple[set, List[int], Dict[str, Any]]:
        """A popup by a REAL click on the button: the windows before, the new ones, what the click did; the popup loaded."""
        m, s = self.m, self.s
        before = set(s.windows())
        s.content(SET_POPUP, [self.pages.url("/popup"), FEATURES])
        rect = s.content(ELEMENT_RECT, ["open"])
        chrome = s.chrome(m["measure"].CHROME_STATE)
        hwnd = s.hwnd()
        native = s.native(hwnd)
        s.foreground(hwnd)
        clicked = s.click(m["surfaces"].region_points(chrome, native, rect, m["surfaces"].CLICK_FRACTION)[0])
        opened, _ = self.wait_stable(lambda: s.new_windows(before), ready=bool, hold=0.5, timeout=POPUP_TIMEOUT)
        if not opened:
            raise RuntimeError("no popup window opened after a real click on the button")
        loaded, _ = self.wait_stable(lambda: s.content(POPUP_READY, [self.pages.url("/popup")]), ready=bool, hold=0, timeout=POPUP_TIMEOUT)
        if not loaded:
            raise RuntimeError("the popup window opened but its page did not load (or window.open's return value was not kept)")
        return before, opened, clicked

    def close_popup(self, before: set) -> bool:
        try:
            self.s.content(POPUP_CLOSE)
        except Exception:  # noqa: BLE001 - cleanup only; the closed reading says what is left
            pass
        closed, _ = self.wait_stable(lambda: [self.s.new_windows(before), self.s.content(POPUP_CLOSED)],
                                     ready=lambda v: not v[0] and v[1] is True, hold=0.3, timeout=POPUP_TIMEOUT)
        return bool(closed and not closed[0] and closed[1] is True)

    def moment(self, popup_hwnd: int) -> Dict[str, Any]:
        """The popup as it is once it has settled (unchanged for a second): the test's READ, and Windows' rects of its window."""
        last, settled = self.wait_stable(self.popup_read, timeout=POPUP_TIMEOUT)
        return dict(last, settled=settled, native=self.s.native(popup_hwnd))

    def phase(self, name: str) -> Dict[str, Any]:
        """A popup of its own: its moment as opened (`initial`), then each call (moment name, code run inside the popup) and the moment after it."""
        store_before = self.store_probe() if self.store_probe else None
        before, opened, clicked = self.open_popup()
        step: Dict[str, Any] = {"store_before": store_before, "features": FEATURES, "target": "_blank", "click": clicked, "windows_opened": len(opened), "moments": {}, "calls": {}}
        try:
            step["moments"]["initial"] = self.moment(opened[0])
            for label, code in self.PHASES[name]:
                step["calls"][label] = code
                step["call_returned_" + label] = self.popup_eval("(function () { %s; return 'ok'; })()" % code)
                if name == "resize_by_zero":  # the test watches the size for WATCH_S after the call
                    seen: List[Any] = []
                    end = time.monotonic() + WATCH_S
                    while True:
                        value = json.loads(self.popup_eval(SIZE))
                        if not seen or seen[-1] != value:
                            seen.append(value)
                        if time.monotonic() >= end:
                            break
                        time.sleep(0.1)
                    step["watched_sizes"] = seen
                step["moments"][label] = self.moment(opened[0])
        finally:
            step["closed"] = self.close_popup(before)
        return step

    def run(self, phases: Sequence[str], steps: Dict[str, Any]) -> None:
        """Maximize the window, install the window.open wrapper, run the phases; each step is stored in `steps` as soon as it is taken."""
        s, ms = self.s, self.m["measure"]
        if self.store_probe:
            steps["store_before_maximize"] = self.store_probe()
        s.chrome("window.maximize(); return true;")
        _, settled = self.wait_stable(lambda: [s.chrome(ms.CHROME_SIZE), s.content(ms.CONTENT_SIZE)], ready=lambda v: v[0][0] is True)
        sizemode, sizemode_settled = self.wait_stable(lambda: s.chrome(ms.CHROME_SIZE)[5], ready=lambda v: v == "maximized", hold=0, timeout=10.0)
        hwnd = s.hwnd()
        steps["maximized"] = {"settled": settled, "sizemode": sizemode, "sizemode_settled": bool(sizemode_settled),
                              "chrome": s.chrome(ms.CHROME_STATE), "native": s.native(hwnd), "content": s.content(MAIN_READ)}
        steps["hook"] = s.content(HOOK)
        for ordinal, name in enumerate(phases, 1):
            steps["phase_" + name] = self.phase(name)
            steps["phase_" + name]["ordinal"] = ordinal


def measure_launch(m: Dict[str, Any], install: Path, dpr: float, launch: str, resolution: Sequence[int], shown: Dict[str, Any],
                   build: Dict[str, Any], phases: Sequence[str]) -> Dict[str, Any]:
    ms, marionette, launcher = m["measure"], m["marionette"], m["launcher"]
    table = launcher.ProcessTable()
    exe = install / "firefox.exe"
    port = ms.free_port()
    prefs = {"marionette.port": port}
    raw: Dict[str, Any] = {"format": FORMAT, "firefox_version": build.get("firefox_version"), "build_id": build.get("build_id"),
                           "installer_sha256": build.get("installer_sha256"), "dpr_asked": dpr, "launch": launch, "resolution": list(resolution),
                           "display": shown, "phases_planned": list(phases), "features": FEATURES, "steps": {}, "error": None,
                           "pages_sha256": pages_sha256(),
                           "environment": ms.guarded(lambda: m["environment"].collect(shown.get("effective_dpi")))}
    pages, process, client = Pages(), None, marionette.Client(port)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        profile = Path(tmp) / "profile"
        profile.mkdir()
        (profile / "user.js").write_text(ms.user_js(prefs), encoding="utf-8")
        command = ms.launch_command(exe, profile, pages.url("/page"))
        raw["command"] = [("<empty profile dir>" if c == str(profile) else c) for c in command]
        try:
            env = ms.launch_env(dict(os.environ))
            raw["env_set"] = dict(ms.MARIONETTE_ENV)
            ms.assert_launch(command, profile, install, env, prefs)
            process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            client.connect()
            client.new_session()
            ready, _ = ms.wait_stable(lambda: client.execute_script(PAGE_READY, context="content"), ready=bool, hold=0, timeout=20)
            if not ready:
                raise RuntimeError("the test's page did not load")
            session = ms.Session(client, install, table, {})
            # The main-window entry of the XUL store (in memory and on disk) before each popup and before the maximize, as the second-session mode
            # records it: the first popup at 1.25 read 399 in one run and 400 in two (notes/popup-move-to.md), and a fresh window reads 399, a stored one 400.
            capture = Capture(m, session, pages, store_probe=lambda: {"memory": session.chrome(STORE_MEMORY), "disk": store_file_entry(profile)})
            capture.run(phases, raw["steps"])
            client.delete_session()
        except Exception as exc:  # noqa: BLE001 - the record says what failed
            raw["error"] = "%s: %s" % (type(exc).__name__, exc)
            raw["traceback"] = traceback.format_exc()[-3000:]
        finally:
            client.close()
            left = launcher.end_all(table, install, getattr(process, "pid", None))
            pages.close()
    raw["processes_left"] = len(left)
    return raw


def store_file_entry(profile: Path) -> Dict[str, Any]:
    """The main-window entry of the profile's xulstore.json as it is on disk now."""
    path = profile / "xulstore.json"
    if not path.exists():
        return {"file_exists": False, "entry": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"file_exists": True, "error": "%s: %s" % (type(exc).__name__, exc), "entry": None}
    return {"file_exists": True, "entry": (data.get(STORE_URI) or {}).get(STORE_ID), "sha256": sha256(path), "documents": sorted(data)}


def measure_second_session(m: Dict[str, Any], install: Path, dpr: float, resolution: Sequence[int], shown: Dict[str, Any],
                           build: Dict[str, Any], phases: Sequence[str]) -> Dict[str, Any]:
    """One NEW profile: session 1 (main window ready and maximized, the store recorded), a clean close, then the same profile as session 2 with the phases."""
    ms, marionette, launcher = m["measure"], m["marionette"], m["launcher"]
    table = launcher.ProcessTable()
    exe = install / "firefox.exe"
    port = ms.free_port()
    prefs = {"marionette.port": port}
    raw: Dict[str, Any] = {"format": FORMAT_SECOND, "firefox_version": build.get("firefox_version"), "build_id": build.get("build_id"),
                           "installer_sha256": build.get("installer_sha256"), "dpr_asked": dpr, "resolution": list(resolution),
                           "display": shown, "phases_planned": list(phases), "features": FEATURES, "session1": {"steps": {}}, "session2": {"steps": {}},
                           "error": None, "pages_sha256": pages_sha256(),
                           "environment": ms.guarded(lambda: m["environment"].collect(shown.get("effective_dpi")))}
    pages = Pages()
    process = None
    client = marionette.Client(port)
    left_total = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        profile = Path(tmp) / "profile"
        profile.mkdir()
        (profile / "user.js").write_text(ms.user_js(prefs), encoding="utf-8")
        command = ms.launch_command(exe, profile, pages.url("/page"))
        raw["command"] = [("<profile dir>" if c == str(profile) else c) for c in command]
        env = ms.launch_env(dict(os.environ))
        raw["env_set"] = dict(ms.MARIONETTE_ENV)

        def probe_for(session: Any):
            def probe() -> Dict[str, Any]:
                return {"memory": session.chrome(STORE_MEMORY), "disk": store_file_entry(profile)}
            return probe

        try:
            # ---- session 1: a new profile (user.js only: the declared launch is asserted)
            ms.assert_launch(command, profile, install, env, prefs)
            raw["session1"]["profile_files_at_launch"] = sorted(p.name for p in profile.iterdir())
            process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            client.connect()
            client.new_session()
            ready, _ = ms.wait_stable(lambda: client.execute_script(PAGE_READY, context="content"), ready=bool, hold=0, timeout=20)
            if not ready:
                raise RuntimeError("session 1: the test's page did not load")
            session = ms.Session(client, install, table, {})
            probe = probe_for(session)
            steps1 = raw["session1"]["steps"]
            steps1["store_ready"] = probe()
            Capture(m, session, pages, probe).run([], steps1)
            stored, _ = ms.wait_stable(lambda: probe()["memory"], ready=lambda v: v.get("sizemode") == "maximized" and v.get("width") is not None,
                                       hold=1.0, timeout=15.0)
            steps1["store_after_maximize"] = probe()
            steps1["store_after_maximize_settled"] = bool(stored)
            # ---- a clean close: the application is asked to quit, the store is written at profile-before-change
            try:
                client.call("Marionette:Quit", {"flags": ["eAttemptQuit"]}, timeout=30)
            except Exception as exc:  # noqa: BLE001 - the connection closes as the browser quits
                raw["session1"]["quit_call"] = "%s: %s" % (type(exc).__name__, exc)
            client.close()
            exit_code = None
            try:
                exit_code = process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                raw["session1"]["quit_timeout"] = True
            raw["session1"]["exit_code"] = exit_code
            raw["session1"]["clean_exit"] = exit_code == 0
            raw["session1"]["processes_alive_after_exit"] = len(table.under(install))
            left1 = launcher.end_all(table, install, getattr(process, "pid", None))
            raw["session1"]["processes_left_after_close"] = len(left1)
            left_total += len(left1)
            raw["session1"]["store_after_close"] = store_file_entry(profile)
            raw["session1"]["profile_files_after_close"] = sorted(p.name for p in profile.iterdir())
            if exit_code != 0:
                raise RuntimeError("session 1 did not close cleanly (exit code %r)" % (exit_code,))
            # ---- session 2: the same profile
            table = launcher.ProcessTable()
            client = marionette.Client(port)
            process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            client.connect()
            client.new_session()
            ready, _ = ms.wait_stable(lambda: client.execute_script(PAGE_READY, context="content"), ready=bool, hold=0, timeout=20)
            if not ready:
                raise RuntimeError("session 2: the test's page did not load")
            session = ms.Session(client, install, table, {})
            probe = probe_for(session)
            steps2 = raw["session2"]["steps"]
            steps2["store_ready"] = probe()
            Capture(m, session, pages, probe).run(phases, steps2)
            client.delete_session()
        except Exception as exc:  # noqa: BLE001 - the record says what failed
            raw["error"] = "%s: %s" % (type(exc).__name__, exc)
            raw["traceback"] = traceback.format_exc()[-3000:]
        finally:
            client.close()
            left_total += len(launcher.end_all(table, install, getattr(process, "pid", None)))
            pages.close()
    raw["processes_left"] = left_total
    return raw


def ps(script: str, env: Optional[dict] = None, timeout: int = 180) -> str:
    run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env, capture_output=True, text=True, timeout=timeout)
    return (run.stdout + run.stderr).strip()


def authenticode(exe: Path) -> Dict[str, Any]:
    script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:FF_EXE; $v = (Get-Item -LiteralPath $env:FF_EXE).VersionInfo; "
              "[ordered]@{ status = [string]$s.Status; signer_subject = $s.SignerCertificate.Subject; "
              "file_version = $v.FileVersion; product_version = $v.ProductVersion; product_name = $v.ProductName; "
              "company_name = $v.CompanyName } | ConvertTo-Json")
    text = ps(script, env=dict(os.environ, FF_EXE=str(exe)))
    try:
        return json.loads(text)
    except ValueError:
        return {"error": text}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--core", type=Path, required=True, help="a checkout of oss-invisible/core at the pinned commit")
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--core-commit", default=None)
    ap.add_argument("--mode", choices=("launches", "second-session"), default="launches")
    args = ap.parse_args(argv)
    m = load_core(args.core.resolve())
    display, capture_request = m["display"], m["capture_request"]
    install = args.install.resolve()
    build = json.loads(args.build.read_text(encoding="utf-8"))
    display.enable_dpi_awareness()
    started = time.monotonic()
    args.out.mkdir(parents=True, exist_ok=True)
    run_info = {"matrix_image": os.environ.get("ImageOS"), "image_version": os.environ.get("ImageVersion"),
                "machine": {"platform": platform.platform(), "version": platform.version(), "ver": ps("cmd /c ver")},
                "binaries": {name: {"sha256": sha256(install / name), "bytes": (install / name).stat().st_size} for name in ("firefox.exe", "xul.dll")},
                "firefox_exe_authenticode": authenticode(install / "firefox.exe"),
                "distribution_policies_present": (install / "distribution" / "policies.json").exists(), "build": build,
                "core_commit": args.core_commit, "pages_sha256": pages_sha256()}
    (args.out / "run-info.json").write_text(json.dumps(run_info, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    problems = 0
    for dpr, resolution in CASES:
        base = args.out / ("dpr" + capture_request.label(dpr))
        shown = display.apply(dpr, tuple(resolution))
        raws: List[Path] = []
        size = "%dx%d" % tuple(resolution)
        if not (shown.get("dpi_reached") and (shown.get("resolution") or {}).get("ok")):
            print("dpr %s %s: display not reached: %s" % (dpr, size, shown.get("reason") or shown.get("resolution")), flush=True)
            problems += 1
        else:
            plan = LAUNCHES if args.mode == "launches" else (("second-session", LAUNCHES[0][1]),)
            for launch, phases in plan:
                if args.mode == "launches":
                    record = measure_launch(m, install, dpr, launch, resolution, shown, build, phases)
                else:
                    record = measure_second_session(m, install, dpr, resolution, shown, build, phases)
                out = base / size / launch
                out.mkdir(parents=True, exist_ok=True)
                path = out / "raw.json"
                path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                raws.append(path)
                problems += record["error"] is not None or record["processes_left"] != 0
                last = ((record["session2"] if args.mode == "second-session" else record)["steps"].get("phase_move_to_far_right") or {}).get("moments", {}).get("moved_to", {})
                print("dpr %s %s %s: error=%s left=%s moved_to=%s t=%.0fs" % (
                    dpr, size, launch, record["error"], record["processes_left"],
                    {k: last.get(k) for k in ("sx", "sy", "ow", "availW")}, time.monotonic() - started), flush=True)
        base.mkdir(parents=True, exist_ok=True)
        meta = {"format": "retail-popup-move-to-meta/1", "dpr": dpr, "resolution": list(resolution),
                "date_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "firefox_version": build.get("firefox_version"),
                "build_id": build.get("build_id"), "installer_sha256": build.get("installer_sha256"), "display": shown,
                "raw_sha256": {p.relative_to(base).as_posix(): sha256(p) for p in sorted(raws)}}
        (base / "meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("seconds=%d problems=%d" % (time.monotonic() - started, problems), flush=True)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
