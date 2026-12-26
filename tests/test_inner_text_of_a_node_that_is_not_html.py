"""``inner_text()`` of an element that is not HTML is refused as Playwright refuses it, instead of answering nothing.

``innerText`` is a property of ``HTMLElement`` only: on an SVG or a MathML element it is ``undefined``, so ``inner_text()`` answered ``None``
and said nothing. The server of Playwright raises ``Node is not an HTMLElement`` (``server/frames.ts``, ``innerText``; the element handle
goes through the same function). ``all_inner_texts()`` is ``e.innerText`` mapped over the matches by its client, and answers ``None`` for
such a match: it stays as it was.

The script each read sends is run in node against elements of the three namespaces.
"""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from invisible_core.juggler.injected import InjectedScript

NODE = shutil.which("node")

PAGE = r"""
const elements = {
  html: { namespaceURI: 'http://www.w3.org/1999/xhtml', innerText: 'Hello' },
  svg: { namespaceURI: 'http://www.w3.org/2000/svg' },
  mathml: { namespaceURI: 'http://www.w3.org/1998/Math/MathML' },
};
const injected = {
  parseSelector: (selector) => selector,
  querySelector: (selector) => elements[selector],
  querySelectorAll: () => Object.values(elements),
  createStacklessError: (message) => new Error(message),
};
globalThis.document = {};
const args = ARGUMENTS.map((a) => (a && a.objectId ? elements[a.objectId] : a));
let out;
try { out = { value: eval('(' + DECLARATION + ')')(injected, ...args) }; } catch (e) { out = { error: e.message }; }
console.log(JSON.stringify(out));
"""


class _Sent:
    """What a read would send to the frame, kept instead of sent."""

    _check_read = InjectedScript._check_read

    def call(self, frame_id, declaration, *arguments, **kwargs):
        self.declaration, self.arguments = declaration, arguments


def answer(read, *args) -> dict:
    """What the page answers to one read of the package: `{"value": ...}`, or `{"error": message}`."""
    assert NODE, "node is not on PATH"
    sent = _Sent()
    read(sent, "frame", *args)
    page = f"const DECLARATION = {json.dumps(sent.declaration)}; const ARGUMENTS = {json.dumps(list(sent.arguments))};{PAGE}"
    done = subprocess.run([NODE, "-"], input=page, capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(done.stdout)


REFUSED = {"error": "Node is not an HTMLElement"}


@pytest.mark.parametrize("element", ["svg", "mathml"])
def test_the_inner_text_of_a_handle_that_is_not_html_is_refused(element):
    assert answer(InjectedScript.read, element, "innerText") == REFUSED


@pytest.mark.parametrize("element", ["svg", "mathml"])
def test_the_inner_text_of_a_selector_that_is_not_html_is_refused(element):
    assert answer(InjectedScript.read_match, element, "innerText") == REFUSED


def test_the_inner_text_of_an_html_element_is_read():
    assert answer(InjectedScript.read, "html", "innerText") == {"value": "Hello"}
    assert answer(InjectedScript.read_match, "html", "innerText") == {"value": {"found": True, "value": "Hello"}}


def test_the_inner_texts_of_every_match_answer_none_for_a_node_that_has_none():
    assert answer(InjectedScript.read_all, "*", "innerText") == {"value": ["Hello", None, None]}
