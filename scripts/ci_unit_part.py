"""The wrapper's unit suite on this core runs in parts: which tests each part runs, and the one junit the judge reads.

    python scripts/ci_unit_part.py select --args unit_args.txt --part 2/4 --out unit_args_part.txt
    python scripts/ci_unit_part.py merge --parts DIR --os windows --of 4 --out unit-junit.xml

``select`` reads what the wrapper's ``scripts/ci_verdict.py args --with-marker`` printed (the marker, then the files and node ids
of the row) and keeps the marker and the tests of one part: the test files take the parts in turn in the order of their names, each
file whole, as `-n 4 --dist loadfile` hands them to a worker. ``merge`` puts the junit files of the parts (artifacts
``wrapper-unit-part-<os>-<part>-<attempt>``, the highest attempt of each part) under one root, which the wrapper's judge reads with
the exact count of the row: a part that did not run, or ran twice, changes that count.
"""
from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ARTIFACT = "wrapper-unit-part-{os}-{part}-{attempt}"
JUNIT = "unit-junit.xml"


def header_and_tests(lines: "list[str]") -> "tuple[list[str], list[str]]":
    """``-m EXPRESSION`` is the header every part keeps; every other line is a file or a node id."""
    if lines[:1] == ["-m"]:
        return lines[:2], lines[2:]
    return [], lines


def select(lines: "list[str]", number: int, of: int) -> "list[str]":
    """The lines of part ``number`` of ``of``; an error when the part would run nothing (pytest would then run everything)."""
    header, tests = header_and_tests([line for line in lines if line])
    turn = {name: at % of for at, name in enumerate(sorted({test.split("::", 1)[0] for test in tests}))}
    mine = [test for test in tests if turn[test.split("::", 1)[0]] == number - 1]
    if not mine:
        raise ValueError("part %d of %d holds no test of the selection (%d test line(s)): use fewer parts" % (number, of, len(tests)))
    return header + mine


def parse_part(text: str) -> "tuple[int, int]":
    number, _, of = text.partition("/")
    if not (number.isdigit() and of.isdigit() and 1 <= int(number) <= int(of)):
        raise ValueError("a part is <number>/<of>, with 1 <= number <= of; got %r" % text)
    return int(number), int(of)


def latest(parts_dir: Path, system: str, part: int) -> "Path | None":
    """The junit of the highest attempt of one part, or None."""
    name = re.compile(re.escape(ARTIFACT.format(os=system, part=part, attempt="")) + r"(\d+)")
    found = {}
    for folder in parts_dir.iterdir() if parts_dir.is_dir() else ():
        match = name.fullmatch(folder.name)
        if match and (folder / JUNIT).is_file():
            found[int(match.group(1))] = folder / JUNIT
    return found[max(found)] if found else None


def merge(parts_dir: Path, system: str, of: int) -> "tuple[ET.Element, list[str]]":
    """The suites of every part under one ``testsuites`` root, and the parts with no junit."""
    root, missing = ET.Element("testsuites"), []
    for part in range(1, of + 1):
        junit = latest(parts_dir, system, part)
        if junit is None:
            missing.append("part %d of %d of the %s suite delivered no junit (artifact %s)"
                           % (part, of, system, ARTIFACT.format(os=system, part=part, attempt="<attempt>")))
            continue
        read = ET.parse(junit).getroot()
        root.extend([read] if read.tag == "testsuite" else read.findall("testsuite"))
    return root, missing


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("select")
    one.add_argument("--args", type=Path, required=True)
    one.add_argument("--part", required=True)
    one.add_argument("--out", type=Path, required=True)
    two = sub.add_parser("merge")
    two.add_argument("--parts", type=Path, required=True)
    two.add_argument("--os", required=True)
    two.add_argument("--of", type=int, required=True)
    two.add_argument("--out", type=Path, required=True)
    ns = parser.parse_args(argv)
    if ns.command == "select":
        number, of = parse_part(ns.part)
        lines = ns.args.read_text(encoding="utf-8").splitlines()
        try:
            mine = select(lines, number, of)
        except ValueError as problem:
            print(problem, file=sys.stderr)
            return 1
        ns.out.write_bytes("".join(line + "\n" for line in mine).encode("utf-8"))
        print("part %d of %d: %d of %d test line(s)" % (number, of, len(header_and_tests(mine)[1]), len(header_and_tests(lines)[1])))
        return 0
    root, missing = merge(ns.parts, ns.os, ns.of)
    # Written even with a part missing: the judge then says which rows of the list are short.
    ET.ElementTree(root).write(ns.out, encoding="utf-8", xml_declaration=True)
    for line in missing:
        print(line, file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
