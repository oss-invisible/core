"""The walks of the injected script reach closed shadow roots, with one question per synchronous walk.

The engine's ``shadowRoot`` getter is Mozilla's: null on a closed root, in the utility world too. That world has two
functions of its own (juggler, content/FrameTree.js): ``closedShadowRoots()``, a Map of host to root of the closed roots
connected in the document, and ``openOrClosedShadowRoot(element)``. The bundle is run in node against a small DOM with
those two functions, counted: the walks enter open, closed and nested roots and never a widget's; the Map is asked once
for all the walks of one task and again in the next; a walk that starts in a detached tree asks element by element.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

from invisible_core.juggler import injected as _injected

BUNDLE = pathlib.Path(_injected.__file__).with_name("injected.js")

NODE = shutil.which("node")

PAGE = r"""
const vm = require('vm');
const fs = require('fs');

class N {
  constructor(type, name, id) { this.nodeType = type; this.nodeName = name; this.id = id; this.childNodes = []; this.parentNode = null; }
  add(...children) { for (const c of children) { c.parentNode = this; this.childNodes.push(c); } return this; }
  get firstChild() { return this.childNodes[0] || null; }
  get nextSibling() { const all = this.parentNode ? this.parentNode.childNodes : []; return all[all.indexOf(this) + 1] || null; }
  get parentElement() { return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null; }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get firstElementChild() { return this.children[0] || null; }
  get nextElementSibling() { const all = this.parentNode ? this.parentNode.children : []; return all[all.indexOf(this) + 1] || null; }
  get isConnected() { let n = this; while (n.parentNode || n.host) n = n.parentNode || n.host; return n === doc; }
  get ownerDocument() { return this === doc ? null : doc; }
  get textContent() { return this.nodeValue; }
  querySelectorAll(css) {
    const found = [];
    const down = n => { for (const c of n.children) { if (css === '*' || c.nodeName === css.toUpperCase()) found.push(c); down(c); } };
    down(this);
    return found;
  }
}
class Element extends N {
  get shadowRoot() { return this.root && this.root.mode === 'open' ? this.root : null; }
  get openOrClosedShadowRoot() { throw new Error('the bundle asks its world, never the element'); }
  get assignedSlot() { return null; }
  getAttribute() { return null; }
}
const doc = new N(9, '#document');
const roots = [];
const el = (name, id, ...children) => new Element(1, name, id).add(...children);
const text = value => Object.assign(new N(3, '#text'), { nodeValue: value });
const span = (id) => el('SPAN', id, text(id + ' '));
function attach(host, mode, ...children) {
  const root = new N(11, '#document-fragment').add(...children);
  Object.assign(root, { host, mode });
  host.root = root;
  roots.push(root);
  return host;
}

const s1 = span('s1'), s2 = span('s2'), s3 = span('s3'), s4 = span('s4'), light = span('light'), w = span('widget');
const nested = attach(el('DIV', 'b'), 'closed', s2);
const open = attach(el('DIV', 'a'), 'open', s1, nested);
const closed = attach(el('DIV', 'c', light), 'closed', s3);
const widget = attach(el('VIDEO', 'v'), 'closed', w);
widget.root.widget = true;
const body = el('BODY', 'body', open, closed, widget);
const html = el('HTML', 'html', body);
doc.add(html);
doc.head = null;
doc.defaultView = { getComputedStyle: () => ({ display: 'inline', visibility: 'visible' }) };
const detached = attach(el('DIV', 'd'), 'closed', s4);

const asked = { map: 0, element: 0 };
const world = vm.createContext({
  module: { exports: {} },
  document: doc,
  Node: { ELEMENT_NODE: 1, TEXT_NODE: 3, COMMENT_NODE: 8, DOCUMENT_NODE: 9, DOCUMENT_FRAGMENT_NODE: 11 },
  Element,
  HTMLInputElement: class {},
  closedShadowRoots: () => {
    asked.map++;
    return new Map(roots.filter(r => r.mode === 'closed' && !r.widget && r.isConnected).map(r => [r.host, r]));
  },
  openOrClosedShadowRoot: element => {
    asked.element++;
    const root = element.root;
    return root && !root.widget ? root : null;
  },
});
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), world);

const ids = found => Array.from(found, n => n.id);
const counts = () => { const now = { ...asked }; asked.map = 0; asked.element = 0; return now; };
const nextTask = () => new Promise(resolve => setImmediate(resolve));
const css = scope => ids(new world.SelectorEvaluatorImpl()._queryCSS({ scope, pierceShadow: true }, 'span'));

(async () => {
  const out = {};
  out.css = [css(doc), counts()];
  await nextTask();
  out.cssNextTask = [css(doc), counts()];
  await nextTask();
  world.getAriaRole = element => element.nodeName === 'SPAN' ? 'x' : null;
  out.oneTask = [
    css(doc),
    ids(world.queryRole(doc, { role: 'x', includeHidden: true }, false)),
    world.elementText(new Map(), body).full,
    ids(world.sortInDOMOrder([s3, s2, s1, light])),
    world.belongsToDisplayNoneOrAriaHiddenOrNonSlotted(light),
    world.belongsToDisplayNoneOrAriaHiddenOrNonSlotted(s3),
    counts(),
  ];
  await nextTask();
  out.detached = [css(detached), world.elementText(new Map(), detached).full, counts()];
  console.log(JSON.stringify(out));
})();
"""


@pytest.fixture(scope="module")
def walked() -> dict:
    assert NODE, "node is not on PATH"
    done = subprocess.run([NODE, "-", str(BUNDLE)], input=PAGE, capture_output=True, text=True, encoding="utf-8",
                          timeout=120)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def test_the_css_walk_enters_closed_and_nested_roots_and_no_widget(walked):
    assert walked["css"][0] == ["light", "s1", "s2", "s3"]


def test_one_walk_asks_for_the_map_once_and_never_element_by_element(walked):
    assert walked["css"][1] == {"map": 1, "element": 0}


def test_the_map_is_asked_again_in_the_next_task(walked):
    assert walked["cssNextTask"] == [["light", "s1", "s2", "s3"], {"map": 1, "element": 0}]


def test_every_walk_of_one_task_shares_one_map(walked):
    css, role, text, ordered, light_hidden, shadow_hidden, asked = walked["oneTask"]
    assert css == ["light", "s1", "s2", "s3"]
    assert sorted(role) == ["light", "s1", "s2", "s3"]
    assert text == "s1 s2 light s3 "
    assert ordered == ["s1", "s2", "light", "s3"]
    assert (light_hidden, shadow_hidden) == (True, False)
    assert asked == {"map": 1, "element": 0}


def test_a_walk_in_a_detached_tree_asks_element_by_element(walked):
    css, text, asked = walked["detached"]
    assert css == ["s4"]
    assert text == "s4 "
    assert asked["map"] == 0 and asked["element"] > 0


def test_the_bundle_reads_the_shadow_root_getter_in_one_place():
    """The aria tree, the accessible name and the hit test go through the same reader as the walks above: a direct
    ``.shadowRoot`` read anywhere else answers null on a closed root."""
    code = [line for line in BUNDLE.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("//")]
    assert [line.strip() for line in code if re.search(r"\.shadowRoot\b", line)] == ["const open = element.shadowRoot;"]
