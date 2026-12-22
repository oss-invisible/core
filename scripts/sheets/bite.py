#!/usr/bin/env python3
"""Proves that the tests of this folder bite: each tool is broken on purpose, and its tests must then fail.

A test that has only ever been green is not known to be able to fail. For every entry of CHANGES this script copies the
folder to a temporary one, replaces one exact text of one tool by another that breaks one behaviour the tests assert, runs
the tests of that tool in the copy, and requires them to FAIL. It is red when

  * the text to replace is not in the file exactly once (the tool moved on and this list did not),
  * the tests of the unchanged copy are not green (a failure would then prove nothing), or
  * the tests stay green with the tool broken.

    python bite.py                run every change (needs SHEET_TOOLS_BUNDLE, the opened bundle, as the tests do)
    python bite.py --check-texts  only check that every text to replace is in its file exactly once; runs no test
    python bite.py --check-judge  only check that report.py, the judge of the run, is red when it must be: it reads small junit
                                  files it writes itself, and needs neither the bundle nor pytest

The tests read text of an encrypted bundle, and this output goes to a public log: the output of pytest is never printed. What
is printed is the name of a change, the name of the behaviour it breaks, and the NAMES of the tests that failed.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))

#: (tool file, the exact text to find, the text that replaces it, the behaviour that is broken, the test file that must fail)
CHANGES = [
    ("question_sheet.py",
     "only_skel = [k for k in skel if k not in existing]",
     "only_skel = []",
     "a comparison no longer lists the rows only the skeleton has",
     "test_question_sheet.py"),
    ("question_sheet.py",
     'if area["name"] in forced:',
     'if False and area["name"] in forced:',
     "an area asked for by name is no longer switched on",
     "test_question_sheet.py"),
    ("process_sheet.py",
     "if exp and (ident[0] != exp[0]",
     "if False and (ident[0] != exp[0]",
     "a commit with the wrong identity is no longer found",
     "test_process_sheet.py"),
    ("process_sheet.py",
     "    if red:\n        return W[\"run_no\"]",
     "    if red and False:\n        return W[\"run_no\"]",
     "a red check no longer makes the run row a no",
     "test_process_sheet.py"),
    ("process_sheet.py",
     "if len(cells) != 4 or not NOT_PROVEN.match(cells[2]):",
     "if len(cells) != 4:",
     "a cell somebody already wrote is rewritten",
     "test_process_sheet.py"),
    ("sheet_gate.py",
     " or not proof.strip():",
     ":",
     "a row with an empty proof no longer blocks the merge",
     "test_sheet_gate.py"),
    ("sheet_gate.py",
     'if "antidetect" in n:',
     'if "antidetect-never" in n:',
     "the repository of the series is no longer told from its name",
     "test_sheet_gate.py"),
    ("sheet_gate.py",
     "        return 2\n    if NOTES:",
     "        return 1\n    if NOTES:",
     "the hook no longer exits with the blocking status",
     "test_sheet_gate.py"),
    ("sheet_watch.py",
     'if old and old.get("head") == head and old.get("verdict") == v:',
     "if False:",
     "a pull request already reported is reported again",
     "test_sheet_watch.py"),
    ("sheet_watch.py",
     "return any(m > merged for m in mtimes)",
     "return any(m < merged for m in mtimes)",
     "a rule changed after the merge is judged by the wrong side of the date",
     "test_sheet_watch.py"),
]


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def missing_texts():
    """The entries of CHANGES whose text is not in its file exactly once, as (file, how many times)."""
    bad = []
    for tool, find, _, _, _ in CHANGES:
        count = read(os.path.join(HERE, tool)).count(find)
        if count != 1:
            bad.append((tool, count))
    return bad


def copy_here(into):
    """A copy of this folder without the bundle's data and without caches."""
    shutil.copytree(HERE, into, ignore=shutil.ignore_patterns("data", "__pycache__", ".pytest_cache"))


def run_tests(folder, test_file):
    """(pytest's exit status, names of the tests that failed or broke). Nothing pytest prints is kept or shown."""
    junit = os.path.join(folder, "junit.xml")
    cmd = [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rN", "-p", "no:cacheprovider", "-p", "no:rerunfailures", "--junitxml", junit,
           os.path.join(folder, test_file)]
    done = subprocess.run(cmd, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    names = []
    try:
        for case in ET.parse(junit).getroot().iter("testcase"):
            if case.find("failure") is not None or case.find("error") is not None:
                names.append("%s::%s" % (case.get("classname") or "", case.get("name") or ""))
    except (OSError, ET.ParseError):
        pass
    return done.returncode, names


def junit_text(passed=0, failed=0, skipped=0):
    """The text of a junit file with that many passing, failing and skipped tests."""
    cases = ['<testcase classname="t" name="passes%d"/>' % n for n in range(passed)]
    cases += ['<testcase classname="t" name="fails%d"><failure message="x"/></testcase>' % n for n in range(failed)]
    cases += ['<testcase classname="t" name="skips%d"><skipped message="x"/></testcase>' % n for n in range(skipped)]
    return '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="x">%s</testsuite></testsuites>' % "".join(cases)


#: (name of the case, the junit file it writes or None for a file that is not there, the options of report.py, the exit status it must give)
JUDGE_CASES = [
    ("three passing tests, at least 3", junit_text(passed=3), ["--at-least", "3"], 0),
    ("three passing tests, at least 4", junit_text(passed=3), ["--at-least", "4"], 1),
    ("one test failed", junit_text(passed=2, failed=1), ["--at-least", "3"], 1),
    ("one test skipped", junit_text(passed=2, skipped=1), ["--at-least", "3"], 1),
    ("no test at all", junit_text(), [], 1),
    ("no file", None, ["--at-least", "3"], 1),
]


def check_judge():
    """Runs report.py on each of JUDGE_CASES and prints `ok <case>` or `NOT CAUGHT <case>`. Returns the number of wrong cases."""
    wrong = 0
    work = tempfile.mkdtemp(prefix="sheets-judge-")
    try:
        for number, (name, text, options, expected) in enumerate(JUDGE_CASES):
            path = os.path.join(work, "case-%d.xml" % number)
            if text is not None:
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
            done = subprocess.run([sys.executable, os.path.join(HERE, "report.py")] + options + [path],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            if done.returncode == expected:
                print("ok %s" % name)
            else:
                print("NOT CAUGHT %s (status %d, expected %d)" % (name, done.returncode, expected))
                wrong += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return wrong


def main(argv):
    if len(argv) > 2 or (len(argv) == 2 and argv[1] not in ("--check-texts", "--check-judge")):
        print("usage: bite.py [--check-texts | --check-judge]")
        return 2
    if len(argv) == 2 and argv[1] == "--check-judge":
        wrong = check_judge()
        print("%d cases, %d wrong" % (len(JUDGE_CASES), wrong))
        return 1 if wrong else 0
    bad = missing_texts()
    for tool, count in bad:
        print("RED: the text to replace in %s is there %d times, not once" % (tool, count))
    if len(argv) == 2:
        print("%d changes, %d texts not found exactly once" % (len(CHANGES), len(bad)))
        return 1 if bad else 0
    if bad:
        return 1
    if not os.environ.get("SHEET_TOOLS_BUNDLE"):
        print("RED: SHEET_TOOLS_BUNDLE is not set: the tests cannot read their data")
        return 1

    red = 0
    work = tempfile.mkdtemp(prefix="sheets-bite-")
    try:
        for test_file in sorted({entry[4] for entry in CHANGES}):
            folder = os.path.join(work, "plain-" + test_file)
            copy_here(folder)
            status, names = run_tests(folder, test_file)
            if status != 0:
                print("RED: the tests of %s are not green before any change (status %d, failing: %s)"
                      % (test_file, status, ", ".join(names) or "none named"))
                red += 1
        if red:
            return 1
        for number, (tool, find, replace, behaviour, test_file) in enumerate(CHANGES, 1):
            folder = os.path.join(work, "change-%d" % number)
            copy_here(folder)
            path = os.path.join(folder, tool)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(read(os.path.join(HERE, tool)).replace(find, replace))
            status, names = run_tests(folder, test_file)
            if status == 1 and names:
                print("ok %d: %s (%s): %d test(s) fail: %s" % (number, tool, behaviour, len(names), ", ".join(names)))
            else:
                print("RED %d: %s (%s): the tests of %s did not fail (status %d)" % (number, tool, behaviour, test_file, status))
                red += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("%d changes, %d not caught" % (len(CHANGES), red))
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
