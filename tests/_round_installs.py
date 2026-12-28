"""The reader of what the steps of the round install, for tests/test_ci_round_key.py: each script cut into its commands, and for
each command the sets the key of the round has to resolve, or None where the key cannot name them."""
from __future__ import annotations

import re
import shlex

PIN_WORD = "playwright==$(cat wrapper/scripts/playwright_pin.txt)"
OTHER_INSTALLERS = re.compile(r"(?<![`\w-])(?:apt(?:-get)?(?: [^\s;&|]+)*? install|(?:brew|choco|winget|cargo|gem|dnf|zypper|conda) install"
                              r"|(?:npm|yarn|pnpm) (?:i|ci|add|install)|npx)(?![\w-])")
# The programs of Python that install from an index are read the other way round: every part of a line that names one is a
# `pip install` this reader reads in full, or a line of NOT_AN_INSTALL. Anything else is refused, so a form nobody thought of
# (`pip --quiet install`, `python -mpip`, `uv run --with`) is red instead of unseen.
PYTHON_INSTALLERS = re.compile(r"(?:(?<![\w-])(?:-[A-Za-z]*m|get-)?|(?<=:-))(?:pip[\d.]*|pipx|uvx|uv)(?![\w-])", re.I)
PIP_INSTALL = re.compile(r"(?<![`\w-])pip3? install(?![\w-])")
#: Every part of the round that names one of them and installs nothing, whole.
NOT_AN_INSTALL = (
    # the installer of the latest uv: FETCHED, its tag is in the key
    "curl -LsSf --retry 5 --retry-all-errors https://astral.sh/uv/install.sh",
    'curl.exe -LsSf --retry 5 --retry-all-errors https://astral.sh/uv/install.ps1 -o "$env:RUNNER_TEMP\\uv-install.ps1"',
    'if ($LASTEXITCODE -ne 0) { throw "the installer of uv did not download" }',
    # words of a message of ci.yml
    'print(f"only {passed} of the 3 cases ran (uv, the seeded pip, "',
    'f"pip 23.2.1)", file=sys.stderr)',
    # user-install.yml asks the index whether it serves a version yet: `uv pip compile --no-deps` installs nothing
    'uv = json.loads(os.environ.get("INDEX_WAIT_UV", \'["uv"]\'))',
    'r = subprocess.run(uv + ["pip", "compile", "-", "--no-deps", "--no-cache", "--quiet"],',
    'ok, said = False, f"uv did not answer within {call_limit:.0f} s"',
    'print(f"::notice::uv resolves {dist} {version} from the index, {need} times in a row (attempt {n})")',
    'f"and {n} attempts, {streak} of {need} confirmations in a row (uv said: {said})")',
)


def pip_sets(rest: str, tree: str) -> list[tuple[str, ...]] | None:
    """The sets of `pip install <rest>`: one resolution of its words, and the build of the tree where one of them is a tree."""
    words, built, alone = [], False, False
    for word in shlex.split(rest):
        if word == "-e":
            built = True
        elif word == "--no-deps":
            alone = True
        elif word in ("--upgrade", "--quiet", "--force-reinstall"):
            continue
        elif word.startswith("-"):
            return None                               # an option that changes what is installed
        elif word == "$DIST/*.whl":
            continue                                  # the wheels of a candidate line: test_the_round_installs_no_wheel_of_a_line
        elif word == PIN_WORD:
            words.append("playwright==pin")
        elif word == "." or word.startswith(".["):
            words.append(tree + word)
            built = True
        else:
            words.append(word)
    if alone:                                         # --no-deps: nothing from the index but what builds the tree
        return [(tree + "build-system",)] if built and words == [tree + "."] else None
    return ([tuple(words)] if words else []) + ([(tree + "build-system",)] if built else [])


def parts_of(script: str):
    """(the command, the folder prefix of its sets) of every part of every line of a script that is not a comment."""
    for line in script.replace("\\\n", " ").split("\n"):
        if line.strip().startswith("#"):
            continue
        tree = "wrapper/" if re.match(r"\s*\(\s*cd wrapper\s*&&", line) else ""
        for part in re.split(r"\s#|;|&&|\|\||\s\|\s|\s\d?>>?|(?<![>&])&(?![>&])", line):
            yield part.strip(), tree


def installs_of(script: str) -> list[tuple[str, list[tuple[str, ...]] | None]]:
    """[(command, the sets it needs, or None where the key cannot name them)] of one script of the round."""
    found = []
    for command, tree in parts_of(script):
        pip = PIP_INSTALL.search(command)
        before = command[:pip.start()] if pip else command  # what follows an install is its arguments
        if command not in NOT_AN_INSTALL and PYTHON_INSTALLERS.search(before):
            found.append((command, None))
        elif pip:
            found.append((command, pip_sets(command[pip.end():].rstrip(")"), tree)))
        elif re.search(r"(?<![\w-])python3? -m build(?![\w-])", command):
            found.append((command, [] if "--no-isolation" in command else [("build-system",)]))
        elif OTHER_INSTALLERS.search(command):
            # apt with --no-download installs the files the linux-deps job put in the run: nothing is asked of a mirror.
            found.append((command, [] if re.search(r"\bapt(-get)?\s", command) and "--no-download" in command else None))
    return found
