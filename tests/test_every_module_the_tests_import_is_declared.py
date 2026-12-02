"""Every third-party module that the tests import is declared where the dependency is declared.

RULE: a dependency is declared in pyproject.toml, in `[project].dependencies` or in the `dev` extra - never found because something else happens
to pull it in. `yaml` was imported by about twenty test files and PyYAML was not in the list: it arrived only because `responses` depends on it,
so an environment installed from a lock that did not carry it died with "ModuleNotFoundError: No module named 'yaml'".

This file reads with `ast` (never a regex over the text) every import of every .py file under tests/ (test files, conftest.py and helpers) and of
every test_*.py under scripts/. SCOPE: scripts/ holds tools that run in their own jobs with their own setup, so only the files there that pytest
collects are read; the rest of scripts/ is not the tests' environment. An import is kept when its top-level module is

  * not a stdlib module (`sys.stdlib_module_names`), and
  * not one of the repository's own: `invisible_core`, or any name that is a .py file or a package (a directory with `__init__.py`) inside
    the repository - the tests' helpers (`tests/_closed_world.py`) and the scripts they put on sys.path (`scripts/ci_skips.py`) are code of the
    repository, not a dependency. Only relative imports (`from . import x`) and `__future__` are skipped without a lookup.

Each kept module is mapped to its distribution with `importlib.metadata.packages_distributions()` (what is installed), and with a small map
for the modules whose name is not their distribution's where the environment may not have them installed (`yaml` -> PyYAML). The distribution,
name-normalised (PEP 503), must be named by a requirement of `[project].dependencies` or of `[project.optional-dependencies].dev`.

Run by: .github/workflows/ci.yml, job `tests` (every leg, Linux and Windows): `python -m pytest -q -rs` collects tests/.
"""
from __future__ import annotations

import ast
import importlib.metadata
import re
import sys
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
RULE = ('a dependency is declared in pyproject.toml ([project].dependencies or the dev extra), never found because another package pulls it in')
#: Import name -> distribution name, only where the import name is not the distribution's and the module may not be installed here.
KNOWN_DISTRIBUTION = {"yaml": "PyYAML"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist"}


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str:
    """`requests[socks]>=2.31 ; python_version>'3'` -> `requests`."""
    return normalise(re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement).group(1))


def declared(pyproject: Path) -> set[str]:
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    requirements = list(data["project"].get("dependencies", []))
    requirements += data["project"].get("optional-dependencies", {}).get("dev", [])
    return {requirement_name(r) for r in requirements}


def python_files(root: Path):
    for path in sorted(root.rglob("*.py")):
        if not SKIP_DIRS.intersection(path.relative_to(ROOT).parts):
            yield path


def own_names() -> set[str]:
    """Top-level names that are code of this repository: a .py file or a package anywhere in it."""
    names = {"invisible_core"}
    for path in python_files(ROOT):
        names.add(path.stem if path.name != "__init__.py" else path.parent.name)
    return names


def imports_of_the_tests() -> list[tuple[str, str, int]]:
    """(file, top-level module, line) of every absolute import the tests' files make."""
    files = list(python_files(ROOT / "tests")) + [p for p in python_files(ROOT / "scripts") if p.name.startswith("test_")]
    found = []
    for path in files:
        where = path.relative_to(ROOT).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=where)):
            if isinstance(node, ast.Import):
                found += [(where, alias.name.split(".")[0], node.lineno) for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.append((where, node.module.split(".")[0], node.lineno))
    return found


def third_party_imports() -> dict[str, tuple[str, int]]:
    """module -> (file, line) of its first import, for every module that is neither stdlib nor ours."""
    own = own_names()
    kept: dict[str, tuple[str, int]] = {}
    for where, module, line in imports_of_the_tests():
        if module == "__future__" or module in sys.stdlib_module_names or module in own:
            continue
        kept.setdefault(module, (where, line))
    return kept


def distribution_of(module: str) -> str:
    if module in KNOWN_DISTRIBUTION:
        return KNOWN_DISTRIBUTION[module]
    installed = importlib.metadata.packages_distributions().get(module)
    return installed[0] if installed else module


def undeclared(pyproject: Path) -> list[str]:
    have = declared(pyproject)
    problems = []
    for module, (where, line) in sorted(third_party_imports().items()):
        distribution = distribution_of(module)
        if normalise(distribution) not in have:
            problems.append(
                f"{where}:{line} imports `{module}` (distribution {distribution}), and pyproject.toml declares no {distribution} in "
                f"[project].dependencies or the dev extra. Fix: add \"{distribution.lower()}>=<the version the tests ran with>\" to `dev` in pyproject.toml. "
                f"Rule: {RULE}.")
    return problems


def test_every_third_party_module_the_tests_import_is_declared():
    problems = undeclared(ROOT / "pyproject.toml")
    assert not problems, "\n" + "\n".join(problems)


def test_the_scan_finds_the_modules_the_tests_import():
    """A scan that finds nothing proves nothing: the modules that are known to be imported must be among the ones it keeps."""
    kept = third_party_imports()
    for module in ("yaml", "pytest", "requests", "responses", "psutil"):
        assert module in kept, f"the scan of the tests' imports lost `{module}`: it reads {sorted(kept)}"
    for own in ("invisible_core", "ci_skips", "_closed_world"):
        assert own not in kept, f"`{own}` is code of this repository, not a dependency"
