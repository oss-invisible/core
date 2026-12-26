"""The data the core ships are read by one module, `invisible_core.data` (#419).

A second reader is a second place that decides what a file is: what is checked, whether it is frozen, whether it is
kept in memory. The rule is read from the source of every module of the package: only `data.py` may name the folder
`data/` or its two folders in a path, or take them from itself to read a file.

The reader also asks every file where it comes from, `_meta.source` and `_meta.script` in one form. The files no
script of the repository writes say `"script": null` and why, and they are the closed list below: it only gets
shorter, as their scripts are written.

Known-bad: a data file with no `_meta`, with a null script and no reason or with a sha256, with a script and no sha256.
Known-bad: `Path(__file__).parent / "data" / "screens.json"` in another module; `joinpath("data", "retail")`;
`json.loads((data.MACHINE / "threads.json").read_text())`; `from .data import RETAIL` with an `open` of a file of it.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "invisible_core"
READER = "data.py"
#: The names a path of the data is built from.
FOLDERS = {"data", "machine", "retail", "exit"}
#: The constants of the reader that hold a folder: they go to `read`/`document`, and to nothing else.
HOLDERS = {"DATA", "MACHINE", "RETAIL", "EXIT", "_RETAIL", "_MACHINE"}
#: The data files no script writes. Closed: a new data file comes with its script.
NO_SCRIPT = {"machine/coverage_ladders.json", "machine/webgl_gpu_pool.json", "machine/win_gfx_devices.json"}


def _text(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _named(node):
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None


def problems(source: str) -> list:
    """What in `source` reaches a file of `data/` without the reader: (line, what)."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            sides = (node.left, node.right)
            out += [(node.lineno, "a path with %r" % _text(s)) for s in sides
                    if _text(s) and _text(s).replace("\\", "/").split("/")[0] in FOLDERS]
            out += [(node.lineno, "a path on %s" % _named(s)) for s in sides if _named(s) in HOLDERS]
        elif isinstance(node, ast.Call):
            called = _named(node.func)
            if called in ("joinpath", "join", "Path", "open", "files"):
                out += [(node.lineno, "a path with %r" % _text(a)) for a in node.args
                        if _text(a) and _text(a).replace("\\", "/").split("/")[0] in FOLDERS
                        and not isinstance(getattr(node.func, "value", None), ast.Constant)]
                out += [(node.lineno, "%s of %s" % (called, _named(a))) for a in node.args if _named(a) in HOLDERS]
            if _named(getattr(node.func, "value", None)) in HOLDERS:
                out.append((node.lineno, "%s of a folder of the data" % called))
    return out


def test_only_the_reader_reaches_the_files_of_data():
    modules = sorted(PACKAGE.rglob("*.py"))
    assert PACKAGE / READER in modules
    found = {str(p.relative_to(PACKAGE)): problems(p.read_text(encoding="utf-8"))
             for p in modules if p != PACKAGE / READER}
    assert {name: what for name, what in found.items() if what} == {}


def test_the_reader_is_seen_by_the_same_rule():
    """The rule reads something: the reader itself, which builds the folders, breaks it."""
    assert problems((PACKAGE / READER).read_text(encoding="utf-8"))


@pytest.mark.parametrize("source", [
    'p = Path(__file__).parent / "data" / "screens.json"',
    'p = HERE.joinpath("data", "retail")',
    'p = os.path.join(HERE, "data/machine", "threads.json")',
    'v = json.loads((data.MACHINE / "threads.json").read_text())',
    'v = RETAIL.joinpath("voices.json").read_bytes()',
    'v = open(_RETAIL)',
])
def test_a_second_reader_is_red(source):
    assert problems(source)


@pytest.mark.parametrize("source", [
    'v = read("voices", RETAIL)',
    'v = dict(headers={"data": 1})',
    'p = state / "data.safe.bin"',
    'name = ", ".join(("data", "x"))',
])
def test_what_is_not_a_reader_is_not_red(source):
    assert problems(source) == []


def test_a_value_of_the_data_is_frozen_and_a_new_one_on_every_call():
    from invisible_core import data

    first = data.read("webgpu", data.RETAIL)
    with pytest.raises(TypeError):
        first["features"] = ()
    with pytest.raises(AttributeError):
        first["features"].append("x")
    document = data.document("webgpu", data.RETAIL)
    document["features"].append("x")
    assert data.document("webgpu", data.RETAIL) != document and data.read("webgpu", data.RETAIL) == first


def test_every_data_file_says_where_it_comes_from_and_only_the_closed_list_has_no_script():
    from invisible_core import data

    repository = PACKAGE.parents[1]
    files = sorted(data.DATA.rglob("*.json"))
    assert files
    no_script = set()
    for path in files:
        meta = data.document(path.stem, path.parent)["_meta"]
        if meta["script"] is None:
            no_script.add(path.relative_to(data.DATA).as_posix())
        else:
            assert (repository / meta["script"]).is_file(), (path.name, meta["script"])
    assert no_script == NO_SCRIPT


@pytest.mark.parametrize("content", [
    [],
    {},
    {"_meta": {"source": "s"}},
    {"_meta": {"script": None, "no script": "why"}},
    {"_meta": {"source": "s", "script": None}},
    {"_meta": {"source": "s", "script": None, "no script": "why", "sha256": "0"}},
    {"_meta": {"source": "s", "script": "a.py"}},
    {"_meta": {"source": "s", "script": "", "sha256": "0"}},
])
def test_a_file_that_does_not_say_where_it_comes_from_is_refused(tmp_path, content):
    from invisible_core import data

    (tmp_path / "a.json").write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(ValueError):
        data.read("a", tmp_path)
