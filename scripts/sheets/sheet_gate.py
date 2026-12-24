#!/usr/bin/env python3
"""Blocks the merge of a pull request that has no complete questions sheet.

Two ways to run it:

  Hook (the pre-tool-use hook of the agent host, on its shell tools): reads the tool call as JSON on
  stdin. If the command merges a pull request of the series, the core or the wrapper
  (`gh pr merge <N>`, or `enqueuePullRequest` with `gh pr view <N>`), it checks that PR's sheet
  and exits 2 with the reasons on stderr when the sheet is missing or incomplete; any other
  command passes (exit 0).

  By hand:  python -I sheet_gate.py --check <series|core|wrapper> <N>

The sheets of a PR are the files `<coordination folder>/<stream>/<sheets subfolder>/<patch>.md`
whose header (first 20 lines) has the line `PR: <organization>/<repo>#<N>` (question_sheet.py
writes it with `--pr`); a PR made of several patches has one sheet per patch. The old name
`<key>-<N>.md` counts too. Skeletons and comparisons (`*.skeleton.md`, `*.compare.md`) are never
sheets. A sheet with the header line `Release: <tag>` is a PROCESS sheet
(question_sheet.py --process), not the sheet of a patch. The PR may be merged when:
  1. together, its patch sheets have a row for every question the skeleton of question_sheet.py
     gives for the PR's files (the first rule sections first; the release area for a release/
     branch);
  2. no row of them answers "not yet proven" or leaves the answer or the proof empty;
  3. the process questions of the PR are answered: the one process sheet whose header names the PR
     has, in its sections "Release" and "PR <ref>", every row of `question_sheet.py --process`
     with answer and proof (more than one sheet names the PR: blocked); with no process sheet,
     the patch sheets together must already have every process row (release and per PR)
     answered, as the old sheets do.

Every value of one workspace (paths, repositories, the words the sheets are written in, the
messages) is read from the local configuration, see tools_config.py.

Python 3 stdlib only, plus `gh`.
"""
import atexit
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tools_config  # noqa: E402
import question_sheet  # noqa: E402  (split_cells, last_group)

CFG = tools_config.section("sheet_gate")
MSG = CFG["messages"]
WORDS = CFG["words"]
ROOT = os.path.normpath(CFG["paths"]["repos_root"])
COORD = os.path.normpath(os.environ.get("INVISIBLE_COORD", CFG["paths"]["coord_dir"]))
SHEETS_SUBDIR = CFG["paths_extra"]["sheets_subdir"]

REPOS = {key: repo["slug"] for key, repo in CFG["repos"].items()}
CLONES = {key: repo["clone"] for key, repo in CFG["repos"].items()}
ELLIPSIS = " " + chr(0x2026)
# The short sheets start with a release: a PR needs a process sheet when it was opened after the
# series release PROCESS_SHEET_AFTER was published (its `publishedAt` on GitHub against the PR's
# `createdAt`, ISO UTC). A draft or a missing release: every PR keeps the old rule. GitHub not
# readable: the old rule, said plainly in NOTES (never silently either way). A PR under the old
# rule with no process sheet naming it is judged exactly as before: against the skeleton of
# question_sheet_legacy.py (every question in the patch's sheet, process questions included),
# with no process sheet asked. A process sheet that names the PR counts whatever the date.
PROCESS_SHEET_AFTER = CFG["process_sheet_after"]
PROCESS_SHEET_FROM = None   # a fixed ISO date instead of the release: for the tests only
NOTES = []                  # what the gate says without blocking (printed by --check and by the hook)


def process_sheet_from():
    """ISO UTC time from which a PR needs a process sheet, or None while PROCESS_SHEET_AFTER is not
    published, or when GitHub cannot be read (then a line in NOTES says so)."""
    if PROCESS_SHEET_FROM:
        return PROCESS_SHEET_FROM
    why = None
    try:
        out = subprocess.run(["gh", "release", "view", PROCESS_SHEET_AFTER, "-R", REPOS["series"],
                              "--json", "isDraft,publishedAt"], capture_output=True, text=True, encoding="utf-8", timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        out, why = None, str(e)
    if out is not None and out.returncode != 0:
        if "release not found" in (out.stderr or "").lower():
            return None
        why = (out.stderr or "").strip()[-300:] or MSG["exit_code"] % out.returncode
    if why is None:
        try:
            data = json.loads(out.stdout or "{}")
        except ValueError as e:
            why = MSG["unreadable_response"] % e
        else:
            if data.get("isDraft") or not data.get("publishedAt"):
                return None
            return data["publishedAt"]
    note = MSG["note_github_unreadable"] % (PROCESS_SHEET_AFTER, why)
    if note not in NOTES:
        NOTES.append(note)
    return None


def _old_rule(created, start):
    """True when the PR keeps the rule before the short sheets (an unknown PR date is not old)."""
    return bool(created) and (start is None or created < start)


LEGACY_SCRIPT = "question_sheet_legacy.py"
NOT_PROVEN = re.compile(WORDS["not_proven_re"], re.I)


def repo_key(name):
    """'<organization>/core', '<user>/invisible_core', a remote URL... -> key or None."""
    n = (name or "").lower().rstrip("/")
    if n.endswith(".git"):
        n = n[:-4]
    n = n.split("/")[-1].split(":")[-1]
    if "antidetect" in n:
        return "series"
    if n in ("core", "invisible_core", "invisible-core"):
        return "core"
    if n in ("playwright", "invisible_playwright", "invisible-playwright"):
        return "wrapper"
    return None


def remote_of(cwd):
    try:
        out = subprocess.run(["git", "-C", cwd, "remote", "get-url", "origin"],
                             capture_output=True, text=True, encoding="utf-8", timeout=20)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def find_merges(command, cwd):
    """[(key, N)] for every merge of a PR of ours in the command."""
    found = []
    flat = command.replace("\\\n", " ")
    for m in re.finditer(r"\bgh\s+pr\s+merge\b([^;&|\n]*)", flat):
        found.append(_target(m.group(1), cwd))
    if "enqueuePullRequest" in flat:
        for m in re.finditer(r"\bgh\s+pr\s+view\b([^;&|\n)]*)", flat):
            found.append(_target(m.group(1), cwd))
    return [f for f in found if f and f[0]]


def _target(args, cwd):
    try:
        toks = shlex.split(args, posix=True)
    except ValueError:
        toks = args.split()
    num, repo, c = None, None, cwd
    i = 0
    while i < len(toks):
        t = toks[i]
        if t in ("-R", "--repo") and i + 1 < len(toks):
            repo = toks[i + 1]
            i += 2
            continue
        if t.startswith("--repo="):
            repo = t.split("=", 1)[1]
        elif num is None and re.fullmatch(r"#?\d+", t):
            num = int(t.lstrip("#"))
        elif num is None:
            m = re.search(r"/pull/(\d+)", t)
            if m:
                num = int(m.group(1))
                repo = repo or t.split("/pull/")[0]
        i += 1
    key = repo_key(repo) if repo else repo_key(remote_of(c))
    if num is None:
        return (key, None) if key else None
    return (key, num)


NOT_SHEETS = (".skeleton.md", ".compare.md")
PR_LINE = re.compile(r"^\s*%s\s*(.+)$" % re.escape(WORDS["pr_label"]), re.M)
RELEASE_LINE = re.compile(r"^\s*%s\s*(\S.*?)\s*$" % re.escape(WORDS["release_label"]), re.M)
PR_REF = re.compile(r"(?:[\w.-]+/)?([\w.-]+)\s*#\s*(\d+)")


def read_sheet(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def candidate_files():
    for path in sorted(glob.glob(os.path.join(COORD, "*", SHEETS_SUBDIR, "*.md"))):
        if not path.endswith(NOT_SHEETS):
            yield path


def head_of(text):
    return "\n".join(text.replace("\r\n", "\n").split("\n")[:20])


def release_of(text):
    """The tag of the release line of the header: a process sheet has one, a patch sheet not."""
    m = RELEASE_LINE.search(head_of(text))
    return m.group(1) if m else None


def declared_prs(text):
    """{(key, N)} named by the PR lines of the sheet's header."""
    head = head_of(text)
    out = set()
    for line in PR_LINE.findall(head):
        for repo, num in PR_REF.findall(line):
            key = repo_key(repo)
            if key:
                out.add((key, int(num)))
    return out


def sheet_paths(key, num, process=False):
    """The sheets of the PR: a header PR line naming it, or the old name `<key>-<N>.md`. The patch
    sheets, or with process=True the process sheets (release line in the header), which only a PR
    line names."""
    hits = []
    for path in candidate_files():
        try:
            text = read_sheet(path)
        except OSError:
            text = None
        if text is not None and (release_of(text) is not None) != process:
            continue
        old_name = not process and os.path.basename(path) == "%s-%d.md" % (key, num)
        if old_name or (text is not None and (key, num) in declared_prs(text)):
            hits.append(path)
    return hits


def mentions(key, num):
    """Sheets that name the PR only in their text: a hint, never a binding."""
    name = re.compile(r"%s\s*#\s*%d\b" % (re.escape(REPOS[key]), num))
    out = []
    for path in candidate_files():
        try:
            text = read_sheet(path)
        except OSError:
            continue
        if name.search(text) and re.search(r"^\|\s*\d+\s*\|", text, re.M):
            out.append(path)
    return out


def sheet_rows(text):
    """[(tag, answer, proof)] of the sheet's table."""
    rows = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if not re.match(r"^\|\s*\d+\s*\|", line):
            continue
        cells = question_sheet.split_cells(line)
        if len(cells) < 2:
            continue
        tag = question_sheet.last_group(cells[1])
        if not tag:
            continue
        rows.append((tag, cells[2] if len(cells) > 2 else "", cells[3] if len(cells) > 3 else ""))
    return rows


def unanswered(rows):
    bad = []
    for tag, ans, proof in rows:
        if NOT_PROVEN.search(ans) or NOT_PROVEN.search(proof) or not ans.strip() or not proof.strip():
            bad.append(tag)
    return bad


def pr_info(key, num):
    """(every file the PR touches, head branch, createdAt). The file list is paged: `gh pr view` stops
    at 100."""
    out = subprocess.run(["gh", "pr", "view", str(num), "-R", REPOS[key], "--json", "headRefName,createdAt"],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    if out.returncode != 0:
        raise RuntimeError("gh pr view %d -R %s: %s" % (num, REPOS[key], out.stderr.strip()))
    info = json.loads(out.stdout)
    branch = info.get("headRefName") or ""
    created = info.get("createdAt") or ""
    files = subprocess.run(["gh", "api", "--paginate", "repos/%s/pulls/%d/files?per_page=100" % (REPOS[key], num),
                            "--jq", ".[].filename"], capture_output=True, text=True, encoding="utf-8", timeout=180)
    if files.returncode != 0:
        raise RuntimeError("gh api pulls/%d/files -R %s: %s" % (num, REPOS[key], files.stderr.strip()))
    return [l for l in files.stdout.splitlines() if l.strip()], branch, created


def work_folder():
    """A folder for the files of this run; it goes with the process."""
    folder = tempfile.mkdtemp(prefix="sheet-gate-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    return folder


def missing_rows(key, num, files, branch, existing, script="question_sheet.py"):
    """(tags the skeleton of the PR asks for and the sheets lack or answer with an old question,
    every tag of the skeleton)."""
    tmp = work_folder()
    skel = os.path.join(tmp, "s.skeleton.md")
    comp = os.path.join(tmp, "s.compare.md")
    cmd = [sys.executable, "-I", "-X", "utf8", os.path.join(HERE, script), "--patch", "%s-%d" % (key, num),
           "--out", skel, "--existing", existing, "--compare-out", comp,
           "--local-root", ROOT]
    for k, clone in CLONES.items():
        cmd += ["--repo-root", "%s=%s" % (k, clone)]
    if files:
        cmd += ["--files", "%s=%s" % (key, ",".join(files))]
    if branch.startswith("release/"):
        cmd += ["--area", "release"]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=300)
    if out.returncode != 0 or not os.path.exists(comp):
        raise RuntimeError("%s failed: %s" % (script, out.stderr.strip()[-800:]))
    text = open(comp, encoding="utf-8").read()
    m = re.search(r"## %s \(\d+\)\n\n(.*?)\n\n## " % re.escape(WORDS["compare_only_skeleton"]), text, re.S)
    lines = m.group(1).split("\n") if m else []
    missing = [re.match(r"- `([^`]*)`", l).group(1) for l in lines if re.match(r"- `", l)]
    # A tag is a position in its source: after a rule is moved or removed the same tag can name
    # another question. A row whose question is not the skeleton's question of today is missing too.
    skel_text = read_sheet(skel)
    changed = changed_tags(skel_text, open(existing, encoding="utf-8-sig", errors="replace").read())
    return missing + ["%s (%s)" % (t, WORDS["changed_suffix"]) for t in changed], set(question_texts(skel_text))


def changed_tags(skeleton_text, sheet_text):
    """Tags the sheet has whose question is no longer the skeleton's question of today."""
    want = question_texts(skeleton_text)
    have = {}
    for tag, q in question_pairs(sheet_text):
        have.setdefault(tag, set()).add(q)
    return [t for t, q in want.items() if t in have and q not in have[t]]


def _norm(q):
    return re.sub(r"\s+", " ", q.replace("\\|", "|")).strip().rstrip("?").strip().lower()


def question_pairs(text):
    """[(tag, normalized question)] of a sheet's or skeleton's table."""
    out = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if not re.match(r"^\|\s*\d+\s*\|", line):
            continue
        cells = question_sheet.split_cells(line)
        if len(cells) < 2:
            continue
        tag = question_sheet.last_group(cells[1])
        if not tag:
            continue
        cell = cells[1].strip()
        out.append((tag, _norm(cell[:len(cell) - len(tag) - 2])))
    return out


def question_texts(text):
    return dict(question_pairs(text))


def sections(text):
    """{heading of a `## ` section (spaces squeezed, none around `#`): its text}; what comes
    before the first heading is under the empty heading."""
    out, name, buf = {}, "", []
    for line in text.replace("\r\n", "\n").split("\n"):
        m = re.match(r"^##\s+(.*?)\s*$", line)
        if m:
            out[name] = "\n".join(buf)
            name, buf = re.sub(r"\s*#\s*", "#", re.sub(r"\s+", " ", m.group(1))), []
        else:
            buf.append(line)
    out[name] = "\n".join(buf)
    return out


def process_skeleton(key, num, release):
    """Text of the skeleton `question_sheet.py --process --release <tag> --pr <ref>` writes for the PR."""
    ref = "%s#%d" % (REPOS[key], num)
    tmp = work_folder()
    skel = os.path.join(tmp, "p.skeleton.md")
    cmd = [sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "question_sheet.py"), "--process", "--release", release,
           "--pr", ref, "--out", skel, "--local-root", ROOT]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=300)
    if out.returncode != 0 or not os.path.exists(skel):
        raise RuntimeError("question_sheet.py --process failed: %s" % (out.stderr.strip()[-800:]))
    return read_sheet(skel)


def too_long(tags, n=15):
    return ", ".join(tags[:n]) + (ELLIPSIS if len(tags) > n else "")


def process_reasons(key, num, patch_texts, old_rule=False):
    """(reasons the process questions of the PR (sections "Release" and "PR <ref>") are not answered,
    tags of process rows whose answer the patch sheets must have). old_rule: the PR was opened before
    the start of the short sheets (process_sheet_from); with no process sheet naming it, no process
    row is asked to be there, and only those the patch sheets have must be answered (the second
    item)."""
    ref = "%s#%d" % (REPOS[key], num)
    command = MSG["process_command"] % ref
    procs = sheet_paths(key, num, process=True)
    if len(procs) > 1:
        return [MSG["process_multiple"] % (ref, ", ".join(os.path.basename(p) for p in procs))], set()
    try:
        if procs:
            text = read_sheet(procs[0])
            skel = sections(process_skeleton(key, num, release_of(text)))
            have = sections(text)
            reasons = []
            for head in (h for h in skel if h):
                name = os.path.basename(procs[0])
                want, got = skel[head], have.get(head, "")
                rows = sheet_rows(got)
                present = {t for t, _, _ in rows}
                miss = [t for t in question_texts(want) if t not in present]
                miss += ["%s (%s)" % (t, WORDS["changed_suffix"]) for t in changed_tags(want, got)]
                if miss:
                    reasons.append(MSG["process_missing_rows"] % (name, head, len(miss), too_long(miss)))
                wanted = set(question_texts(want))
                bad = [t for t in unanswered(rows) if t in wanted]
                if bad:
                    reasons.append(MSG["process_unanswered"] % (name, head, len(bad), too_long(bad)))
            return reasons, set()
        skel_text = process_skeleton(key, num, "x")
        if old_rule:
            return [], set(question_texts(skel_text))
        # No process sheet: the patch sheets must already have every process row, answered.
        together = "\n".join(patch_texts)
        rows = sheet_rows(together)
        wanted = question_texts(skel_text)
        answered = {t for t, a, p in rows if not unanswered([(t, a, p)])}
        present = {t for t, _, _ in rows}
        miss = [t for t in wanted if t not in present]
        miss += ["%s (%s)" % (t, WORDS["changed_suffix"]) for t in changed_tags(skel_text, together)]
        bad = [t for t in wanted if t in present and t not in answered]
        if miss or bad:
            return [MSG["process_no_sheet"] % (ref, len(miss), len(bad), too_long(miss + bad, 8), command)], set()
        return [], set()
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
        return [MSG["process_failed"] % e], set()


def check(key, num):
    """List of reasons the merge is blocked; empty = it may go on."""
    ref = "%s#%d" % (REPOS[key], num)
    hits = sheet_paths(key, num)
    if not hits:
        hint = mentions(key, num)
        return [MSG["no_sheet"] % (ref, ref, (MSG["no_sheet_hint"] + ", ".join(hint)) if hint
                                   else MSG["no_sheet_start"])]
    reasons = []
    texts = [read_sheet(path) for path in hits]
    tmp = work_folder()
    together = os.path.join(tmp, "together.md")
    with open(together, "w", encoding="utf-8") as f:
        f.write("\n".join(texts))
    failure = None
    miss, wanted, files, created = [], None, [], None
    legacy = old_rule = False
    try:
        files, branch, created = pr_info(key, num)
        old_rule = _old_rule(created, process_sheet_from())
        # A PR under the old rule with no process sheet naming it is judged as before the short
        # sheets: the old skeleton, no process sheet asked.
        legacy = old_rule and not sheet_paths(key, num, process=True)
        miss, wanted = missing_rows(key, num, files, branch, together,
                                    script=LEGACY_SCRIPT if legacy else "question_sheet.py")
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
        failure = MSG["rows_failed"] % e
    proc, process_tags = ([], set()) if legacy else process_reasons(key, num, texts, old_rule)
    for path, text in zip(hits, texts):
        # A row of a question the skeleton no longer has (a rule removed or moved) blocks nothing,
        # except a process row of an old-rule PR: the sheet has it, so it is answered.
        bad = [t for t in unanswered(sheet_rows(text))
               if wanted is None or t in wanted or t in process_tags]
        if bad:
            reasons.append(MSG["unanswered"] % (path, len(bad), ", ".join(bad[:15]) +
                                                (ELLIPSIS if len(bad) > 15 else "")))
    if failure:
        return reasons + [failure] + proc
    if miss:
        reasons.append(MSG["rows_missing"] % (ref, ", ".join(os.path.basename(h) for h in hits),
                                              len(miss), len(files), ", ".join(miss[:15]) +
                                              (ELLIPSIS if len(miss) > 15 else "")))
    return reasons + proc


def hook():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if data.get("tool_name") not in ("Bash", "PowerShell"):
        return 0
    command = (data.get("tool_input") or {}).get("command") or ""
    cwd = data.get("cwd") or os.getcwd()
    merges = find_merges(command, cwd)
    if not merges:
        return 0
    reasons = []
    for key, num in merges:
        if num is None:
            reasons.append(MSG["merge_no_number"] % REPOS[key])
            continue
        reasons += check(key, num)
    if reasons:
        sys.stderr.write(MSG["merge_blocked"] + "\n- ".join(reasons + [MSG["note_prefix"] + n for n in NOTES]) + "\n")
        return 2
    if NOTES:
        # Not blocking, but never silent: the agent host shows a hook's systemMessage to the user.
        print(json.dumps({"systemMessage": MSG["hook_message"] + "; ".join(NOTES)}, ensure_ascii=False))
    return 0


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if len(argv) >= 2 and argv[1] == "--check":
        if len(argv) != 4 or argv[2] not in REPOS or not argv[3].isdigit():
            sys.stderr.write(MSG["usage"])
            return 64
        reasons = check(argv[2], int(argv[3]))
        for n in NOTES:
            sys.stderr.write(MSG["note_prefix"] + "%s\n" % n)
        if reasons:
            sys.stderr.write(MSG["blocked"] + "\n- ".join(reasons) + "\n")
            return 2
        print(MSG["ok"] % (REPOS[argv[2]], argv[3]))
        return 0
    return hook()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
