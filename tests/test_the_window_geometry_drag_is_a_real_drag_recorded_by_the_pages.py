"""The `drag` step of the window-geometry capture: a real drag with the OS mouse, recorded by the pages that hear it (no browser, no Windows).

scripts/retail/window_geometry/ (drag.html, drag_frame.html, drag_record.py, surfaces.py, the Session methods of measure.py) against a small
model of the browser. Held here:
  * the input is the real one: SendInput (the cursor moves, the left button goes down, 12 absolute moves with a real pause after each, a
    hold, the button goes up, up even when a move raised), never a synthesized event, Marionette action or Juggler call;
  * two drags, each on a fresh load of the page: from the dragged box of the top document into a target of a frame of another site, and
    into the drop box of the top document; the points are the middles of the boxes of the wrapper's twin page, at the window's scale;
  * the pages mirror the twin page (the dragged box sets text/plain and effectAllowed copy; the frame and the drop box accept) and record,
    for each of the seven drag events, the fields the twin records; the frame's events come back by postMessage;
  * the chrome's reading of fission and of the remote type and process of the top document and of the frame is kept with each drag;
  * what is kept: every event whole, and the summary (the count of `drag` and `dragover`, the dragend point, dragend less the last drag);
  * Esc is sent when the OS drag loop is still running after the button is up, and the record says so; a page that did not load is
    `not_possible`; the step runs last and nothing about the launch turns fission off.
"""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from _retail_scripts import load_window_geometry
from _module_time import own_time

pytestmark = pytest.mark.unit

measure = load_window_geometry("measure")
surfaces = load_window_geometry("surfaces")
drag_record = load_window_geometry("drag_record")
judge = load_window_geometry("judge")
HERE = Path(measure.__file__).parent
DRAG_HTML = (HERE / "drag.html").read_text(encoding="utf-8")
FRAME_HTML = (HERE / "drag_frame.html").read_text(encoding="utf-8")
CHROME = {"devicePixelRatio": 1.0, "browser": {"x": 0, "y": 85, "width": 1900, "height": 900}, "windowState": 1}
NATIVE = {"client_origin": [0, 0], "client_rect": [0, 0, 1900, 985], "window_rect": [-8, -8, 1928, 1040]}
RECTS = {"src": {"x": 20, "y": 20, "width": 80, "height": 50}, "top_target": {"x": 20, "y": 200, "width": 120, "height": 120},
         "frame": {"x": 200, "y": 100, "width": 400, "height": 300}}
DRAG_URL = surfaces.drag_url(5001, 5002)
SOURCE, FRAME_TARGET, TOP_TARGET = (60, 130), (300, 305), (80, 345)  # the middles of the boxes, 85 device px below the window's top


@pytest.fixture(autouse=True)
def faithful_and_instant(monkeypatch):
    def stub(read, ready=lambda v: True, **kwargs):
        value = read()
        return value, bool(ready(value))

    monkeypatch.setattr(measure, "wait_stable", stub)
    own_time(monkeypatch, measure, sleep=lambda seconds: None)


# ---------------------------------------------------------------------------- the pages


def test_the_top_page_is_the_twin_page_a_dragged_box_a_drop_box_and_a_frame_at_200_100_that_takes_its_address_from_the_url():
    for needle in ('<div id=src draggable=true>', '<div id=top_target>', '<iframe id=f></iframe>', "left:20px;top:20px;width:80px;height:50px",
                   "left:20px;top:200px;width:120px;height:120px", "left:200px;top:100px;width:400px;height:300px",
                   "e.dataTransfer.setData('text/plain', 'x');", "e.dataTransfer.effectAllowed = 'copy';",
                   "getElementById('top_target').addEventListener('dragover', e => e.preventDefault());",
                   "getElementById('top_target').addEventListener('drop', e => e.preventDefault());",
                   "new URLSearchParams(location.search).get('frame')"):
        assert needle in DRAG_HTML, needle
    assert "<script src" not in DRAG_HTML and "<script src" not in FRAME_HTML, "the pages run their own inline scripts only"


def test_the_frame_page_is_the_twin_frame_two_boxes_and_a_drop_accepted_anywhere_and_it_answers_for_its_events_by_postmessage():
    for needle in ("#target{left:40px", "#other{left:220px", ".box{position:absolute;top:60px;width:120px;height:120px}",
                   "document.addEventListener('dragover', e => e.preventDefault(), true);",
                   "document.addEventListener('drop', e => e.preventDefault(), true);", "cmd === 'events'", "events: window.__events",
                   "say({kind: 'hello'})"):
        assert needle in FRAME_HTML, needle
    for needle in ("data.kind === 'hello') window.__frameHello = true", "data.kind === 'events') window.__frameEvents = data.events",
                   "window.__askFrameEvents = () =>"):
        assert needle in DRAG_HTML, needle


def recorder(html):
    return re.search(r"<script>\n(window\.__events = \[\];.*?)\n</script>", html, re.S).group(1)


def test_both_pages_run_the_same_recorder_for_the_seven_drag_events_with_the_fields_the_twin_records():
    assert recorder(DRAG_HTML) == recorder(FRAME_HTML)
    script = recorder(DRAG_HTML)
    assert json.dumps(list(drag_record.TYPES)) in script
    assert drag_record.TYPES == ("dragstart", "drag", "dragenter", "dragover", "dragleave", "drop", "dragend")
    for field in ("type: e.type", "at: name(e.target)", "under: name(document.elementFromPoint(e.clientX, e.clientY))", "cx: e.clientX",
                  "cy: e.clientY", "sx: e.screenX", "sy: e.screenY", "buttons: e.buttons", "input: e.mozInputSource",
                  "types: dt ? Array.from(dt.types) : null", "allowed: dt ? dt.effectAllowed : null", "effect: dt ? dt.dropEffect : null",
                  "cancelled: dt ? dt.mozUserCancelled : null", "source_null: dt ? dt.mozSourceNode === null : null", "trusted: e.isTrusted"):
        assert field in script, field
    pushed = script.split("window.__events.push({")[1].split("});")[0]
    assert re.findall(r"\b(\w+): ", pushed) == list(drag_record.FIELDS)


@pytest.mark.timeout(60)  # bounds a hang of the local server only; the fetches wait for its answer
def test_the_server_serves_the_two_drag_pages_and_the_frame_address_is_the_other_server_s_localhost():
    server = measure.PageServer()
    try:
        for path, needle in (("/drag.html", b"draggable=true"), ("/drag_frame.html", b"id=target")):
            with urllib.request.urlopen(f"http://127.0.0.1:{server.port}{path}") as response:
                assert response.status == 200 and needle in response.read()
    finally:
        server.close()
    parts = urlparse(DRAG_URL)
    assert (parts.hostname, parts.port, parts.path) == ("127.0.0.1", 5001, "/drag.html")
    assert parse_qs(parts.query)["frame"] == ["http://localhost:5002/drag_frame.html"], "another host name and another port: another site"


# ---------------------------------------------------------------------------- the real input


class User32:
    def __init__(self):
        self.sent = []

    def SendInput(self, count, pointer, size):  # noqa: N802
        self.sent.append(pointer._obj.mi.dwFlags)
        return count


class Api:
    def __init__(self, user32):
        self.user32 = user32


def real_input(monkeypatch, fail_move=False):
    """SendInput is the model's: the button events it takes, and move_mouse (which also uses it) logs the moves."""
    user32, log = User32(), []
    monkeypatch.setattr(measure, "api", lambda: Api(user32))

    def move(points, pause=0.2):
        log.append(("move", [tuple(p) for p in points], pause))
        user32.sent.append("moves")
        if fail_move and len(points) > 1:
            raise RuntimeError("a move failed")
        return [{"asked": list(p), "sent": 1, "cursor": list(p)} for p in points]

    monkeypatch.setattr(measure, "move_mouse", move)
    return user32, log


def test_a_drag_is_sendinput_a_move_to_the_box_left_down_twelve_moves_with_a_pause_after_each_a_hold_and_left_up(monkeypatch):
    user32, log = real_input(monkeypatch)
    result = measure.drag_mouse(SOURCE, FRAME_TARGET)
    assert user32.sent == ["moves", measure.MOUSEEVENTF_LEFTDOWN, "moves", measure.MOUSEEVENTF_LEFTUP] == ["moves", 0x2, "moves", 0x4]
    assert log[0] == ("move", [SOURCE], 0.2)
    path = log[1][1]
    assert len(path) == 12 == surfaces.DRAG_STEPS and path[-1] == FRAME_TARGET and path[0] != SOURCE
    assert log[1][2] == surfaces.DRAG_STEP_PAUSE == 0.1 and surfaces.DRAG_DOWN_PAUSE > 0 and surfaces.DRAG_HOLD > 0
    assert result["down_sent"] == 1 and result["up_sent"] == 1 and result["cursor_at_up"] == list(FRAME_TARGET) and len(result["moves"]) == 12


def test_the_left_button_goes_up_even_when_a_move_raised(monkeypatch):
    user32, _ = real_input(monkeypatch, fail_move=True)
    with pytest.raises(RuntimeError):
        measure.drag_mouse(SOURCE, FRAME_TARGET)
    assert user32.sent[-1] == measure.MOUSEEVENTF_LEFTUP, "the button is not left down"


def test_the_drag_waits_between_the_button_down_and_the_first_move_and_holds_on_the_target_before_it_goes_up(monkeypatch):
    sleeps = []
    real_input(monkeypatch)
    own_time(monkeypatch, measure, sleep=lambda seconds: sleeps.append(seconds))
    measure.drag_mouse(SOURCE, TOP_TARGET)
    assert sleeps == [surfaces.DRAG_DOWN_PAUSE, surfaces.DRAG_HOLD], sleeps


def test_the_path_is_a_straight_line_of_evenly_spaced_points_that_ends_on_the_target():
    path = surfaces.drag_path((60, 130), (300, 305), 12)
    assert path[-1] == (300, 305) and len(path) == 12
    assert path[0] == (80, 145) and path[5] == (180, 218)
    assert surfaces.drag_path((0, 0), (10, 0), 5) == [(2, 0), (4, 0), (6, 0), (8, 0), (10, 0)]


def test_the_step_sends_no_synthesized_event_no_marionette_action_and_no_juggler_call():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    start = source.index("    def drag_events(")
    drag_code = source[start:source.index("    def iframes(", start)] + source[source.index("def drag_mouse("):source.index("def press(")]
    for forbidden in ("synthesize", "perform_actions", "WebDriver:PerformActions", "juggler", "Juggler", "dispatchEvent", "DragEvent("):
        assert forbidden not in drag_code, forbidden
    assert "mouse_button(MOUSEEVENTF_LEFTDOWN)" in drag_code and "mouse_button(MOUSEEVENTF_LEFTUP)" in drag_code
    assert "SendInput" in source[source.index("def mouse_button("):source.index("def click(")]


# ---------------------------------------------------------------------------- the points


def test_the_points_are_the_middles_of_the_dragged_box_the_frame_s_target_and_the_drop_box_from_the_browser_at_the_window_scale():
    assert surfaces.drag_points(CHROME, NATIVE, RECTS) == {"source": SOURCE, "frame": FRAME_TARGET, "top": TOP_TARGET}
    scaled = surfaces.drag_points(dict(CHROME, devicePixelRatio=1.5, browser={"x": 0, "y": 56.667, "width": 1, "height": 1}), NATIVE, RECTS)
    assert scaled["source"] == (90, round((56.667 + 45) * 1.5)) and scaled["frame"] == (450, round((56.667 + 220) * 1.5))


# ---------------------------------------------------------------------------- the step on a model of the browser


def event(kind, at, point, **kw):
    return dict({"type": kind, "at": at, "under": at, "cx": point[0], "cy": point[1], "sx": point[0] + 8, "sy": point[1] + 72, "buttons": 1,
                 "input": 1, "types": ["text/plain"], "allowed": "copy", "effect": "copy", "cancelled": False, "source_null": False,
                 "trusted": True}, **kw)


PROCESSES = {"fissionAutostart": True, "fissionDecisionStatus": "enabledByDefault", "fissionUserPref": False, "children": 1,
             "browserRemoteType": "webIsolated=http://127.0.0.1",
             "top": {"remoteType": "webIsolated=http://127.0.0.1", "pid": 4141, "uri": "http://127.0.0.1:5001/drag.html"},
             "frame": {"remoteType": "webIsolated=http://localhost", "pid": 4242, "uri": "http://localhost:5002/drag_frame.html"}}


marionette = load_window_geometry("marionette")


class DragClient:
    """Marionette's context is sticky, as the real client's: WebDriver:Navigate is only supported in the content one."""

    def __init__(self, browser):
        self.browser, self.context = browser, "content"

    def set_context(self, context):
        self.context = context

    def navigate(self, url):
        if self.context != "content":
            raise marionette.MarionetteError("WebDriver:Navigate: unsupported operation, Only supported in content context")
        self.browser.log.append(("navigate", url))
        self.browser.top, self.browser.frame = [], []

    def execute_script(self, script, args=None, context=None):
        if context:
            self.set_context(context)
        return (self.browser.chrome if context == "chrome" else self.browser.content)(script, args)

    def execute_async_script(self, script, args=None, context=None):
        return True


class DragBrowser(measure.Session):
    """A Session with no browser and no Windows: the page loads, the mouse does what a real drag does to the events each document hears."""

    def __init__(self, loads=True, ends=True, rect_at=(200, 100), processes=PROCESSES, dragover=4):
        super().__init__(None, Path("."), None, {"drag": DRAG_URL})
        self.client = DragClient(self)
        self.loads, self.ends, self.rect_at, self.processes, self.dragover = loads, ends, rect_at, processes, dragover
        self.log, self.top, self.frame, self.drags = [], [], [], []

    def hwnd(self):
        return 1

    def native(self, hwnd):
        return dict(NATIVE)

    def foreground(self, hwnd):
        self.log.append(("foreground", hwnd))

    def drag_mouse(self, start, end):
        self.drags.append((start, end))
        into_frame = end == FRAME_TARGET
        stop = (300, 220) if into_frame else (80, 260)
        self.top = [event("dragstart", "src", (60, 45)), event("drag", "src", (80, 60)), event("drag", "src", stop)]
        receiver = ([event("dragenter", "target", (100, 120))] + [event("dragover", "target", (100, 120))] * self.dragover
                    + [event("drop", "target", (100, 120))])
        if into_frame:
            self.frame = receiver
        else:
            self.top += [dict(e, at="top_target", under="top_target") for e in receiver]
        if self.ends:
            self.top.append(event("dragend", "src", stop))
        return {"start": {"asked": list(start), "cursor": list(start)}, "down_sent": 1, "moves": [{"asked": [1, 2], "cursor": [1, 2]}] * 12,
                "hold": 0.5, "up_sent": 1, "cursor_at_up": list(end)}

    def chrome(self, script, args=None):
        self.client.context = "chrome"  # a script in the chrome scope leaves the sticky context there, as Marionette does
        if script == measure.CHROME_STATE:
            return dict(CHROME)
        if script == surfaces.DRAG_PROCESSES:
            return self.processes
        raise AssertionError(f"unexpected chrome script {script[:50]!r}")

    def content(self, script, args=None):
        self.client.context = "content"
        if script == surfaces.DRAG_READY:
            return self.loads
        if script == surfaces.DRAG_RECTS:
            return dict(RECTS, frame=dict(RECTS["frame"], x=self.rect_at[0], y=self.rect_at[1]))
        if script == surfaces.DRAG_TOP_EVENTS:
            return json.dumps(self.top)
        if script == surfaces.DRAG_ASK_FRAME:
            return True
        if script == surfaces.DRAG_FRAME_EVENTS:
            return json.dumps(self.frame)
        raise AssertionError(f"unexpected content script {script[:50]!r}")


def test_the_step_is_two_drags_each_on_a_fresh_load_of_the_page_the_first_into_the_frame_of_another_site_and_the_second_into_the_top_document():
    browser = DragBrowser()
    step = browser.drag()
    assert list(step["drops"]) == ["frame", "top"] == list(surfaces.DRAG_DROPS)
    assert browser.drags == [(SOURCE, FRAME_TARGET), (SOURCE, TOP_TARGET)]
    assert [e for e in browser.log if e[0] == "navigate"] == [("navigate", DRAG_URL)] * 2
    assert step["scale"] == 1.0 and step["native"]["window_rect"] == NATIVE["window_rect"]
    assert judge.step_is_complete(step, "drag")


def test_every_navigation_of_the_step_is_in_the_content_context_after_each_chrome_read_and_the_first_one_follows_the_scale_read():
    browser = DragBrowser()
    contexts = []
    navigate = browser.client.navigate
    browser.client.navigate = lambda url: (contexts.append(browser.client.context), navigate(url))[1]
    step = browser.drag()
    assert contexts == ["content", "content"] and sorted(step["drops"]) == ["frame", "top"]
    assert browser.client.context == "content", "the step leaves Marionette in the content context for what follows"


def test_a_navigation_in_the_chrome_context_is_refused_by_the_model_as_marionette_refuses_it():
    browser = DragBrowser()
    browser.chrome(measure.CHROME_STATE)
    assert browser.client.context == "chrome"
    with pytest.raises(marionette.MarionetteError, match="Only supported in content context"):
        browser.client.navigate(DRAG_URL)
    browser.navigate(DRAG_URL)  # the session's own navigation goes to the content context first
    assert browser.client.context == "content" and ("navigate", DRAG_URL) in browser.log


def test_a_chrome_read_that_raised_still_leaves_the_content_context():
    browser = DragBrowser()
    with pytest.raises(AssertionError):
        browser.chrome_read("not a script the model knows")
    assert browser.client.context == "content"


def test_each_drop_keeps_the_events_whole_the_summary_the_counts_the_dragend_point_and_the_process_of_the_top_and_of_the_frame():
    drops = DragBrowser().drag()["drops"]
    drop = drops["frame"]
    assert drop["raw"]["top"][0]["type"] == "dragstart" and [e["type"] for e in drop["raw"]["frame"]][:2] == ["dragenter", "dragover"]
    assert drop["heard"] == {"top": ["dragstart", "drag", "dragend"], "frame": ["dragenter", "dragover", "drop"]}
    assert drop["summary"]["top"]["repeated"]["drag"]["count"] == 2 and drop["summary"]["frame"]["repeated"]["dragover"]["count"] == 4
    assert drop["dragend"] == {"client": [300, 220], "screen": [308, 292]} and drop["summary"]["end_minus_last"] == [0, 0]
    assert drop["processes"]["fissionAutostart"] is True and drop["processes"]["frame"]["remoteType"] == "webIsolated=http://localhost"
    assert drop["processes"]["top"]["remoteType"] != drop["processes"]["frame"]["remoteType"] and drop["out_of_process"] is True
    assert drop["processes_after"] == drop["processes"] and drop["escape_sent"] is None
    top = drops["top"]
    assert top["heard"]["frame"] == [] and "drop" in top["heard"]["top"] and top["dragend"]["client"] == [80, 260]


def test_a_frame_in_the_process_of_the_top_document_is_recorded_as_not_out_of_process():
    same = dict(PROCESSES, frame=dict(PROCESSES["frame"], pid=PROCESSES["top"]["pid"]))
    assert DragBrowser(processes=same).drag()["drops"]["frame"]["out_of_process"] is False
    assert drag_record.out_of_process({"top": {"pid": None}, "frame": {"pid": 5}}) is None
    assert drag_record.out_of_process({}) is None


def test_esc_is_sent_when_the_os_drag_loop_is_still_running_after_the_button_is_up_and_the_record_says_so(monkeypatch):
    pressed = []
    monkeypatch.setattr(measure, "press", lambda chord, pause=0.1: pressed.append(tuple(chord)) or [1, 1])
    step = DragBrowser(ends=False).drag()
    assert pressed == [(surfaces.VK_ESCAPE,)] * 2
    assert all(drop["escape_sent"] == [1, 1] and drop["dragend"] is None for drop in step["drops"].values())
    pressed.clear()
    DragBrowser().drag()
    assert pressed == [], "no Esc when dragend is heard"


def test_a_drag_that_never_started_is_a_record_with_no_events_and_sends_no_esc(monkeypatch):
    class Still(DragBrowser):
        def drag_mouse(self, start, end):
            self.top, self.frame = [], []
            return {"down_sent": 1, "up_sent": 1, "moves": [], "cursor_at_up": list(end)}

    monkeypatch.setattr(measure, "press", lambda chord, pause=0.1: pytest.fail("Esc sent"))
    drop = Still().drag()["drops"]["frame"]
    assert drop["heard"] == {"top": [], "frame": []} and drop["dragend"] is None and drop["summary"]["end_minus_last"] is None


def test_a_page_that_did_not_load_or_a_frame_not_where_the_twin_has_it_is_not_possible_with_that_reason():
    for browser, reason in ((DragBrowser(loads=False), "did not load"), (DragBrowser(rect_at=(210, 100)), "not at [200, 100]")):
        steps = browser.surface(("drag",), lambda browser=browser: (browser.drag(),))
        assert list(steps) == ["drag"] and reason in steps["drag"]["not_possible"]
        assert browser.drags == []


def test_no_drag_page_served_is_not_possible():
    browser = DragBrowser()
    browser.urls = {}
    assert "no drag page" in browser.surface(("drag",), lambda: (browser.drag(),))["drag"]["not_possible"]


# ---------------------------------------------------------------------------- the summary


def test_the_summary_keeps_each_event_once_in_order_counts_the_repeated_ones_and_gives_the_screen_relation():
    top = [event("dragstart", "src", (60, 45)), event("drag", "src", (70, 50)), event("drag", "src", (90, 60)), event("dragend", "src", (92, 61))]
    frame = [event("dragenter", "target", (10, 20), sx=300, sy=400), event("dragover", "target", (10, 20), sx=300, sy=400),
             event("dragover", "target", (11, 21), sx=301, sy=401)]
    s = drag_record.summary(top, frame)
    assert [e["type"] for e in s["top"]["once"]] == ["dragstart", "dragend"] and s["top"]["repeated"]["drag"]["count"] == 2
    assert s["top"]["repeated"]["drag"]["first"]["cx"] == 70 and s["top"]["repeated"]["drag"]["last"]["cx"] == 90
    assert s["top"]["repeated"]["dragover"] == {"count": 0}
    assert s["frame"]["repeated"]["dragover"]["count"] == 2 and s["frame"]["repeated"]["dragover"]["at"] == ["target"]
    assert s["end_minus_last"] == [2, 1] and s["screen_origin"] == [8, 72]
    assert s["top"]["once"][0]["rel"] == [0, 0] and s["frame"]["once"][0]["rel"] == [300 - 10 - 8, 400 - 20 - 72]
    assert drag_record.heard(top + frame) == ["dragstart", "drag", "dragenter", "dragover", "dragend"]


def test_an_event_without_a_field_the_page_must_record_is_an_error_not_a_blank():
    bad = event("dragstart", "src", (1, 2))
    del bad["input"]
    with pytest.raises(ValueError, match="no input"):
        drag_record.summary([bad], [])


# ---------------------------------------------------------------------------- the judge and the launch


def test_the_chrome_script_reads_fission_and_both_process_types_and_the_launch_turns_nothing_off():
    for needle in ("Services.appinfo.fissionAutostart", "fissionDecisionStatusString", "domProcess.remoteType", "g.osPid",
                   "bc.children[0]", "gBrowser.selectedBrowser"):
        assert needle in surfaces.DRAG_PROCESSES, needle
    for name in ("measure.py", "run_scale.py"):
        source = (HERE / name).read_text(encoding="utf-8").lower()
        assert "fission.autostart" not in source and "force_enable_fission" not in source and "disable_fission" not in source, name
    assert measure.user_js({"marionette.port": 2828}) == 'user_pref("marionette.port", 2828);\n'
    assert measure.launch_command(Path("firefox.exe"), Path("p"), "http://x/")[1:5] == ["-no-remote", "-profile", "p", "-marionette"]


def test_drag_runs_last_after_zoom_and_only_when_asked():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    zoom_at = source.index('if "zoom" in steps_wanted:')
    drag_at = source.index('if "drag" in steps_wanted:')
    assert zoom_at < drag_at < source.index("client.delete_session()")
    assert 'steps.update(session.surface(("drag",), lambda: (session.drag(),)))' in source
    assert "drag=surfaces.drag_url(server.port, cross.port)" in source


def test_the_judge_prints_each_drop_with_fission_the_processes_the_counts_and_the_events():
    lines = judge.drag_lines("drag", DragBrowser().drag())
    text = "\n".join(lines)
    assert "drag frame drop: fission autostart True (decision enabledByDefault, user pref False)" in text
    assert "top webIsolated=http://127.0.0.1 pid 4141" in text and "frame webIsolated=http://localhost pid 4242" in text
    assert "frame out of process True" in text and "dragover count top 0 frame 4" in text and "drag count 2" in text
    assert "drag top drop real mouse: points" in text and "down sent 1 up sent 1 12 moves" in text
    assert any(line.startswith("    drag frame drop frame dragenter: at target") for line in lines)
    assert any(line.startswith("    drag frame drop top dragend: at src") for line in lines)
