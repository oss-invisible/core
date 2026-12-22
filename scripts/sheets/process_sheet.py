#!/usr/bin/env python3
"""process_sheet.py: fills the factual rows of the process sheet of a release.

The sheet is written (as a skeleton, rows born "not yet proven") by question_sheet.py. This script
reads the facts that GitHub, the clones' `main` and the files of the coordination folder can give,
and writes them into the rows that still answer "not yet proven". It never judges what a machine
cannot see, never touches a cell a person wrote, and writes the file beside it and renames it over.

    python -I process_sheet.py <sheet> [--since <ISO date>]

Sections it reads: `## PR <owner/repo>#<N>` and `## Release`. A row is recognised by the tag in
brackets at the end of its second cell (question_sheet.split_cells / question_sheet.last_group), and
the question by the beginning of its text (never by the number in the tag).

  PR section:   identity without AI attribution; the run on the exact head; branch and PR with the
                `gate` check green; who opened the PR; who merged it; the three merge-method rows
                (merged PR only); the row of the regression registry.
  Release:      the rows about how the work was organised get only references `file:line` (at most
                5) in the proof; the build row gets the count of the lines of the lock log since
                `--since` (the log has one line per command, written when the command ends). The
                answer of those rows stays "not yet proven": a person closes them.

A proof written by this script starts with the configured mark followed by the time; only such a
proof (or the "not yet proven" one) is rewritten on a later run. Every table and every sentence is
read from the local configuration (tools_config, section "process_sheet"). Python 3 stdlib only,
plus `gh` and `git`.
"""
import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tools_config  # noqa: E402
import question_sheet  # noqa: E402  (split_cells, last_group)
from sheet_gate import CLONES, repo_key  # noqa: E402

CFG = tools_config.section("process_sheet")
W = CFG["words"]
COORD_ENV = "SHEET_COORD_DIR"
DEFAULT_COORD = os.path.normpath(os.environ.get(COORD_ENV) or CFG["paths"]["coord_dir"])
DEFAULT_REPOS_ROOT = os.path.normpath(CFG["paths"]["repos_root"])

MARK = CFG["mark"]
NOT_PROVEN = re.compile(CFG["not_proven_regex"], re.I)
NOT_PROVEN_TEXT = CFG["not_proven_text"]
EXPECTED_IDENTITY = {owner: tuple(pair) for owner, pair in CFG["identities"].items()}
AI_PATTERNS = [(name, re.compile(rx, re.I)) for name, rx in CFG["ai_patterns"]]
PR_FIELDS = ("number,state,title,body,author,mergedBy,mergeCommit,mergedAt,createdAt,"
             "headRefOid,headRefName,baseRefName,url,statusCheckRollup")
GATE_NAME = CFG["gate_check_name"]
PR_HEADER = re.compile(CFG["pr_header_regex"])
RELEASE_HEADER = re.compile(CFG["release_header_regex"])
REGISTRY_FILE = CFG["registry_file"]
REGISTRY_DIRS = CFG["registry_dirs"]


class CmdError(Exception):
    """A command (gh, git) failed."""


def default_run(argv):
    """Runs a command and returns its stdout; raises CmdError when it fails."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        raise CmdError("%s: %s" % (" ".join(argv[:3]), e))
    if p.returncode != 0:
        raise CmdError("%s: exit %d: %s" % (" ".join(argv[:4]), p.returncode,
                                            (p.stderr or "").strip()[:300]))
    return p.stdout


def parse_json_stream(text):
    """`gh api --paginate` prints one JSON value per page, back to back."""
    dec = json.JSONDecoder()
    text = text.strip()
    out, i = [], 0
    while i < len(text):
        obj, j = dec.raw_decode(text, i)
        out.append(obj)
        i = j
        while i < len(text) and text[i].isspace():
            i += 1
    return out


def flat_list(text):
    res = []
    for o in parse_json_stream(text):
        if isinstance(o, list):
            res.extend(o)
        else:
            res.append(o)
    return res


def esc(s):
    """A table cell: no newline, pipes escaped (question_sheet.split_cells splits on a bare pipe)."""
    return re.sub(r"(?<!\\)\|", r"\\|", re.sub(r"\s*\n\s*", " ", str(s))).strip()


def norm(q):
    q = q.replace("`", "").replace("\u2019", "'")
    return re.sub(r"\s+", " ", q).strip().lower()


def parse_iso(s):
    """ISO date or datetime (Z or offset) -> aware UTC datetime, or None."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.astimezone(datetime.timezone.utc)


# --------------------------------------------------------------------------
# The sources: every call of gh or git goes through ctx.run (injected in tests).
# --------------------------------------------------------------------------
class Ctx:
    def __init__(self, run, coord, repos_root, since, now):
        self.run = run
        self.coord = coord
        self.repos_root = repos_root
        self.since = since
        self.now = now
        self.cache = {}
        self.errors = []

    def cached(self, key, fn):
        if key not in self.cache:
            self.cache[key] = fn()
        return self.cache[key]

    def pr(self, repo, n):
        argv = ["gh", "pr", "view", str(n), "-R", repo, "--json", PR_FIELDS]
        return self.cached(("pr", repo, n), lambda: json.loads(self.run(argv)))

    def commits(self, repo, n):
        argv = ["gh", "api", "repos/%s/pulls/%d/commits" % (repo, n), "--paginate"]
        return self.cached(("commits", repo, n), lambda: flat_list(self.run(argv)))

    def files(self, repo, n):
        argv = ["gh", "api", "repos/%s/pulls/%d/files" % (repo, n), "--paginate"]
        return self.cached(("files", repo, n), lambda: flat_list(self.run(argv)))

    def commit(self, repo, oid):
        argv = ["gh", "api", "repos/%s/commits/%s" % (repo, oid)]
        return self.cached(("commit", repo, oid), lambda: json.loads(self.run(argv)))

    def merge_runs(self, repo, oid):
        argv = ["gh", "api", "repos/%s/actions/runs?event=merge_group&head_sha=%s" % (repo, oid)]
        data = self.cached(("mg", repo, oid), lambda: json.loads(self.run(argv)))
        return data.get("workflow_runs", [])

    def clone(self, repo):
        """The clone of a repo: its folder name (from CLONES) under the repos root."""
        key = repo_key(repo)
        if not key:
            return None
        return os.path.join(self.repos_root, os.path.basename(os.path.normpath(CLONES[key])))

    def registry(self, repo):
        """(path in the repo, clone) of the regression registry, read from the clone's origin/main."""
        def find():
            d = self.clone(repo)
            if not d:
                raise CmdError(W["no_clone"] % repo)
            tree = self.run(["git", "-C", d, "ls-tree", "-r", "--name-only", "origin/main"])
            names = [t.strip() for t in tree.splitlines()
                     if os.path.basename(t.strip()) == REGISTRY_FILE]

            def rank(p):
                for i, prefix in enumerate(REGISTRY_DIRS):
                    if p.startswith(prefix):
                        return i
                return len(REGISTRY_DIRS)
            names.sort(key=lambda p: (rank(p), p))
            for p in names:
                try:
                    data = json.loads(self.run(["git", "-C", d, "show", "origin/main:" + p]))
                except (CmdError, ValueError):
                    continue
                if isinstance(data, list) and data and all(isinstance(e, dict) and "fix" in e and "test" in e
                                                           for e in data):
                    return p, d
            raise CmdError(W["no_registry"] % d)
        return self.cached(("registry", repo), find)


def cmdline(argv):
    return " ".join(a if re.fullmatch(r"[\w./:=,@#%+-]+", a) else '"%s"' % a for a in argv)


def proof_of(ctx, text):
    return "%s %s] %s" % (MARK, ctx.now.strftime("%Y-%m-%dT%H:%MZ"), esc(text))


# --------------------------------------------------------------------------
# PR rows. Each filler returns (answer, proof): answer None keeps "not yet proven"
# (only the proof is written); a filler returns None to leave the row alone.
# --------------------------------------------------------------------------
def fill_identity(ctx, repo, n):
    commits = ctx.commits(repo, n)
    info = ctx.pr(repo, n)
    owner = repo.split("/")[0]
    exp = EXPECTED_IDENTITY.get(owner)
    cmd = cmdline(["gh", "api", "repos/%s/pulls/%d/commits" % (repo, n), "--paginate"])
    cmd += " ; " + cmdline(["gh", "pr", "view", str(n), "-R", repo, "--json", "title,body"])
    if not commits:
        return None, proof_of(ctx, W["no_commits_read"] % cmd)
    labels = {"author": W["role_author"], "committer": W["role_committer"]}
    pairs = {"author": {}, "committer": {}}
    bad, ai = [], []
    for c in commits:
        cm = c.get("commit", {})
        sha = c.get("sha", "")
        for role in ("author", "committer"):
            p = cm.get(role) or {}
            ident = (p.get("name", ""), p.get("email", ""))
            lab = labels[role]
            pairs[role].setdefault(ident, []).append(sha)
            if exp and (ident[0] != exp[0] or ident[1].lower() != exp[1].lower()):
                bad.append(W["identity_bad_item"] % (lab, sha[:7], ident[0], ident[1]))
        for name, rx in AI_PATTERNS:
            if rx.search(cm.get("message", "")):
                ai.append(W["ai_in_commit"] % (name, sha[:7]))
    for field in ("title", "body"):
        for name, rx in AI_PATTERNS:
            if rx.search(info.get(field) or ""):
                ai.append(W["ai_in_pr"] % (name, W["pr_title_word"] if field == "title" else W["pr_body_word"]))

    def show(d):
        return "; ".join("%s <%s> x%d" % (k[0], k[1], len(v)) for k, v in sorted(d.items()))
    facts = (W["identity_facts"]
             % (len(commits), commits[0].get("sha", "")[:7], commits[-1].get("sha", "")[:7],
                show(pairs["author"]), show(pairs["committer"]), len(ai),
                " (%s)" % ", ".join(ai) if ai else "",
                "%s <%s>" % exp if exp else W["expected_undefined"] % owner))
    if len(commits) >= 250:
        facts += W["identity_truncated"]
    proof = proof_of(ctx, "`%s`: %s" % (cmd, facts))
    if not exp:
        return None, proof
    if bad or ai:
        why = []
        if bad:
            why.append(W["identity_why_bad"] % ", ".join(bad[:6]) + (", ..." if len(bad) > 6 else ""))
        if ai:
            why.append(W["identity_why_ai"] % ", ".join(ai[:6]))
        return W["identity_no"] % "; ".join(why), proof
    return W["identity_yes"] % (len(commits), exp[0], exp[1]), proof


def run_id_of(url):
    m = re.search(r"/actions/runs/(\d+)", url or "")
    return m.group(1) if m else None


def job_id_of(url):
    m = re.search(r"/job/(\d+)", url or "")
    return m.group(1) if m else None


def classify(entry):
    """-> (kind, name, run_id, job_id, workflow, completed_at); kind: green|skipped|red|pending."""
    if entry.get("__typename") == "StatusContext" or "context" in entry:
        st = (entry.get("state") or "").upper()
        kind = {"SUCCESS": "green", "FAILURE": "red", "ERROR": "red"}.get(st, "pending")
        url = entry.get("targetUrl")
        return kind, entry.get("context", "?"), run_id_of(url), job_id_of(url), "", ""
    url = entry.get("detailsUrl")
    if (entry.get("status") or "").upper() != "COMPLETED":
        kind = "pending"
    else:
        c = (entry.get("conclusion") or "").upper()
        kind = ("green" if c in ("SUCCESS", "NEUTRAL") else "skipped" if c == "SKIPPED"
                else "red")
    return (kind, entry.get("name", "?"), run_id_of(url), job_id_of(url),
            entry.get("workflowName", ""), entry.get("completedAt", ""))


def fill_run(ctx, repo, n):
    info = ctx.pr(repo, n)
    head = info.get("headRefOid", "")
    cmd = cmdline(["gh", "pr", "view", str(n), "-R", repo, "--json", "headRefOid,statusCheckRollup"])
    checks = [classify(e) for e in info.get("statusCheckRollup") or []]
    if not head or not checks:
        return None, proof_of(ctx, W["run_unknown"] % (cmd, head or "?", len(checks)))
    no_run = W["no_run_key"]
    runs = {}
    for kind, name, rid, jid, wf, _ in checks:
        r = runs.setdefault(rid or no_run, {"wf": wf, "k": {}})
        r["k"][kind] = r["k"].get(kind, 0) + 1
        r["wf"] = r["wf"] or wf
    runs_txt = "; ".join(W["run_group"] % (rid, r["wf"] or "?",
                                           ", ".join("%d %s" % (v, k) for k, v in sorted(r["k"].items())))
                         for rid, r in runs.items())
    red = [W["run_red_item"] % (c[1], c[2]) for c in checks if c[0] == "red"]
    pend = [c[1] for c in checks if c[0] == "pending"]
    facts = W["run_facts"] % (head, len(checks), runs_txt)
    proof = proof_of(ctx, "`%s`: %s" % (cmd, facts))
    if red:
        return W["run_no"] % (head[:12], ", ".join(red[:8])), proof
    if pend:
        return None, proof_of(ctx, W["run_pending"] % (cmd, facts, ", ".join(pend[:8])))
    ids = ", ".join(rid for rid in runs if rid != no_run)
    ngreen = sum(1 for c in checks if c[0] == "green")
    nskip = sum(1 for c in checks if c[0] == "skipped")
    return W["run_yes"] % (head[:12], len(checks), ngreen, nskip, ids or W["not_available"]), proof


def fill_gate(ctx, repo, n):
    info = ctx.pr(repo, n)
    head = info.get("headRefOid", "")
    cmd = cmdline(["gh", "pr", "view", str(n), "-R", repo, "--json",
                   "headRefOid,headRefName,baseRefName,statusCheckRollup"])
    checks = [classify(e) for e in info.get("statusCheckRollup") or []]
    gates = [c for c in checks if c[1].lower() == GATE_NAME or c[1].lower().endswith("/ " + GATE_NAME)]
    ref = W["gate_ref"] % (info.get("headRefName"), info.get("baseRefName"), head)
    if not gates:
        return None, proof_of(ctx, W["gate_none"] % (cmd, ref, len(checks)))
    g = gates[0]
    detail = W["gate_detail"] % (g[3] or "?", g[2] or "?", W["gate_states"][g[0]])
    proof = proof_of(ctx, "`%s`: %s; %s" % (cmd, ref, detail))
    merged = parse_iso(info.get("mergedAt"))
    done = parse_iso(g[5])
    if g[0] == "red":
        return W["gate_red"] % (head[:12], g[3] or "?"), proof
    if g[0] != "green":
        return None, proof
    if merged and done and done > merged:
        return W["gate_late"] % (g[5], info.get("mergedAt")), proof
    return (W["gate_yes"]
            % (n, info.get("headRefName"), info.get("baseRefName"), g[3] or "?", g[2] or "?", head[:12])), proof


def fill_opened(ctx, repo, n):
    info = ctx.pr(repo, n)
    cmd = cmdline(["gh", "pr", "view", str(n), "-R", repo, "--json", "author,createdAt,headRefName"])
    login = (info.get("author") or {}).get("login", "?")
    return W["opened_answer"] % (login, info.get("createdAt"), info.get("headRefName")), \
        proof_of(ctx, "`%s`: author %s, createdAt %s" % (cmd, login, info.get("createdAt")))


def is_merged(info):
    return (info.get("state") or "").upper() == "MERGED"


def fill_merged_by(ctx, repo, n):
    info = ctx.pr(repo, n)
    if not is_merged(info):
        return None
    cmd = cmdline(["gh", "pr", "view", str(n), "-R", repo, "--json", "state,mergedBy,mergedAt"])
    by = (info.get("mergedBy") or {}).get("login")
    return W["merged_by_answer"] % (by or W["merged_by_empty"], info.get("mergedAt")), \
        proof_of(ctx, "`%s`: state MERGED, mergedBy %s, mergedAt %s" % (cmd, by, info.get("mergedAt")))


def fill_merge_method(which):
    def fill(ctx, repo, n):
        info = ctx.pr(repo, n)
        if not is_merged(info):
            return None
        key = repo_key(repo)
        if key != which:
            cmd = cmdline(["gh", "pr", "view", str(n), "-R", repo, "--json", "url"])
            return (W["not_applicable"] % repo,
                    proof_of(ctx, W["not_applicable_proof"] % (cmd, info.get("url"), repo)))
        oid = (info.get("mergeCommit") or {}).get("oid")
        if not oid:
            return None, proof_of(ctx, W["merge_commit_empty"] % (n, repo))
        com = ctx.commit(repo, oid)
        parents = [p.get("sha", "") for p in com.get("parents", [])]
        head = info.get("headRefOid", "")
        cmd = cmdline(["gh", "api", "repos/%s/commits/%s" % (repo, oid)])
        pfacts = W["parents_facts"] % (len(parents), ", ".join(p[:12] for p in parents))
        second = (len(parents) == 2 and parents[1] == head)
        is_word = W["word_is"] if second else W["word_is_not"]
        if which == "core":
            runs = ctx.merge_runs(repo, oid)
            cmd2 = cmdline(["gh", "api", "repos/%s/actions/runs?event=merge_group&head_sha=%s" % (repo, oid)])
            if runs:
                rtxt = W["queue_run_prefix"] + ", ".join(
                    "%s (%s) %s" % (r.get("id"), r.get("name"), r.get("conclusion") or r.get("status"))
                    for r in runs)
            else:
                rtxt = W["no_queue_run"]
            ans = W["core_answer"] % (oid[:12], pfacts, is_word, head[:12], rtxt)
            return ans, proof_of(ctx, W["core_proof"] % (cmd, cmd2, pfacts, head, rtxt))
        if which == "wrapper":
            ans = W["wrapper_answer"] % (oid[:12], pfacts, is_word, head)
            return ans, proof_of(ctx, W["merge_proof"] % (cmd, pfacts, head))
        kind = W["kind_merge"] if len(parents) == 2 else W["kind_squash"]
        ans = W["series_answer"] % (oid[:12], pfacts, kind)
        return ans, proof_of(ctx, W["merge_proof"] % (cmd, pfacts, head))
    return fill


def registry_entry(patch, n, repo):
    """In the patch of the registry: the added entry citing the PR and a sha -> (line no., pr line, fix line)."""
    blocks, cur, newno = [], None, 0
    for ln in patch.split("\n"):
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", ln)
        if m:
            newno, cur = int(m.group(1)), None
            continue
        mark, body = ln[:1], ln[1:]
        s = body.strip()
        if mark in (" ", "+"):
            no, newno = newno, newno + 1
        else:
            no = None
        if s.startswith("{"):
            cur = []
        if cur is not None:
            cur.append((mark, no, s))
            if s.rstrip(",").endswith("}"):
                blocks.append(cur)
                cur = None
    name = repo.split("/")[-1]
    for b in blocks:
        pr_line = fix_line = None
        for mark, no, s in b:
            m = re.search(r'"pr"\s*:\s*"([^"]*)#(\d+)"', s)
            if m and mark == "+" and int(m.group(2)) == n and m.group(1).rstrip("/").split("/")[-1] in ("", name):
                pr_line = (no, s)
            if re.search(r'"fix"\s*:\s*"[^"]*@([0-9a-f]{7,40})"', s):
                fix_line = (no, s)
        if pr_line and fix_line:
            return pr_line, fix_line
    return None


def fill_registry(ctx, repo, n):
    path, _ = ctx.registry(repo)
    files = ctx.files(repo, n)
    cmd = cmdline(["gh", "api", "repos/%s/pulls/%d/files" % (repo, n), "--paginate"])
    base = W["registry_base"] % (path, ctx.clone(repo))
    f = next((x for x in files if x.get("filename") == path), None)
    if f is None:
        return (W["registry_not_in_pr"] % (path, len(files)),
                proof_of(ctx, W["registry_not_in_pr_proof"] % (cmd, len(files), path, base)))
    patch = f.get("patch")
    if patch is None:
        return None, proof_of(ctx, W["registry_no_patch"] % (cmd, path, base))
    found = registry_entry(patch, n, repo)
    if not found:
        return (W["registry_no_entry"] % (path, n),
                proof_of(ctx, W["registry_no_entry_proof"] % (cmd, path, f.get("additions", 0), n, base)))
    (n1, l1), (n2, l2) = sorted(found)
    return W["registry_yes"] % (path, n1, l1.rstrip(","), n2, l2.rstrip(",")), \
        proof_of(ctx, "`%s`: %s; %s" % (cmd, path, base))


# --------------------------------------------------------------------------
# Release rows.
# --------------------------------------------------------------------------
STATE_MAX = 5


def state_files(coord):
    out = [os.path.join(coord, CFG["state_main_file"])]
    for pattern in CFG["state_globs"]:
        out += sorted(glob.glob(os.path.normpath(os.path.join(coord, pattern))))
    return [p for p in out if os.path.isfile(p)]


def name_pattern(tag, prs):
    parts = []
    if tag:
        parts.append(r"(?<![\w.\-])%s(?![\w.])" % re.escape(tag))
    for n in prs:
        parts.append(r"#%s(?!\d)|pull/%s(?!\d)|\bPR\s*%s(?!\d)" % (n, n, n))
    return re.compile("|".join(parts), re.I) if parts else None


def state_refs(ctx, tag, prs, hints):
    rx = name_pattern(tag, prs)
    if not rx:
        return [], 0
    hits = []  # (score, file order, -line, ref)
    for fi, path in enumerate(state_files(ctx.coord)):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            continue
        for i, ln in enumerate(lines, 1):
            if rx.search(ln):
                low = ln.lower()
                score = sum(1 for h in hints if h in low)
                hits.append((-score, fi, -i, "%s:%d" % (path, i)))
    hits.sort()
    return [h[3] for h in hits[:STATE_MAX]], len(hits)


def make_state_filler(label, hints):
    def fill(ctx, tag, prs):
        refs, total = state_refs(ctx, tag, prs, hints)
        want = W["state_want"] % (tag or "?", ", ".join("#" + p for p in prs) or "-")
        if not refs:
            return None, proof_of(ctx, W["state_none"] % want)
        return None, proof_of(ctx, W["state_found"] % (total, want, len(refs), ", ".join(refs)))
    return fill


def fill_lock(ctx, tag, prs):
    log = os.path.join(ctx.coord, CFG["lock_log"])
    since = ctx.since
    since_txt = since.strftime("%Y-%m-%dT%H:%M:%SZ") if since else W["lock_since_start"]
    if not os.path.isfile(log):
        return None, proof_of(ctx, W["lock_no_log"] % log)
    per, bad, total, last = {}, 0, 0, None
    with open(log, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            parts = raw.rstrip("\r\n").split("\t")
            if len(parts) < 6:
                if raw.strip():
                    bad += 1
                continue
            t = parse_iso(parts[4]) or parse_iso(parts[3])
            if t is None:
                bad += 1
                continue
            if since and t < since:
                continue
            total += 1
            last = max(last, t) if last else t
            slot = per.setdefault(parts[0], {"n": 0, "rc": {}})
            slot["n"] += 1
            rc = parts[5].strip()
            slot["rc"][rc] = slot["rc"].get(rc, 0) + 1
    lines = []
    for line, s in sorted(per.items()):
        ok = s["rc"].get("0", 0)
        others = ", ".join(W["lock_exit_item"] % (k, v) for k, v in sorted(s["rc"].items()) if k != "0")
        lines.append("%s %d (%d ok%s)" % (line, s["n"], ok, ", " + others if others else ""))
    txt = (W["lock_summary"]
           % (total, since_txt, W["lock_last"] % last.strftime("%Y-%m-%dT%H:%M:%SZ") if last else "", log,
              "; ".join(lines) if lines else W["lock_none"], W["lock_unreadable"] % bad if bad else ""))
    return None, proof_of(ctx, txt)


FILLERS = {
    "identity": fill_identity,
    "run": fill_run,
    "gate": fill_gate,
    "opened": fill_opened,
    "merged_by": fill_merged_by,
    "merge_core": fill_merge_method("core"),
    "merge_wrapper": fill_merge_method("wrapper"),
    "merge_series": fill_merge_method("series"),
    "registry": fill_registry,
}
PR_RULES = [(prefix, FILLERS[name]) for prefix, name in CFG["pr_rules"]]
REL_RULES = [(prefix, make_state_filler(label, hints)) for prefix, label, hints in CFG["release_rules"]]
REL_RULES.append((CFG["lock_prefix"], fill_lock))


# --------------------------------------------------------------------------
# The sheet.
# --------------------------------------------------------------------------
ROW = re.compile(r"^\|\s*\d+\s*\|")
PR_SECTION = re.compile(CFG["pr_section_regex"])
REL_SECTION = re.compile(CFG["release_section_regex"])


def rewritable(cells):
    if len(cells) != 4 or not NOT_PROVEN.match(cells[2]):
        return False
    p = cells[3].strip()
    return bool(NOT_PROVEN.match(p)) or p.startswith(MARK)


def process(text, ctx):
    """-> (new text, [(section, row number, state)])."""
    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    tag, prs = None, []
    for ln in lines:
        if ln.startswith("## "):
            break
        m = RELEASE_HEADER.match(ln)
        if m:
            tag = m.group(1)
        m = PR_HEADER.match(ln)
        if m:
            prs += re.findall(r"#(\d+)", m.group(1))
    section, report, out = None, [], []
    for ln in lines:
        s = ln.rstrip("\r")
        m = PR_SECTION.match(s)
        if m:
            section = ("pr", m.group(1), int(m.group(2)))
        elif REL_SECTION.match(s):
            section = ("rel",)
        elif s.startswith("## "):
            section = None
        new = s
        cells = question_sheet.split_cells(s) if section and ROW.match(s) else []
        if len(cells) == 4 and question_sheet.last_group(cells[1]) is not None and rewritable(cells):
            q = norm(cells[1])
            rules = PR_RULES if section[0] == "pr" else REL_RULES
            for prefix, fn in rules:
                if not q.startswith(prefix):
                    continue
                try:
                    res = fn(ctx, section[1], section[2]) if section[0] == "pr" else fn(ctx, tag, prs)
                except (CmdError, ValueError, KeyError, TypeError) as e:
                    where = "%s#%d" % section[1:] if section[0] == "pr" else W["release_label"]
                    ctx.errors.append(W["row_error"] % (where, cells[0], e))
                    res = None
                if res is not None:
                    ans, proof = res
                    cells[2] = esc(ans) if ans is not None else NOT_PROVEN_TEXT
                    cells[3] = proof
                    new = "| " + " | ".join(cells) + " |"
                    report.append((section[1] + "#%d" % section[2] if section[0] == "pr" else W["release_label"],
                                   cells[0], W["state_written"] if ans is not None else W["state_proof_only"]))
                break
        out.append(new)
    return eol.join(out), report


def main(argv=None, run=None, coord=None, repos_root=None, now=None):
    ap = argparse.ArgumentParser(description="Fills the factual rows of a release process sheet.")
    ap.add_argument("sheet")
    ap.add_argument("--since", default=None, help="ISO date or datetime: lock log lines from then on")
    ap.add_argument("--coord", default=None)
    ap.add_argument("--repos-root", default=None)
    args = ap.parse_args(argv)
    since = None
    if args.since:
        since = parse_iso(args.since)
        if since is None:
            print(W["bad_since"] % args.since, file=sys.stderr)
            return 2
    ctx = Ctx(run or default_run, coord or args.coord or DEFAULT_COORD,
              repos_root or args.repos_root or DEFAULT_REPOS_ROOT, since,
              now or datetime.datetime.now(datetime.timezone.utc))
    try:
        with open(args.sheet, "r", encoding="utf-8", newline="") as f:
            text = f.read()
    except OSError as e:
        print(W["cannot_read"] % e, file=sys.stderr)
        return 2
    new, report = process(text, ctx)
    if new != text:
        tmp = args.sheet + ".tmp%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(new)
        os.replace(tmp, args.sheet)
    for sec, n, st in report:
        print(W["report_line"] % (sec, n, st))
    for e in ctx.errors:
        print(W["error_left"] % e, file=sys.stderr)
    print(W["summary"] % (len(report), len(ctx.errors)))
    return 1 if ctx.errors else 0


if __name__ == "__main__":
    sys.exit(main())
