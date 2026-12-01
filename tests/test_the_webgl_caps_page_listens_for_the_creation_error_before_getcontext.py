"""The WebGL caps page records why a context was refused, and reads what host-gate-2 reads of one that was made.

captures/pages/webgl-caps-1.html makes a canvas for 'webgl' and for 'webgl2'. A context that cannot be made (WebGL2 on a
runner whose adapter Firefox blocks) tells why only in the `statusMessage` of the `webglcontextcreationerror` event of its
canvas, and an event that is attached after getContext has already been dispatched is never seen. Held here, on the page
itself (no browser starts):

  * the listener is attached before the getContext call of the same canvas, and its statusMessage is recorded;
  * both versions are read, a context that is null is an entry of the result and not a missing one;
  * the reads are those of the glAll probe of host-gate-2.html (parameters of every constant, extensions, each extension's
    parameters, the six precisions of both stages, the context attributes, the unmasked vendor and renderer), with
    OVR_multiview2 MAX_VIEWS_OVR read after getExtension;
  * the result is POSTed to the capture server under the page's query.

The checker is tested on a page whose listener comes after getContext first: a check that has only ever said "fine" is not
known to say anything else.
"""
from __future__ import annotations

import re

import pytest

from _retail_scripts import ROOT

pytestmark = pytest.mark.unit

PAGE = ROOT / "captures" / "pages" / "webgl-caps-1.html"
HOST_GATE = ROOT / "captures" / "pages" / "host-gate-2.html"
TEXT = PAGE.read_text(encoding="utf-8")

LISTENER = "addEventListener('webglcontextcreationerror'"
GET_CONTEXT = "canvas.getContext(version)"
#: Each read the page makes, as the call that makes it.
READS = ("getParameter(", "getSupportedExtensions()", "getExtension(", "getShaderPrecisionFormat(", "getContextAttributes()",
         "getExtension('WEBGL_debug_renderer_info')", "UNMASKED_VENDOR_WEBGL", "UNMASKED_RENDERER_WEBGL")


def problems_of(text: str) -> list:
    """What is wrong with a version of the page, as sentences."""
    out = []
    listener, get_context = text.find(LISTENER), text.find(GET_CONTEXT)
    if listener < 0:
        out.append("no listener for webglcontextcreationerror")
    if get_context < 0:
        out.append("no getContext(version) call")
    if 0 <= get_context < listener:
        out.append("the listener is attached after getContext")
    if listener >= 0 and "statusMessage" not in text[listener:listener + 300]:
        out.append("the listener does not record statusMessage")
    if "['webgl', 'webgl2']" not in text:
        out.append("the page does not read both 'webgl' and 'webgl2'")
    for read in READS:
        if read not in text:
            out.append(f"the page does not make the read {read}")
    for token in ("OVR_multiview2", "MAX_VIEWS_OVR", "0x9631"):
        if token not in text:
            out.append(f"{token} is not read")
    if "fetch('/result' + location.search" not in text:
        out.append("the page does not POST its result to /result under its query")
    return out


def test_the_listener_is_attached_before_getcontext_and_records_the_status_message():
    assert problems_of(TEXT) == []
    assert TEXT.index(LISTENER) < TEXT.index(GET_CONTEXT)


def test_a_page_that_attaches_the_listener_after_getcontext_is_refused():
    moved = re.sub(r"  canvas\.addEventListener\('webglcontextcreationerror'.*\n", "", TEXT)
    assert moved != TEXT
    late = moved.replace("  await pause(100);", "  canvas.addEventListener('webglcontextcreationerror', e => creationErrors.push(e.statusMessage));\n  await pause(100);")
    assert "the listener is attached after getContext" in problems_of(late)
    assert "no listener for webglcontextcreationerror" in problems_of(moved)


def test_a_page_that_does_not_record_the_status_message_is_refused():
    assert "the listener does not record statusMessage" in problems_of(TEXT.replace("e.statusMessage", "e.type"))


def test_a_context_that_is_null_is_an_entry_of_the_result_with_its_creation_errors():
    assert "creation_errors: creationErrors" in TEXT and "if (!out.context) return out;" in TEXT
    assert "result.contexts[version] = await capsOf(version)" in TEXT


def test_the_page_waits_for_the_event_before_it_reads_the_context():
    assert TEXT.index("await pause(100)") > TEXT.index(GET_CONTEXT) and TEXT.index("await pause(100)") < TEXT.index("if (!out.context)")


def test_the_precisions_and_the_extension_reads_are_those_of_the_host_gate_probe():
    host = HOST_GATE.read_text(encoding="utf-8")
    assert "['VERTEX_SHADER', 'FRAGMENT_SHADER']" in host and "['VERTEX_SHADER', 'FRAGMENT_SHADER']" in TEXT
    lows = "['LOW_FLOAT', 'MEDIUM_FLOAT', 'HIGH_FLOAT', 'LOW_INT', 'MEDIUM_INT', 'HIGH_INT']"
    assert lows in host and lows in TEXT
    assert "/^[A-Z0-9_]+$/" in host and "/^[A-Z0-9_]+$/" in TEXT
    assert "Object.getOwnPropertyNames(proto.constructor)" in TEXT and "for (const k in o)" in TEXT


def test_max_views_ovr_is_read_after_getextension_of_ovr_multiview2():
    block = TEXT[TEXT.index("const o = gl.getExtension(name)"):TEXT.index("const precisions")]
    assert "OVR_multiview2" in block and "MAX_VIEWS_OVR" in block and "gl.getParameter(value)" in block
    assert "const MAX_VIEWS_OVR = 0x9631;" in TEXT


def test_the_page_makes_no_request_but_its_result():
    assert re.findall(r"fetch\(([^,)]*)", TEXT) == ["'/result' + location.search"]
