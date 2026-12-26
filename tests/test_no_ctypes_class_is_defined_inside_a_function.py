"""A ctypes class defined inside a function is a new type on every call, and `ctypes.POINTER` keeps every one for the life of the
process (its cache is never emptied): a launch that declares its structures in the function that uses them grows the
interpreter by one type each time. The Win32 layouts are module level. Static: it reads `src/`.

Module level under `if sys.platform == "win32":`, with their import: a Linux Python built without libffi has no `_ctypes`,
and it imports the two modules that hold them all the same (the last test, in a process of its own)."""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SRC = Path(__file__).resolve().parents[1] / "src"
#: A Linux Python without libffi, stood in for: everything else is loaded on the real platform (the rest of the package needs the
#: host's own modules), then the two modules and ctypes are forgotten, `import _ctypes` raises, the platform says linux, and
#: the two modules are imported again.
NO_CTYPES = """\
import importlib, sys
sys.path.insert(0, sys.argv[1])
modules = ("invisible_core.process", "invisible_core.juggler.connection")
for module in modules:
    importlib.import_module(module)
for loaded in [name for name in sys.modules if name in modules or name.split(".")[0] == "ctypes"]:
    del sys.modules[loaded]
sys.modules["_ctypes"] = None
sys.platform = "linux"
for module in modules:
    importlib.import_module(module)
"""
BASES = {"Structure", "Union", "LittleEndianStructure", "BigEndianStructure", "LittleEndianUnion", "BigEndianUnion"}


def _is_ctypes_base(node: ast.expr, local: set) -> bool:
    """`ctypes.Structure`, `Structure` imported from ctypes, a subclass of a class of this module that is one, or
    anything named out of `ctypes` or `wintypes` (a simple type subclassed)."""
    if isinstance(node, ast.Name):
        return node.id in BASES or node.id in local
    if isinstance(node, ast.Attribute):
        root = node
        while isinstance(root, ast.Attribute):
            root = root.value
        return node.attr in BASES or (isinstance(root, ast.Name) and root.id in ("ctypes", "wintypes"))
    return False


def _local_ctypes_classes(tree: ast.AST) -> set:
    found: set = set()
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    while True:
        more = {c.name for c in classes if any(_is_ctypes_base(b, found) for b in c.bases)} - found
        if not more:
            return found
        found |= more


def inside_functions(source: str) -> list:
    """(line, name) of every ctypes class declared inside a function of `source`, by `class` or by `type(name, bases, dict)`."""
    tree = ast.parse(source)
    local = _local_ctypes_classes(tree)
    found = set()
    for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))):
        for node in ast.walk(function):
            if isinstance(node, ast.ClassDef) and any(_is_ctypes_base(b, local) for b in node.bases):
                found.add((node.lineno, node.name))
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "type"
                  and len(node.args) == 3 and isinstance(node.args[1], ast.Tuple)
                  and any(_is_ctypes_base(b, local) for b in node.args[1].elts)):
                found.add((node.lineno, "type()"))
    return sorted(found)


@pytest.mark.parametrize("source", [
    "def f():\n    class A(ctypes.Structure):\n        pass\n",
    "def f():\n    class A(Union):\n        pass\n",
    "class B(ctypes.Structure):\n    pass\ndef f():\n    class A(B):\n        pass\n",
    "def f():\n    class A(wintypes.DWORD):\n        pass\n",
    "def f():\n    return type('A', (ctypes.Structure,), {})\n",
    "class C:\n    def f(self):\n        def g():\n            class A(ctypes.LittleEndianStructure):\n                pass\n",
])
def test_the_reader_finds_a_ctypes_class_inside_a_function(source):
    assert inside_functions(source), source


@pytest.mark.parametrize("source", [
    "class A(ctypes.Structure):\n    pass\ndef f():\n    return A()\n",
    "def f():\n    class A:\n        pass\n",
    "def f():\n    return type('A', (object,), {})\n",
])
def test_the_reader_leaves_the_rest_alone(source):
    assert not inside_functions(source), source


def test_no_ctypes_class_is_declared_inside_a_function_in_src():
    bad = ["%s:%d %s" % (path.relative_to(SRC.parent).as_posix(), line, name)
           for path in sorted(SRC.rglob("*.py"))
           for line, name in inside_functions(path.read_text(encoding="utf-8"))]
    assert not bad, "a ctypes class inside a function is a new type on every call; declare it at module level: " + ", ".join(bad)


def test_the_modules_of_the_spawn_and_of_the_job_import_on_a_linux_python_without_ctypes():
    done = subprocess.run([sys.executable, "-c", NO_CTYPES, str(SRC)], capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
