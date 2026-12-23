"""A stand-in engine whose tree a test judges is one process.

The python.exe of a venv on Windows is a launcher: it starts the base interpreter as its child a moment later, so the tree of
`EngineTree` lists one process or two by when it is read. The control is here, apart from the tests it reads, so that it is judged
on their text as it was before a correction."""
import ast
import pathlib

import pytest


def _trees_on_an_unread_launcher(source: str):
    """(function, line) of each `EngineTree(x.pid)` of `source` where `x` is a `Popen` of `sys.executable` whose stdout the function never reads: the test does not know how many processes its stand-in is."""
    found = []
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, ast.FunctionDef):
            continue
        nodes = list(ast.walk(function))
        launchers = {node.targets[0].id for node in nodes
                     if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Call)
                     and ast.unparse(node.value.func) == "subprocess.Popen" and node.value.args and isinstance(node.value.args[0], ast.List)
                     and node.value.args[0].elts and ast.unparse(node.value.args[0].elts[0]) == "sys.executable"}
        read = {node.value.value.id for node in nodes if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
                and node.value.attr == "stdout" and isinstance(node.value.value, ast.Name) and node.attr in ("readline", "read")}
        for node in nodes:
            if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("EngineTree") and node.args and "group" not in {k.arg for k in node.keywords}:      # a group is POSIX, with no launcher
                pid = node.args[0]
                if isinstance(pid, ast.Attribute) and pid.attr == "pid" and isinstance(pid.value, ast.Name) and pid.value.id in launchers - read:
                    found.append((function.name, node.lineno))
    return found


@pytest.mark.unit
def test_no_tree_is_built_on_a_stand_in_of_the_venvs_python_whose_processes_the_test_does_not_read():
    launched = "def t():\n    e = subprocess.Popen([sys.executable, '-c', p])\n    P.EngineTree(e.pid)\n"
    said = launched + "    e.stdout.readline()\n"
    assert _trees_on_an_unread_launcher(launched) == [("t", 3)] and _trees_on_an_unread_launcher(said) == []
    assert _trees_on_an_unread_launcher(launched.replace("sys.executable", "sys._base_executable")) == []
    found = {path.name: _trees_on_an_unread_launcher(path.read_text(encoding="utf-8")) for path in pathlib.Path(__file__).parent.glob("test_*.py")}
    assert {name: at for name, at in found.items() if at} == {}
