"""``content()`` returns the document with its root element, as upstream Playwright does.

``Element.getHTML`` serialises only what is inside the element, so the answer lost ``<html ...>`` and its attributes.
The script ``content()`` sends is run in node against a small document with the two serialisations of the DOM standard.
"""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from invisible_core.juggler.injected import InjectedScript

NODE = shutil.which("node")

PAGE = r"""
const inner = '<head></head><body><p>x</p><div id="h"></div></body>';
const shadow = '<head></head><body><p>x</p><div id="h"><template shadowrootmode="closed">s</template></div></body>';
const root = {
  nodeName: 'HTML',
  get outerHTML() { return '<html lang="it">' + inner + '</html>'; },
  cloneNode: () => { throw new Error("a clone in the page's document runs the page's constructor"); },
  getHTML: () => shadow,
};
// What the utility world answers: an open root on the getter, a closed one only in closedShadowRoots().
const aRoot = { querySelectorAll: () => [] };
const host = { shadowRoot: WITH_SHADOW === true ? aRoot : null };
let asked = 0;
globalThis.closedShadowRoots = () => { asked++; return new Map(WITH_SHADOW === 'closed' ? [[host, aRoot]] : []); };
const inert = { importNode: () => ({ outerHTML: '<html lang="it"></html>' }) };
globalThis.document = { doctype: {}, documentElement: root, querySelectorAll: () => [host],
  contentType: 'text/html', implementation: { createHTMLDocument: () => inert } };
globalThis.XMLSerializer = class { serializeToString() { return '<!DOCTYPE html>'; } };
console.log(JSON.stringify(eval(SCRIPT)));
if (asked !== 1) throw new Error(`closedShadowRoots() asked ${asked} times in one walk`);
"""


class _Sent:
    def evaluate(self, frame_id, script):
        return script


def content_of_a_page(with_shadow) -> str:
    assert NODE, "node is not on PATH"
    script = InjectedScript.content(_Sent(), "frame")
    page = f"const WITH_SHADOW = {json.dumps(with_shadow)}; const SCRIPT = {json.dumps(script)};{PAGE}"
    done = subprocess.run([NODE, "-"], input=page, capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(done.stdout)


@pytest.mark.parametrize("with_shadow, host", [
    (False, '<div id="h"></div>'),
    (True, '<div id="h"><template shadowrootmode="closed">s</template></div>'),
    ("closed", '<div id="h"><template shadowrootmode="closed">s</template></div>'),
], ids=["no-shadow-root", "a-shadow-root", "a-closed-shadow-root"])
def test_the_content_has_the_root_element_and_its_attributes(with_shadow, host):
    assert content_of_a_page(with_shadow) == (
        f'<!DOCTYPE html><html lang="it"><head></head><body><p>x</p>{host}</body></html>')
