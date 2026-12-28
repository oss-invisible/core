"""What enters a public repository: a listed name, a path of ours, an e-mail or public address, a machine name.

In a run it takes the range from the event and reads, as data only, every commit of it, because a public history keeps
what a later commit removes: the added lines (of a binary file too), the names of added files, the message, the author
and the committer (of a merge, what no parent has). Then the name of the pushed branch, and the title, the body and the
branch name of the pull request: from the event on the pull request, from GitHub's API in the merge queue and on a push
to a long-lived branch, where the pull request of a fork is read for the listed names too. What the base already has is
not counted.

The listed names are in names.hmac as HMAC-SHA256(key, sha256(name)): without the key nobody can try a word against
the list. A name is a run of whole words, on one line or broken over two; a `part` row, for names of ours, is also
found inside a word. The log is public, so it says how many, of which kind and in which sort of place, never the word,
the file or the line. On a PC, with the key in the environment, --show gives the places.

Exit 0 clean (or a pull request that gets no secret, said in the log), 1 something found, 2 the check cannot be made.
"""
from __future__ import annotations

import argparse
import codecs
import hashlib
import hmac
import ipaddress
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen

KEY_VARIABLE = "INVISIBLE_NAMES_KEY"
ZERO = "0" * 40
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
LONG_LIVED = ("release/", "engine/")
NOT_CHECKED = "not checked here: read again in the merge queue / on the push"
MAX_WORDS = 3  # the longest listed name, in words
PART_LENGTHS = range(4, 17)  # the lengths a `part` row may have; the row does not say which
WORD = re.compile(r"[a-z0-9]+")
# A directory at the root of a drive, as Windows, Git Bash or WSL write it; which ones are ours is in the list.
DRIVE_ROOT = re.compile(r"(?i)(?:\b([a-z]):[\\/]+|(?<![\w.])/([a-z])/|/mnt/([a-z])/)([a-z0-9_.-]+)")
# `(?:home)`: the repository's own scan of committed paths reads every file by shape, this one too.
HOME_PATH = re.compile(r"(?i)(?:\b[a-z]:[\\/]+users\b|/mnt/[a-z]/|(?<![\w.])/[a-z]/users/|/(?:home)/[a-z_][a-z0-9_-]*/)")
EMAIL = re.compile(r"(?i)\b[a-z0-9._%+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,})\b")
EMAIL_OK = re.compile(r"(?i)(?:@users\.noreply\.github\.com$|^noreply@anthropic\.com$|@example\.(?:com|org|net)$|"
                      r"@(?:[a-z0-9-]+\.)*mozilla\.(?:com|org)$)")
# RFC 2606 and 6761 reserve these top-level names: nobody has an address there. The domain has to END there, and the
# pattern of an address stops before a part it cannot read, so what follows the match is read as well.
RESERVED_END = re.compile(r"(?i)\.(?:invalid|test|example|localhost)$")
GOES_ON = re.compile(r"(?i)[a-z0-9_-]|\.[a-z0-9-]")
IPV4 = re.compile(r"(?<![\d.])((?:\d{1,3}\.){3}\d{1,3})(?![\d.])")
NOT_PUBLIC = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.0.2.0/24",
    "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4")]
# Public addresses our code names on purpose: public resolvers and fixed values of the tests.
ALLOWED_ADDRESSES = frozenset((
    "8.8.8.8", "8.8.4.4", "1.1.1.1", "1.0.0.1", "162.159.36.1", "162.159.61.4", "172.64.41.4", "141.101.90.1",
    "162.159.207.1", "162.159.207.0", "172.32.0.5", "3.0.0.0"))
# The name Windows gives a machine. Case-sensitive: `desktop-notes.md` is a file.
DEFAULT_MACHINE = re.compile(r"\b(?:DESKTOP|LAPTOP|WIN)-[A-Z0-9]{6,}\b")
HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
GIT_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_NAMESPACE")
ADDED, FILE_NAME, MESSAGE = "an added line", "a file name", "a commit message"
WHO, BRANCH = "a commit's author or committer", "the branch name"
# Not looked for in a file of data: fonts and archives carry the addresses of who made them.
OF_CONTACT = ("e-mail address", "public address")
GITHUB_WRITES = " <noreply" "@github.com>"  # in two pieces: the action is read by itself
QUEUED = re.compile(r"/pr-(\d+)-[0-9a-f]{40}$")  # the ref of a merge group names its pull request


class Cannot(Exception):
    """The check cannot be made. The message is written here and quotes nothing from the repository."""


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def mac(key: str, text: str) -> str:
    return hmac.new(key.encode("utf-8"), text.encode("utf-8", "replace"), hashlib.sha256).hexdigest()


def read_list(path: Path) -> tuple[list[str], str]:
    """The rows of the list and its control value; the key is not needed to read the shape."""
    if not path.is_file():
        raise Cannot("There is no list at %s next to the action." % path.name)
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    except (OSError, UnicodeError):
        raise Cannot("The list cannot be read.") from None
    rows = [line for line in lines if line and not line.startswith("#")]
    if any(not re.fullmatch(r"(?:name|part|path|allow|control) [0-9a-f]{64}", row) for row in rows):
        raise Cannot("The list cannot be read: a row is not `<kind> <64 hex>`.")
    if not any(row.startswith("name ") for row in rows):
        raise Cannot("The list lists no name.")
    control = rows[-1].split()[1] if rows[-1].startswith("control ") else ""
    return (rows[:-1] if control else rows), control


class Listed:
    """The list opened with the key."""

    def __init__(self, path: Path, key: str):
        rows, control = read_list(path)
        if not hmac.compare_digest(control, mac(key, "control\0" + "\n".join(rows))):
            raise Cannot("The list does not open with this key: the key is not the one that wrote it, or the file was edited.")
        self.key = key
        self.rows = {kind: {row.split()[1] for row in rows if row.startswith(kind + " ")} for kind in ("name", "part", "path", "allow")}
        self._seen: dict[str, bool] = {}
        self._parts: dict[str, set[str]] = {}

    def _is(self, kind: str, text: str) -> bool:
        if (kind, text) not in self._seen:
            self._seen[kind, text] = mac(self.key, sha256(text)) in self.rows[kind]
        return self._seen[kind, text]

    def parts(self, joined: str) -> set[str]:
        """The sha256 of every `part` row that is inside these letters and digits."""
        if joined not in self._parts:
            self._parts[joined] = {sha256(joined[at:at + size]) for size in PART_LENGTHS
                                   for at in range(len(joined) - size + 1) if self._is("part", joined[at:at + size])}
        return self._parts[joined]

    def names(self, text: str) -> set[str]:
        """The sha256 of every listed name that a run of 1..MAX_WORDS words of the text is, and of every part of ours
        inside a word or across two that follow each other."""
        words = WORD.findall(text.lower())
        found = set()
        for start in range(len(words)):
            for end in range(start + 1, min(start + MAX_WORDS, len(words)) + 1):
                run = " ".join(words[start:end])
                if self._is("name", run):
                    found.add(sha256(run))
        if self.rows["part"]:
            for pair in zip(words, words[1:] + [""]):
                found |= self.parts("".join(pair))
        return found

    def own_directory(self, text: str) -> bool:
        for match in DRIVE_ROOT.finditer(text):
            drive = (match[1] or match[2] or match[3]).lower()
            directory = match[4].rstrip(".").lower()
            if mac(self.key, sha256("path\0%s\0%s" % (drive, directory))) in self.rows["path"]:
                return True
        return False

    def allows(self, repo: str, path: str, names: set[str]) -> bool:
        return all(mac(self.key, "allow\0%s\0%s\0%s" % (repo, path, name)) in self.rows["allow"] for name in names)


def reserved(match):
    """An address under a reserved top-level name, with nothing of the domain after it."""
    return bool(RESERVED_END.search(match[0])) and not GOES_ON.match(match.string, match.end())


def public_address(text: str) -> bool:
    for match in IPV4.finditer(text):
        try:
            address = ipaddress.ip_address(match[1])
        except ValueError:
            continue  # 999.1.2.3 is a version
        if match[1] not in ALLOWED_ADDRESSES and not any(address in network for network in NOT_PUBLIC):
            return True
    return False


def kinds(text: str, listed: Listed | None, allowed_at: tuple[str, str] | None = None) -> list[str]:
    """What the text holds that we do not publish; `allowed_at` is (repo, path) where an exception may apply."""
    if "\0" in text:  # UTF-16, or a NUL put in a word: read as written and with the NULs taken out
        return sorted({kind for one in (text.replace("\0", " "), text.replace("\0", ""))
                       for kind in kinds(one, listed, allowed_at)})
    out = []
    if listed:
        names = listed.names(text)
        if names and not (allowed_at and listed.allows(*allowed_at, names)):
            out.append("listed name")
    if HOME_PATH.search(text) or (listed and listed.own_directory(text)):
        out.append("local path")
    if any(not EMAIL_OK.search(match[0]) and not reserved(match) for match in EMAIL.finditer(text)):
        out.append("e-mail address")
    if public_address(text):
        out.append("public address")
    if DEFAULT_MACHINE.search(text):
        out.append("machine name")
    return out


def across(first: str, second: str) -> str:
    """The end of a line and the start of the next: where a name broken over the two is whole."""
    before, after = (WORD.findall(line.lower()) for line in (first, second))
    return " ".join(before[1 - MAX_WORDS:] + after[:MAX_WORDS - 1])


class Git:
    """The repository, read as data: no attribute, driver or text converter of the change has a say in what is shown."""

    def __init__(self, root: Path):
        self.root = root
        self.env = {k: v for k, v in os.environ.items() if k.upper() not in (*GIT_DROP, KEY_VARIABLE, "GITHUB_TOKEN")}
        self.env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1")
        self._files: dict[tuple[str, str], set[str]] = {}
        self._data: dict[tuple[str, str], bool] = {}

    def run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        command = ["git", "-c", "core.quotePath=false", "--attr-source=" + EMPTY_TREE, "-C", str(self.root), *args]
        try:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=self.env)
        except subprocess.TimeoutExpired:
            raise Cannot("git %s did not finish in 120 s." % args[0]) from None
        if check and done.returncode:
            raise Cannot("git %s cannot read the range." % args[0])
        return done

    def text(self, *args: str) -> str:
        return self.run(*args).stdout.decode("utf-8", "replace")

    def commit(self, name: str) -> str | None:
        done = self.run("rev-parse", "--verify", "-q", name + "^{commit}", check=False)
        return None if done.returncode else done.stdout.decode().strip()

    def required(self, name: str) -> str:
        sha = self.commit(name)
        if not sha:
            raise Cannot("A commit of the range is not in this checkout (the job needs fetch-depth: 0).")
        return sha

    def merge_base(self, one: str, other: str) -> str:
        return self.text("merge-base", one, other).strip()

    def lines_of(self, ref: str, path: str) -> set[str]:
        if (ref, path) not in self._files:
            blob = self.run("show", "%s:%s" % (ref, path), check=False)
            found = blob.stdout.decode("utf-8", "replace").split("\n") if not blob.returncode else []
            self._files[ref, path] = {line.rstrip("\r") for line in found}
        return self._files[ref, path]

    def has_path(self, ref: str, path: str) -> bool:
        return not self.run("cat-file", "-e", "%s:%s" % (ref, path), check=False).returncode

    def added_names(self, old: str, new: str) -> list[str]:
        out = self.text("diff", "--name-only", "--diff-filter=AR", "-M", "-z", old, new)
        return [name for name in out.split("\0") if name]

    def is_data(self, ref: str, path: str) -> bool:
        """Whether the file is not text: it holds a NUL and is neither UTF-16 with its mark nor UTF-8 with NULs in it."""
        if (ref, path) not in self._data:
            blob = self.run("show", "%s:%s" % (ref, path)).stdout
            marked = blob.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
            try:
                if marked:
                    blob.decode("utf-16")
                else:
                    blob.replace(b"\0", b"").decode("utf-8")
                self._data[ref, path] = False
            except UnicodeError:
                self._data[ref, path] = b"\0" in blob
        return self._data[ref, path]

    def added_lines(self, old: str, new: str):
        """(path, line number, text) of every added line. Hunks are read by their counts, so no content is taken for a
        header. `--text`: a NUL byte would otherwise hide every line of a file."""
        out = self.text("diff", "--text", "--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/",
                        "--dst-prefix=b/", "-M", "-U0", old, new)
        path, number, gone, new_lines = None, 0, 0, 0
        for raw in out.split("\n"):
            if gone or new_lines:
                if raw.startswith("-"):
                    gone -= 1
                elif raw.startswith("+"):
                    new_lines -= 1
                    if path is not None:
                        yield path, number, raw[1:].rstrip("\r")
                    number += 1
            elif raw.startswith("+++ "):
                target = raw[4:].rstrip("\t")
                if target == "/dev/null":
                    path = None
                else:
                    path = target[3:-1] if target.startswith('"') else target[2:]
            elif hunk := HUNK.match(raw):
                gone = int(hunk[1] or 1)
                number = int(hunk[2])
                new_lines = int(hunk[3] or 1)


class Change:
    """What one run has to read: commits start..head, what is public already, and the texts that are in no commit (the
    event's, and with `ask` those GitHub has for the pull request `number`, or else for each commit)."""

    def __init__(self, start: str, head: str, public: list[str], texts=(), no_secret: bool = False, ask: str = "",
                 number: int = 0):
        self.start, self.head, self.public, self.texts, self.no_secret = start, head, public, list(texts), no_secret
        self.ask, self.number = ask, number  # the repository to ask, "" for none


def pull_texts(pull: dict) -> list[tuple[str, str]]:
    return [("the pull request title", pull.get("title") or ""),
            *(("the pull request body", line) for line in (pull.get("body") or "").splitlines()),
            (BRANCH, pull["head"].get("ref") or "")]


def texts_from_github(repository: str, paths: list[str], env) -> list[tuple[str, str]]:
    """Title, body and branch name of every pull request GitHub's public API gives for `paths` of the repository."""
    api = env.get("GITHUB_API_URL") or "https://api.github.com"
    token = env.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "published-names",
               **({"Authorization": "Bearer " + token} if token else {})}
    pulls = {}
    try:
        for path in paths:
            with urlopen(Request("%s/repos/%s/%s" % (api, repository, path), headers=headers), timeout=30) as answer:
                got = json.load(answer)
            pulls.update((pull["number"], pull_texts(pull)) for pull in (got if isinstance(got, list) else [got]))
    except Exception:
        raise Cannot("The pull requests of the commits cannot be read from GitHub.") from None
    return [text for texts in pulls.values() for text in texts]


def change_of_event(git: Git, env) -> Change | None:
    """The change of the event that started the run; None when there is nothing to read."""
    event = env.get("GITHUB_EVENT_NAME", "")
    payload = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    repository = payload.get("repository") or {}
    default = repository.get("default_branch") or "main"
    origin = git.commit("origin/" + default)

    def from_default(head: str, **more) -> Change:
        if not origin:
            raise Cannot("The default branch is not in this checkout (the job needs fetch-depth: 0).")
        return Change(git.merge_base(origin, head), head, [origin], **more)

    if event == "pull_request":
        pull = payload["pull_request"]
        base, head = git.required(pull["base"]["sha"]), git.required(pull["head"]["sha"])
        source = (pull["head"].get("repo") or {}).get("full_name")
        author = (pull.get("user") or {}).get("login")
        return Change(git.merge_base(base, head), head, [base], pull_texts(pull),
                      no_secret=source != repository.get("full_name") or author == "dependabot[bot]")
    if event == "merge_group":
        group = payload["merge_group"]
        base, head = git.required(group["base_sha"]), git.required(group["head_sha"])
        # The commits of a fork name no pull request before it is merged: its number is the one in the ref of the group.
        queued = QUEUED.search(group.get("head_ref") or "")
        if not queued:
            raise Cannot("The merge group does not name its pull request.")
        return Change(base, head, [base], ask=repository["full_name"], number=int(queued[1]))
    if event == "push":
        if payload["after"] == ZERO:
            return None
        head = git.required(payload["after"])
        branch = payload["ref"].removeprefix("refs/heads/")
        lasting = branch == default or branch.startswith(LONG_LIVED)
        more = {"ask": repository["full_name"] if lasting else "", "texts": [(BRANCH, branch)]}
        before = None if payload.get("before") in (None, ZERO) else git.commit(payload["before"])
        if before and lasting:
            public = [before] if branch == default or not origin else [before, origin]
            return Change(before, head, public, **more)
        if branch == default:
            raise Cannot("The commit the default branch had before this push is not in this checkout.")
        return from_default(head, **more)
    if event == "workflow_dispatch":
        change = from_default(git.required("HEAD"))
        if change.start != change.head:
            return change
        # HEAD is on the default branch already: the run reads its last merge, so a green has always read something.
        before = git.required("HEAD^1")
        return Change(before, change.head, [before], ask=repository["full_name"])
    raise Cannot("This check does not know the event that started the run.")


def scan(git: Git, change: Change, listed: Listed | None, repo: str, env) -> tuple[dict, int]:
    """(findings, number of commits). A finding is (kind, where, path or commit, text) -> place."""
    findings: dict[tuple[str, str, str, str], str] = {}

    def add(where: str, at: str, text: str, place: str, allowed_at=None, counts=lambda kind: True) -> None:
        for kind in kinds(text, listed, allowed_at):
            if counts(kind):
                findings.setdefault((kind, where, at, text), place)

    def broken(where: str, at: str, first: str, second: str, place: str, allowed_at=None) -> None:
        """A listed name that neither line has and the two have together."""
        if listed:
            first, second = first.replace("\0", ""), second.replace("\0", "")
            names = listed.names(across(first, second)) - listed.names(first) - listed.names(second)
            if names and not (allowed_at and listed.allows(*allowed_at, names)):
                findings.setdefault(("listed name", where, at, first + "\n" + second), place)

    def files(olds: list[str], new: str) -> None:
        """What `new` adds to `olds[0]`; of a merge, only what it adds to every parent (the rest is read in the commits
        of the branches, or is public)."""
        names = git.added_names(olds[0], new)
        lines = list(git.added_lines(olds[0], new))
        for old in olds[1:]:
            in_names = set(git.added_names(old, new))
            in_lines = {(path, text) for path, _, text in git.added_lines(old, new)}
            names = [name for name in names if name in in_names]
            lines = [(path, number, text) for path, number, text in lines if (path, text) in in_lines]
        for name in names:
            if not any(git.has_path(ref, name) for ref in change.public):
                add(FILE_NAME, name, name, name, (repo, name))
        last = ("", 0, "", True)  # path, line number, text, whether it is public already
        for path, number, text in lines:
            known = any(text in git.lines_of(ref, path) for ref in change.public)
            if not known:
                add(ADDED, path, text, "%s:%d" % (path, number), (repo, path),
                    lambda kind: kind not in OF_CONTACT or not git.is_data(new, path))
            if (path, number - 1) == last[:2] and not (known and last[3]):
                broken(ADDED, path, last[2], text, "%s:%d" % (path, number - 1), (repo, path))
            last = (path, number, text, known)

    log = git.text("log", "-z", "--reverse", "--format=%H%n%P%n%an <%ae>%n%cn <%ce>%n%B", change.head,
                   "--not", change.start, *change.public, "--")
    commits = [entry.split("\n", 4) for entry in log.split("\0") if entry]
    paths = (["pulls/%d" % change.number] if change.number
             else ["commits/%s/pulls?per_page=100" % commit[0] for commit in commits])
    asked = texts_from_github(change.ask, paths, env) if change.ask else []
    before = ("", "")
    for where, text in [*change.texts, *asked]:
        add(where, "", text, where)
        if where == before[0]:
            broken(where, "", before[1], text, where)
        before = (where, text)
    for sha, parents, author, committer, message in commits:
        place = "commit %s" % sha[:12]
        # A commit GitHub wrote itself (merge button, queue, editor) signs its author with the name the account shows:
        # no commit of ours chooses it
        shown = committer.endswith(GITHUB_WRITES) and author.endswith("@users.noreply.github.com>")
        for who in [committer] if shown else [author, committer]:  # a contributor's address is public: only listed names
            add(WHO, sha, who, place, counts=lambda kind: kind == "listed name")
        lines = message.splitlines()
        for line in lines:
            add(MESSAGE, sha, line, place)
        for first, second in zip(lines, lines[1:]):
            broken(MESSAGE, sha, first, second, place)
        files(parents.split() or [EMPTY_TREE], sha)
    return findings, len(commits)


def repository_name(git: Git, env) -> str:
    name = env.get("GITHUB_REPOSITORY")
    if not name:
        url = git.run("remote", "get-url", "origin", check=False).stdout.decode("utf-8", "replace").strip().rstrip("/")
        match = re.search(r"[:/]([^/:]+/[^/:]+?)(?:\.git)?$", url)
        name = match[1] if match else ""
    return name.lower()


def say_not_checked(env) -> None:
    text = "The listed names were %s (this pull request gets no secret)." % NOT_CHECKED
    print("::notice title=published-names::" + text)
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write("published-names: " + text + "\n")


def report(findings: dict, change: Change) -> None:
    print("published-names: RED. This change would publish what we do not publish.")
    for (kind, where), count in sorted(Counter((kind, where) for kind, where, _, _ in findings).items()):
        print("  %d x %s in %s" % (count, kind, where))
    print("Nothing is named here, this log is public. A title and a body are those of the pull request.")
    print("For the lines, the files and the commits, on a PC with %s in the environment:" % KEY_VARIABLE)
    public = "".join(" --public " + ref for ref in change.public)
    print("  python -I <core checkout>/.github/actions/published-names/published_names.py --root <this repository>"
          " --range %s..%s%s --show" % (change.start, change.head, public))
    print("A name that is in a commit stays in the history: the change goes on a new branch without that commit.")


def check(args, env) -> int:
    if args.show and env.get("GITHUB_ACTIONS"):
        raise Cannot("--show prints places and is refused in a run.")
    git = Git(Path(args.root or env.get("GITHUB_WORKSPACE") or "."))
    if git.text("rev-parse", "--is-shallow-repository").strip() != "false":
        raise Cannot("This checkout is shallow: the job needs fetch-depth: 0.")
    if args.range:
        start, _, head = args.range.partition("..")
        start, head = git.required(start), git.required(head or "HEAD")
        change = Change(start, head, [git.required(ref) for ref in args.public] or [start])
    else:
        change = change_of_event(git, env)
        if change is None:
            print("published-names: a branch was deleted, nothing to read.")
            return 0
    key = (env.get(KEY_VARIABLE) or "").strip()
    listed = Listed(Path(args.list), key) if key else None
    findings, commits = scan(git, change, listed, repository_name(git, env), env)
    if findings:
        report(findings, change)
        if args.show:
            for (kind, where, _, _), place in findings.items():
                print("  %s  [%s in %s]" % (place, kind, where))
    if not listed:
        if not change.no_secret:
            raise Cannot("%s is not set: the listed names were not checked. It is an organization secret that the job "
                         "passes to the action as `key`." % KEY_VARIABLE)
        say_not_checked(env)
    if findings:
        return 1
    print("published-names: clean (%d commit(s))." % commits)
    return 0


def main(argv: list[str] | None = None, env=None) -> int:
    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(description="What enters a public repository.")
    parser.add_argument("--root", help="the repository; default GITHUB_WORKSPACE, else the current directory")
    parser.add_argument("--list", default=str(Path(__file__).with_name("names.hmac")), help="the keyed list")
    parser.add_argument("--range", help="A..B instead of the range of the event")
    parser.add_argument("--public", action="append", default=[], help="with --range: a commit whose content is public")
    parser.add_argument("--show", action="store_true", help="print the places; refused in a run")
    args = parser.parse_args(argv)
    try:
        return check(args, env)
    except Cannot as why:
        print("published-names: RED. %s" % why)
    except Exception as error:  # a traceback could quote a line of the change into a public log
        print("published-names: RED. The check failed (%s)." % type(error).__name__)
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    sys.exit(main())
