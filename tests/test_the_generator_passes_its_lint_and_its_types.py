"""The generator is small and typed (#419).

`_fpforge/` passes ruff with C901 (a function's complexity is at most 10), PLR0912 (at most 12 branches), PLR0915
(at most 50 statements) and ANN (every function is annotated, and `Any` only where a `noqa` says why), and
`mypy --strict` as `[tool.mypy]` of pyproject.toml declares it.

Known-bad: a function of the generator with eleven decisions; a parameter with no annotation, or annotated `Any`; a
value returned as another type than the one declared. The controls are those three in a file of their own, and each
tool refuses it.
"""
from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "invisible_core" / "_fpforge"
RULES = "C901,PLR0912,PLR0915,ANN"

_BAD = '''from typing import Any


def decides(a: int) -> int:
    for _ in range(a):
        if a == 1:
            a += 1
        elif a == 2:
            a += 2
        elif a == 3:
            a += 3
        elif a == 4:
            a += 4
        elif a == 5:
            a += 5
        elif a == 6:
            a += 6
        elif a == 7:
            a += 7
        elif a == 8:
            a += 8
        elif a == 9:
            a += 9
    return a


def untyped(a):
    return a


def any_typed(a: Any) -> int:
    return 1


def another_type(a: int) -> str:
    return a
'''


def _ruff(target: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "ruff", "check", "--select", RULES, "--isolated", "--no-cache",
                           "--output-format", "concise", str(target)], capture_output=True, text=True, timeout=300)


def _mypy(tmp_path: Path, *targets: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "mypy", "--cache-dir", str(tmp_path / "cache"), *targets],
                          cwd=ROOT, capture_output=True, text=True, timeout=900)


def test_the_generator_passes_the_complexity_and_annotation_rules():
    done = _ruff(PACKAGE)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]


def test_the_generator_passes_mypy_strict(tmp_path):
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["mypy"]
    assert declared["strict"] is True and declared["files"] == ["src/invisible_core/_fpforge"]
    done = _mypy(tmp_path)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]
    assert "no issues found in %d source files" % len(list(PACKAGE.glob("*.py"))) in done.stdout


def test_the_two_checks_refuse_what_they_are_there_for(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text(_BAD, encoding="utf-8")
    ruff = _ruff(bad)
    assert ruff.returncode != 0
    reported = {line.split()[1] for line in ruff.stdout.splitlines() if ".py:" in line}
    assert reported == {"C901", "ANN001", "ANN201", "ANN401"}, ruff.stdout
    mypy = _mypy(tmp_path, "--strict", str(bad))
    assert mypy.returncode != 0
    assert "no-untyped-def" in mypy.stdout and "return-value" in mypy.stdout, mypy.stdout
