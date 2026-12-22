"""A test file that names the engine-binary variable of the series gate reads it from the environment.

The gate of the series chooses the core test files to run with the engine binary by a plain text search for the name of the variable
through which it hands the binary over, and runs them with `python -m pytest -m e2e -o addopts=` in an environment that has no
development dependency of the core (no pyyaml). A file that merely mentions the name, in a docstring or a comment, is chosen all the
same, is collected without the binary and without those dependencies, and its collection fails: the gate is red for a file that
never uses the binary.

Held here: every `tests/test_*.py` whose text contains the name reads the variable in its code, as `os.environ.get(NAME)`,
`environ.get(NAME)`, `os.getenv(NAME)` or `os.environ[NAME]`; a name that sits only in a docstring or a comment does not count.
The check is a pure function of a file's text, and it is proved to bite on a text that names the variable without reading it and to
pass on one that reads it.

This file does not write the name in one piece, or the gate would choose it too.
"""
from __future__ import annotations

import ast
import pathlib

import pytest

pytestmark = pytest.mark.unit

# The name is built from two halves so that this file does not contain it in one piece: the gate chooses a test file by that text.
NAME = "INVPW_" + "BINARY_PATH"

TESTS = pathlib.Path(__file__).resolve().parent


def _is_environ(node: ast.AST) -> bool:
    """`os.environ` or a bare `environ`."""
    if isinstance(node, ast.Name):
        return node.id == "environ"
    return isinstance(node, ast.Attribute) and node.attr == "environ" and isinstance(node.value, ast.Name) and node.value.id == "os"


def _is_name(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value == NAME


def reads_the_variable(source: str) -> bool:
    """True when the code of `source` (not its docstrings or comments) reads the variable from the environment."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args and _is_name(node.args[0]):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get" and _is_environ(func.value):
                return True
            if isinstance(func, ast.Attribute) and func.attr == "getenv" and isinstance(func.value, ast.Name) and func.value.id == "os":
                return True
            if isinstance(func, ast.Name) and func.id == "getenv":
                return True
        if isinstance(node, ast.Subscript) and _is_environ(node.value) and _is_name(node.slice):
            return True
    return False


def test_a_text_that_names_the_variable_only_in_a_docstring_or_a_comment_is_not_a_reader():
    docstring_only = f'"""Runs when {NAME} names a binary."""\nimport os\n\ndef test_x():\n    pass\n'
    comment_only = f"import os\n# {NAME} is set by the gate\ndef test_x():\n    pass\n"
    string_not_read = f'import os\nX = "{NAME}"\ndef test_x():\n    pass\n'
    other_variable = 'import os\np = os.environ.get("SOMETHING_ELSE")\n'
    for text in (docstring_only, comment_only, string_not_read, other_variable):
        assert not reads_the_variable(text), text


def test_a_text_that_reads_the_variable_in_its_code_is_a_reader():
    forms = (
        f'import os\np = os.environ.get("{NAME}", "")\n',
        f'import os\np = os.environ.get("{NAME}") or None\n',
        f'from os import environ\np = environ.get("{NAME}")\n',
        f'import os\np = os.getenv("{NAME}")\n',
        f'import os\np = os.environ["{NAME}"]\n',
    )
    for text in forms:
        assert reads_the_variable(text), text


def test_every_test_file_that_names_the_binary_variable_reads_it():
    """Every real test file whose text contains the name reads it in its code."""
    naming = [p for p in sorted(TESTS.glob("test_*.py")) if NAME in p.read_text(encoding="utf-8")]
    assert naming, "no test file names the variable: the search of the gate would find nothing, and this guard would hold nothing"
    not_reading = [p.name for p in naming if not reads_the_variable(p.read_text(encoding="utf-8"))]
    assert not not_reading, (
        f"these test files name {NAME} without reading it from the environment: {not_reading}. "
        f"The gate of the series chooses a file by that name, runs it with the engine binary and without the development dependencies "
        f"of the core, and its collection fails there. Take the name out of the text (say 'the variable through which the gate hands "
        f"over the binary'), or read the variable in the code of the file."
    )
