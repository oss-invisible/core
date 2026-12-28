"""The parts of the wrapper's unit suite on this core run every test of the selection once, and the junit the judge reads holds them
all (scripts/ci_unit_part.py). A part with no junit is red, never a shorter suite."""
from __future__ import annotations

import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("ci_unit_part_under_test", ROOT / "scripts" / "ci_unit_part.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci_unit_part = _load()

LINES = ["-m", "unit", "tests/test_b.py", "tests/test_a.py::test_one", "tests/test_a.py::test_two", "tests/test_c.py", "tests/test_d.py"]


@pytest.mark.parametrize("of", [1, 2, 3, 4])
def test_the_parts_run_every_test_line_once_and_keep_the_marker(of):
    parts = [ci_unit_part.select(LINES, number, of) for number in range(1, of + 1)]
    assert all(part[:2] == ["-m", "unit"] for part in parts)
    assert sorted(line for part in parts for line in part[2:]) == sorted(LINES[2:])


def test_a_file_goes_whole_to_one_part():
    parts = [ci_unit_part.select(LINES, number, 3) for number in (1, 2, 3)]
    assert sum(any(line.startswith("tests/test_a.py") for line in part) for part in parts) == 1


def test_a_part_that_would_run_nothing_is_an_error():
    """With no test line pytest runs everything under its roots."""
    with pytest.raises(ValueError, match="holds no test"):
        ci_unit_part.select(["-m", "unit", "tests/test_a.py"], 2, 2)


@pytest.mark.parametrize("text", ["", "1", "0/2", "3/2", "a/2", "1/2/3"])
def test_a_part_that_is_not_one_is_an_error(text):
    with pytest.raises(ValueError):
        ci_unit_part.parse_part(text)


def _junit(folder, *names):
    folder.mkdir(parents=True)
    cases = "".join('<testcase classname="tests.test_x" name="%s" />' % name for name in names)
    (folder / "unit-junit.xml").write_text('<testsuites><testsuite name="pytest">%s</testsuite></testsuites>' % cases, encoding="utf-8")


def _names(root: ET.Element) -> "list[str]":
    return sorted(case.get("name") for case in root.iter("testcase"))


def test_the_junit_of_every_part_is_in_one_and_the_latest_attempt_counts(tmp_path):
    _junit(tmp_path / "wrapper-unit-part-linux-1-1", "one")
    _junit(tmp_path / "wrapper-unit-part-linux-2-1", "two_of_the_first_attempt")
    _junit(tmp_path / "wrapper-unit-part-linux-2-2", "two")
    _junit(tmp_path / "wrapper-unit-part-windows-1-1", "another_system")
    root, missing = ci_unit_part.merge(tmp_path, "linux", 2)
    assert (_names(root), missing) == (["one", "two"], [])


def test_a_part_with_no_junit_is_red(tmp_path, capsys):
    _junit(tmp_path / "wrapper-unit-part-linux-1-1", "one")
    (tmp_path / "wrapper-unit-part-linux-2-1").mkdir()
    out = tmp_path / "junit.xml"
    assert ci_unit_part.main(["merge", "--parts", str(tmp_path), "--os", "linux", "--of", "2", "--out", str(out)]) == 1
    assert "part 2 of 2 of the linux suite delivered no junit" in capsys.readouterr().err
    assert _names(ET.parse(out).getroot()) == ["one"]


def test_select_writes_lf_and_the_command_says_how_many(tmp_path, capsys):
    args, out = tmp_path / "args.txt", tmp_path / "part.txt"
    args.write_bytes("".join(line + "\n" for line in LINES).encode("utf-8"))
    assert ci_unit_part.main(["select", "--args", str(args), "--part", "1/2", "--out", str(out)]) == 0
    assert b"\r" not in out.read_bytes() and out.read_bytes().startswith(b"-m\nunit\n")
    assert "part 1 of 2:" in capsys.readouterr().out
