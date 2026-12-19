#!/usr/bin/env python3
"""Prints the outcome of a pytest run from its junit file, and nothing the tests read.

The tests of this folder compare text of an encrypted bundle, and a failed assertion would print that text into a public log. So
the run is made without tracebacks and without the summary of assertions, its own output is not printed, and this script reads
the junit file and prints only the number of tests and the NAMES of the ones that failed or broke (a test name is code of this
repository, never data of the bundle).

    python report.py [--at-least N] <junit.xml>

Exit status: 0 when the file holds at least one test and none failed, broke or was skipped; 1 otherwise (also when the file is
missing or unreadable). With --at-least N the file must also hold at least N tests: a run that executed fewer (a selection that
shrank, a folder left out of the collection) prints "only <total> test(s) ran (expected at least <N>)" and exits 1.
"""
import sys
import xml.etree.ElementTree as ET


def outcome(path):
    """(number of tests, [names that failed], [names that broke], [names skipped]) of a junit file."""
    root = ET.parse(path).getroot()
    total, failed, broken, skipped = 0, [], [], []
    for case in root.iter("testcase"):
        total += 1
        name = "%s::%s" % (case.get("classname") or "", case.get("name") or "")
        if case.find("failure") is not None:
            failed.append(name)
        elif case.find("error") is not None:
            broken.append(name)
        elif case.find("skipped") is not None:
            skipped.append(name)
    return total, failed, broken, skipped


def arguments(argv):
    """(path of the junit file, least number of tests) from the command line, or None when it is not `[--at-least N] <junit.xml>`."""
    args = argv[1:]
    least = 0
    if len(args) == 3 and args[0] == "--at-least":
        if not args[1].isdigit():
            return None
        least = int(args[1])
        args = args[2:]
    if len(args) != 1 or args[0].startswith("--"):
        return None
    return args[0], least


def main(argv):
    parsed = arguments(argv)
    if parsed is None:
        print("usage: report.py [--at-least N] <junit.xml>")
        return 2
    path, least = parsed
    try:
        total, failed, broken, skipped = outcome(path)
    except (OSError, ET.ParseError):
        print("no readable report: the run ended before it wrote one")
        return 1
    print("tests: %d, failed: %d, broken: %d, skipped: %d" % (total, len(failed), len(broken), len(skipped)))
    for label, names in (("failed", failed), ("broken", broken), ("skipped", skipped)):
        for name in names:
            print("%s: %s" % (label, name))
    if total < least:
        print("only %d test(s) ran (expected at least %d)" % (total, least))
        return 1
    return 0 if total and not failed and not broken and not skipped else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
