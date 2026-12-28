"""The protocol mirror (`invisible_core.juggler.protocol`), without a browser.

The mirror is GENERATED from the `Protocol.js` inside the shipped engine
(`python -m invisible_core.juggler._gen_protocol`), and the engine enforces it
as a CLOSED WORLD: an undeclared command or field is not ignored, it is
REJECTED, at runtime. These tests read the mirror and the client that writes
to it. What ties the mirror to the engine is `--check` against the pinned
binary, run where the binary is - the Playwright wrapper's e2e job - and so are
the tests that talk to a real browser over the pipe.

Until 38.34.0 these lived three times, in each wrapper's own copy of the
client; the selenium and puppeteer copies were a command behind (decision D85).
"""
from __future__ import annotations

import pytest

from invisible_core.juggler.protocol import COMMANDS, EVENTS

pytestmark = pytest.mark.unit


def test_the_generated_protocol_has_the_five_domains():
    """If the generator ingests a wrong Protocol.js, the count moves."""
    domains = {n.split(".")[0] for n in COMMANDS}
    assert domains == {"Browser", "Page", "Network", "Runtime", "Heap"}
    # ⛔ THESE TWO NUMBERS WERE 71 AND 34 WHILE THE PINNED ENGINE ALREADY
    # DECLARED 75 AND 35, and this test was green the whole time: it fixes
    # the count of the mirror, not the mirror's agreement with the engine, so
    # a mirror that stops being regenerated stays "right" forever. The four
    # commands it lacked (`Network.getResponseBody`, the three screencast
    # ones) and the one event were shipped by the engine and never mirrored.
    # What ties the mirror to the engine is `python -m invisible_core.juggler._gen_protocol --check`
    # against the pinned binary, run where the binary is - the e2e job.
    # 77 since the engine stopped building input events: the one command that
    # did (`Page.dispatchTrustedInputEvents`) is gone, and `Page.selectOptions`
    # and `Page.setUserInput` commit the value through Firefox's own path.
    # 78 since firefox-37 (`Browser.setServiceWorkersBlocked`). The selenium
    # and puppeteer copies of this mirror were a command behind the wrapper's
    # until all three came from the core.
    # 77 since firefox-39: `Page.pointerLanded` left, because where an event
    # landed now comes back with its own dispatch (`landsOn`). [B230]
    # 79 since firefox-44: `Page.elementAtom` (Firefox's own WebDriver atoms,
    # run against the page through an Xray) and `Page.title` (read in the
    # parent), both for invisible_selenium.
    # 80 since firefox-62: `Page.getFrameOrigin` (where the viewport of a frame
    # starts in the main frame's, across processes; the hit-target check).
    # 81 since the proxy handshake: `Browser.setNoBrowserProxy`, the explicit "this session has no proxy" that the
    # Juggler waits for (with `Browser.setBrowserProxy`) before it lets a proxied channel start.
    # 82 since firefox-63: `Page.addBinding` (a binding of one page, for page.expose_function); the published firefox-63 declares it.
    # 83 since persona-live: `Browser.applyPersonaLive` (the change of the persona file reaches the engine in one message: the fields of the
    # contexts and the prefs of a closed list); the engine declares it in Protocol.js and the mirror is regenerated from it.
    # 84 since `Browser.getLocalStorage` (firefox-78): the localStorage of the origins no page of the context shows any more, read in
    # the parent for `storage_state`.
    # 85 since `Browser.setLocalStorage` (firefox-78): the storage of origins cleared and written from the parent, for
    # `set_storage_state` and `new_context(storage_state=...)`.
    # 86 since `Page.clickLandedOn`: after a press that does not say where it landed, the client asks the page.
    # 89 since the exposed function is made on the privileged side of the engine, with no script of the client in the page:
    # `Runtime.deliverBindingResult` (the answer of a call, as a value) and `removeBinding` on `Browser` and on `Page`.
    # 90 since `Runtime.ensureExecutionContext` (firefox-80): a world of a frame is made when the client first asks for it.
    # 93 since the requests of a page are observed only while somebody listens (firefox-80): `Browser.setListenedEvents`,
    # `Page.setListenedEvents` and `Page.takePastRequests`.
    # 94 since what the documents of a page logged before the agents listened is said on request (firefox-80):
    # `Page.takePastMessages`.
    # 95 since `Page.setEarlySignals` (firefox-80): a wait on the commit or on DOMContentLoaded is told at once.
    assert len(COMMANDS) == 95, "commands: %d" % len(COMMANDS)
    assert len(EVENTS) == 35, "events: %d" % len(EVENTS)


def test_the_commands_the_client_will_use_are_declared():
    """The browser enforces the schema as a CLOSED WORLD: an undeclared
    command does not degrade, it REJECTS. These are the ones on the
    minimum path."""
    for name in ("Browser.enable", "Browser.createBrowserContext",
                 "Browser.newPage", "Page.navigate", "Runtime.evaluate",
                 "Browser.setServiceWorkersBlocked",
                 # How a picked value, an option and a file reach a control:
                 # through Firefox's own user paths, which fire the events.
                 "Page.setUserInput", "Page.selectOptions",
                 "Page.setFileInputFiles",
                 # Selenium's text, is_displayed and title, as Marionette
                 # answers them (firefox-44).
                 "Page.elementAtom", "Page.title"):
        assert name in COMMANDS, name
    # Where a click or a hover LANDED comes back with the dispatch, for the
    # events that name their element (firefox-39, [B230]); the separate
    # question it replaced is gone, and a client still asking it would be
    # refused at the first click.
    assert "landsOn" in COMMANDS["Page.dispatchMouseEvent"]["params"]["fields"]
    assert "Page.pointerLanded" not in COMMANDS
    # The engine no longer builds `input`/`change` itself: a client still
    # asking for them would be refused at the first `select_option`.
    assert "Page.dispatchTrustedInputEvents" not in COMMANDS


_PROXY_COMMANDS = ("Browser.setBrowserProxy", "Browser.setContextProxy", "Browser.setNoBrowserProxy")
_FORM = {"k": "Enum", "values": ["accepted", "refused", "unmeasured"]}


def test_the_three_proxy_commands_declare_the_road_of_the_exit():
    """The proxy declaration carries the ROAD of the exit the core measured (`Exit.to_road`): a required field `road`, the one type
    `browserTypes.Road`. The engine is a closed world, so a command sent without `road`, or with it incomplete, is REFUSED. Changed
    with the schema of the engine (Protocol.js: `browserTypes.Road` and the three commands): the field `udp` (an optional enum of
    `coherent`, `no`, `unmeasured`) is now `road.exit.udp`, an enum of `whole`, `none`. Each form writes its enum inline, with no
    alias of its own, so the generator of a published core reads the protocol: same fields, same values, no `ref` on a form.
    `exit.v6` is the IPv6 address of the exit the core measured (a string), or null for an exit without IPv6: not a boolean."""
    road = {"k": "Object", "ref": "browserTypes.Road", "fields": {
        "forms": {"k": "Object", "fields": {"name": _FORM, "address": _FORM, "port_80": _FORM}},
        "exit": {"k": "Object", "fields": {"v4": {"k": "Boolean"}, "v6": {"k": "Nullable", "of": {"k": "String"}},
                                           "udp": {"k": "Enum", "values": ["whole", "none"]}}}}}
    for name in _PROXY_COMMANDS:
        assert COMMANDS[name]["params"]["fields"]["road"] == road, name
    assert len(COMMANDS) == 95, "the field adds no command"


def test_no_proxy_command_declares_udp_v4_or_v6_apart_from_the_road():
    """The three fields that used to travel beside the proxy (`udp` on the two proxy commands, `v6` and `v4` on the context's) are
    the `road` now, one fact in one place: the engine is a closed world, so one of them sent beside the road would be refused, and
    `Browser.setNoBrowserProxy` takes the road alone. Changed with the schema of the engine (Protocol.js, the same three commands)."""
    for name in _PROXY_COMMANDS:
        fields = COMMANDS[name]["params"]["fields"]
        for old in ("udp", "v4", "v6"):
            assert old not in fields, "%s still declares %s" % (name, old)
    assert set(COMMANDS["Browser.setNoBrowserProxy"]["params"]["fields"]) == {"road"}


def test_every_protocol_name_this_package_writes_is_declared():
    """⛔ A COMMAND THE ENGINE NO LONGER HAS IS FOUND HERE, NOT IN A BROWSER.

    The mirror is regenerated from the shipped engine; the code that calls it
    is not. When `Page.dispatchTrustedInputEvents` left the engine, the mirror
    lost it and `actions.py` still sent it: nothing in the default selection
    noticed, and the first `select_option` against the new engine failed. So
    every `"Domain.name"` literal in the package must be a command or an event
    of the mirror. The known-bad input: put that old name back in a `send`.
    """
    import pathlib
    import re

    import invisible_core.juggler as juggler

    pattern = re.compile(
        r"""["']((?:Browser|Page|Network|Runtime|Heap)\.[a-z]\w*)["']""")
    root = pathlib.Path(juggler.__file__).parent
    unknown = {}
    for source in sorted(root.rglob("*.py")):
        if source.name in ("protocol.py", "_gen_protocol.py"):
            continue
        for name in pattern.findall(source.read_text(encoding="utf-8")):
            if name not in COMMANDS and name not in EVENTS:
                unknown.setdefault(name, []).append(source.name)
    assert not unknown, "not in the protocol mirror: %r" % unknown


def test_the_mirror_check_sees_every_drift_and_no_checkout():
    """`_gen_protocol --check` is what ties the mirror to the engine, and its
    selftest is what says the check works: every known-bad mutation of
    Protocol.js must move the body, and the cases that are not a drift (another
    source path, a reformat, a comment, the same mirror checked out with CRLF)
    must not.

    ⛔ The selftest existed and NOTHING RAN IT, which is how a byte comparison
    that said DRIFT on every Windows checkout of an aligned mirror went unseen
    (2026-10-17, the firefox-49 candidate). It runs here, on the Protocol.js of
    the engine the seal pins, read at its commit (`tests/_engine_source.py`).
    """
    from _engine_source import EngineSource

    from invisible_core.juggler import _gen_protocol

    source = EngineSource.pinned()
    if source.unavailable() is not None:
        pytest.skip(source.unavailable())
    text = source.show("juggler/protocol/Protocol.js")
    assert text, "the pinned engine has no juggler/protocol/Protocol.js"
    assert _gen_protocol._selftest(text) == 0


def test_every_type_uses_only_the_eight_known_combinators():
    """A new combinator in Protocol.js must make the generator REJECT,
    not slip through unnoticed.

    ⛔ The set below holds NINE names for eight combinators: `Object` is
    not a `t.` combinator, it is the structural kind the generator emits
    for a brace literal. The count in the function name is the number of
    things `PrimitiveTypes.js` declares and we accept, which is what a
    reader of this test cares about.
    """
    known = {"String", "Number", "Boolean", "Any", "Enum",
             "Nullable", "Optional", "Array", "Object"}
    seen: set = set()
    visited = 0

    def walk(t):
        nonlocal visited
        if not isinstance(t, dict):
            return
        visited += 1
        seen.add(t.get("k"))
        if "of" in t:
            walk(t["of"])
        for v in (t.get("fields") or {}).values():
            walk(v)

    for spec in COMMANDS.values():
        walk(spec.get("params"))
        walk(spec.get("returns"))
    for spec in EVENTS.values():
        walk(spec)
    # ⛔ THE COVERAGE ASSERTION COMES FIRST, and it exists because this
    # test nearly went blind in silence. The walk recurses through the keys
    # `of` and `fields`; when those two were renamed from `di` and `campi`,
    # `walk` stopped descending and `seen` collapsed to the handful of
    # top-level kinds - while the assertion below still PASSED, because a
    # smaller set is still a subset. A gate that checks less and says the
    # same thing is worse than one that fails.
    assert visited > 400, (
        "the walk only visited %d type nodes: it is not descending any "
        "more, so the assertion below proves almost nothing" % visited)
    assert seen <= known, "unexpected combinators: %s" % (seen - known)


def test_the_header_of_the_mirror_counts_what_the_mirror_holds():
    """The header is written by the generator from the same Protocol.js as the body; a header that disagrees with the body is a
    mirror edited by hand (63.66.0 said 81 commands over a body of 82, and the e2e job's `--check` against the pinned engine was
    red: DRIFT)."""
    import re

    from invisible_core.juggler import protocol

    found = re.search(r"Commands: (\d+)\s+Events: (\d+)", protocol.__doc__)
    assert found, "the header has no counts"
    assert (int(found.group(1)), int(found.group(2))) == (len(COMMANDS), len(EVENTS))


def test_the_frame_origin_keeps_the_type_reference_of_its_optional_points():
    """`Page.getFrameOrigin` returns `ex` and `ey` as `t.Optional(pageTypes.DOMPoint)`: the generator writes the reference
    (`ref`) on the object the Optional wraps, and the mirror of 63.66.0, written by hand, did not."""
    returns = COMMANDS["Page.getFrameOrigin"]["returns"]["fields"]
    for name in ("ex", "ey"):
        assert returns[name]["k"] == "Optional"
        assert returns[name]["of"].get("ref") == "pageTypes.DOMPoint", returns[name]
