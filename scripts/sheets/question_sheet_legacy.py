#!/usr/bin/env python3
"""question_sheet.py as it was before the short process sheets: every question in the patch's
sheet, process questions included. sheet_gate.py uses it for a PR opened before the start of the
short sheets with no process sheet naming it; it goes away with that rule.

Builds the skeleton of a patch's questions sheet.

Every rule line that carries a question marker (the markers are configured: one for the local
documents, one for the English repository documents) and applies to the files the patch touches,
plus the general ones, becomes a row born "not yet proven". It never writes over an existing
sheet. Python 3 stdlib only. Every value of one workspace (paths, area tables, the words the
sheets are written in) is read from the local configuration, see tools_config.py.

    python -I question_sheet_legacy.py --patch NAME --out PATH
        [--commits KEY=SHA[,SHA...]]... [--files KEY=PATH[,PATH...]]...
        [--area AREA]... [--existing PATH --compare-out PATH]
        [--local-root DIR] [--global-rules PATH] [--repo-root KEY=DIR]...
"""
import argparse
import datetime
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tools_config  # noqa: E402

CFG = tools_config.section("question_sheet_legacy")
WORDS = CFG["words"]
TAGS = CFG["tags"]
TEXTS = CFG["texts"]
MSG = CFG["messages"]
XPATHS = CFG["paths_extra"]

# --------------------------------------------------------------------------
# Tables, all read from the configuration.
#
# AREAS: an area is on when its trigger matches a touched file (KEY, path) or when it is forced
# with --area.
#   keys:   source/series/core/wrapper = the KEY of the touched file
#   paths:  prefixes of the path; segs: directory names; base_prefix: basename
#           starts with; base_re: basename matches (re.match)
#   local:  ["skill", name] | ["test", first word of the test rules section]
#           | ["general"]  (global rules, project rules, workflow document)
#   repo:   key of the repo whose decisions are selected for this area:
#           always_id / always_prefix = ids/prefixes always taken; match = take matched ones;
#           docs = also the agents document and the docs of the repo
#   basenames: basenames of a touched file that turn the area on
#   only_forced: the area is on only with --area
#
# WORKFLOW_AREAS: areas of the questions of the workflow document. Key = section number
# (leading number of the `## ` heading) or the heading text when unnumbered. A list = every
# question of the section has these areas. A dict = a mixed section: key = lead text of the row
# (first cell of a table row, or the bold text at the start of a bullet), prefix match,
# case-insensitive, longest key wins. A question the table does not know goes to the fallback
# area and is warned.
# --------------------------------------------------------------------------
AREAS = CFG["areas"]
WORKFLOW_AREAS = CFG["workflow_areas"]
FALLBACK_AREA = CFG["workflow_fallback_area"]
FIRST_SECTIONS = tuple(CFG["first_sections"])
GENERIC_BASENAMES = set(CFG["generic_basenames"])

KEYS = ["source", "series", "core", "wrapper"]
DEFAULT_REPOS = {
    "source": CFG["paths"]["source_tree"],
    "series": CFG["repos"]["series"]["clone"],
    "core": CFG["repos"]["core"]["clone"],
    "wrapper": CFG["repos"]["wrapper"]["clone"],
}
NOT_YET = WORDS["not_yet"]
QRE = re.compile(r"\*(?:%s):\*" % "|".join(re.escape(m) for m in WORDS["question_markers"]))
LEVEL_RE = re.compile(r"\*\*%s (\d+)" % re.escape(WORDS["level_marker"]))
HOOK_RE = re.compile(WORDS["hook_marker_re"])


# ------------------------------------------------------------------ helpers
def die(msg, code=2):
    print(WORDS["prog"] + ": " + msg, file=sys.stderr)
    sys.exit(code)


def warn(msg):
    print(WORDS["prog"] + ": warning: " + msg, file=sys.stderr)


def git(repo, *args):
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True,
                       env=env)
    out = r.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
    return r.returncode, out


def read_local(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        warn("cannot read %s: %s" % (path, e))
        return None, None
    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
    return text, hashlib.sha256(raw).hexdigest()[:8]


def under(root, rel):
    """A path inside the root given as a slash-separated relative path from the configuration."""
    return os.path.join(root, *rel.split("/"))


def clean_question(line, start):
    """Text after a marker; for a table row, up to the next cell boundary."""
    rest = line[start:]
    if line.lstrip().startswith("|"):
        parts = re.split(r"(?<!\\)\|", rest, maxsplit=1)
        rest = parts[0]
    nxt = QRE.search(rest)
    if nxt:
        rest = rest[:nxt.start()]
    rest = rest.strip().replace("\\|", "|").replace("|", "\\|")
    return rest


def find_questions(line):
    """List of question texts on a line (usually 0 or 1)."""
    return [clean_question(line, m.end()) for m in QRE.finditer(line)]


def iter_lines(text):
    """(lineno, line, in_fence); fence lines themselves are skipped."""
    fence = False
    for i, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        yield i, line, fence


def heading2(line):
    # A trailing parenthetical is a gloss, not part of the section's name in a tag.
    m = re.match(r"^##\s+(.*?)\s*$", line)
    if not m:
        return None
    return re.sub(r"\s*\([^()]*\)\s*$", "", m.group(1)) or m.group(1)


def first_word(s):
    w = s.split()[0] if s.split() else ""
    return w.replace("*", "").rstrip(":,.;")


# The sections of the project rules whose questions every sheet answers first, in this order:
# their rows open the table, before the global rules and the rest of the project rules.
def first_rank(tag):
    """The place of the tag's section in FIRST_SECTIONS, None for any other row."""
    for i, sec in enumerate(FIRST_SECTIONS):
        base = TAGS["rules"] % sec
        if tag == base or tag.startswith(base + "-"):
            return i
    return None


def is_first_question(tag):
    return first_rank(tag) is not None


class Rows:
    """Ordered rows with unique tags."""

    def __init__(self):
        self.rows = []  # (tag, text, source_label)
        self.tags = set()

    def add(self, tag, text, source):
        base, n = tag, 1
        while tag in self.tags:
            n += 1
            tag = "%s~%d" % (base, n)
        self.tags.add(tag)
        self.rows.append((tag, text, source))


def number_group(items, fmt_one, fmt_many):
    """items: list of (group, text). Returns [(tag, text)]."""
    count = {}
    for g, _ in items:
        count[g] = count.get(g, 0) + 1
    seen = {}
    out = []
    for g, t in items:
        seen[g] = seen.get(g, 0) + 1
        out.append((fmt_one(g) if count[g] == 1 else fmt_many(g, seen[g]), t))
    return out


# ------------------------------------------------------------------ parsers
def parse_rules(text):
    items = []  # (section, text)
    sec = ""
    for _, line, fence in iter_lines(text):
        if not fence:
            h = heading2(line)
            if h is not None:
                sec = h
                continue
            if line.startswith("# ") and not sec:
                sec = line[2:].strip()
        for q in find_questions(line):
            items.append((sec, q))
    return number_group(items, lambda g: TAGS["rules"] % g,
                        lambda g, k: TAGS["rules_n"] % (g, k))


def parse_global_rules(text):
    out = []
    sec, label = "", None
    for _, line, fence in iter_lines(text):
        if not fence:
            h = heading2(line)
            if h is not None:
                sec, label = h, None
                continue
            if line.startswith("- "):
                body = line[2:]
                m = LEVEL_RE.match(body)
                label = WORDS["level_tag"] + m.group(1) if m else first_word(body)
            elif not line.strip():
                pass
        for q in find_questions(line):
            out.append((TAGS["global"] % (sec, label or "0"), q))
    return out


def workflow_lead(line, prev):
    """Lead text of the row/bullet a line belongs to (prev = lead so far)."""
    if line.lstrip().startswith("|"):
        cells = re.split(r"(?<!\\)\|", line.strip())
        first = cells[1] if len(cells) > 1 else ""
        return first.replace("*", "").replace("`", "").strip()
    if line.startswith("- "):
        body = line[2:]
        m = re.match(r"\*\*(.+?)\*\*", body)
        return (m.group(1) if m else body).strip()
    if not line.strip():
        return ""
    if line[0] in " \t" and prev:
        return prev
    return line.strip()


def workflow_areas(sec, lead):
    """Areas of a workflow question, or None when the table does not know it."""
    spec = WORKFLOW_AREAS.get(sec)
    if isinstance(spec, list):
        return spec
    if isinstance(spec, dict):
        low = lead.lower()
        best = None
        for key in spec:
            if low.startswith(key.lower()) and (best is None or len(key) > len(best)):
                best = key
        if best is not None:
            return spec[best]
    return None


def parse_workflow(text):
    """[(tag, text, areas)] in document order; k counts all questions of the
    section, so a tag does not depend on the areas that are on."""
    items = []  # (section, text, lead)
    sec, lead = "", ""
    for _, line, fence in iter_lines(text):
        if not fence:
            h = heading2(line)
            if h is not None:
                m = re.match(r"^(\d+)", h)
                sec = m.group(1) if m else h
                lead = ""
                continue
            lead = workflow_lead(line, lead)
        for q in find_questions(line):
            items.append((sec, q, lead))
    tagged = number_group([(g, t) for g, t, _ in items],
                          lambda g: TAGS["workflow"] % g,
                          lambda g, k: TAGS["workflow_n"] % (g, k))
    out = []
    for (g, _, lead), (tag, t) in zip(items, tagged):
        areas = workflow_areas(g, lead)
        if areas is None:
            warn(MSG["warn_no_area"] % (tag, lead[:60]))
            areas = [FALLBACK_AREA]
        out.append((tag, t, areas))
    return out


def parse_test_rules(text):
    """{first word of section: [(tag, text)]}."""
    items = []
    sec = ""
    for _, line, fence in iter_lines(text):
        if not fence:
            h = heading2(line)
            if h is not None:
                sec = first_word(h)
                continue
        for q in find_questions(line):
            items.append((sec, q))
    tagged = number_group(items, lambda g: TAGS["test_rules"] % g,
                          lambda g, k: TAGS["test_rules_n"] % (g, k))
    out = {}
    for (g, _), (tag, t) in zip(items, tagged):
        out.setdefault(g, []).append((tag, t))
    return out


def parse_skill(name, text):
    """Questions in document order, tags per the spec."""
    entries = []  # (kind, group, text); kind 'num' | 'out' | 'B'
    item = None
    sec, title = "", ""
    for _, line, fence in iter_lines(text):
        if not fence:
            h = heading2(line)
            if h is not None:
                sec, item = h, None
                continue
            if line.startswith("# ") and not title:
                title = line[2:].strip()
            m = re.match(r"^(\d+)\. ", line)
            if m:
                item = m.group(1)
        if name == WORDS["b_check_skill"]:
            mb = re.match(r"^\s*- \*\*B(\d+)\*\* (.*)", line)
            if mb:
                entries.append(("B", "B" + mb.group(1),
                                mb.group(2).strip().replace("\\|", "|")
                                .replace("|", "\\|")))
                continue
        for q in find_questions(line):
            if item is not None:
                entries.append(("num", item, q))
            else:
                entries.append(("out", sec or title, q))
    # numbered items: letters when more than one question
    cnt = {}
    for kind, g, _ in entries:
        if kind == "num":
            cnt[g] = cnt.get(g, 0) + 1
    seen_n, seen_o = {}, {}
    out = []
    for kind, g, q in entries:
        if kind == "B":
            out.append((TAGS["skill_b"] % g, q))
        elif kind == "num":
            seen_n[g] = seen_n.get(g, 0) + 1
            suffix = chr(96 + seen_n[g]) if cnt[g] > 1 else ""
            out.append((TAGS["skill_num"] % (name, g, suffix), q))
        else:
            seen_o[g] = seen_o.get(g, 0) + 1
            out.append((TAGS["skill_out"] % (name, g, seen_o[g]), q))
    return out


def parse_repo_md(key, filename, text):
    items = [("", q) for _, line, _f in iter_lines(text)
             for q in find_questions(line)]
    return [("%s/%s-%d" % (key, filename, k), q)
            for k, (_, q) in enumerate(items, 1)]


def parse_decision(key, did, text):
    qs = [q for _, line, _f in iter_lines(text) for q in find_questions(line)]
    if len(qs) == 1:
        return [("%s/%s" % (key, did), qs[0])]
    return [("%s/%s-%d" % (key, did, k), q) for k, q in enumerate(qs, 1)]


def files_paragraph(text):
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith(WORDS["files_marker"]):
            para = [line]
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    break
                para.append(nxt)
            return " ".join(para)
    return ""


def word_in(needle, hay):
    return re.search(r"(?<![\w.-])" + re.escape(needle) + r"(?![\w])", hay) is not None


# --------------------------------------------------------------------- args
def kv_list(values, what):
    out = []
    for v in values or []:
        if "=" not in v:
            die("%s expects KEY=VALUE, got %r" % (what, v))
        k, val = v.split("=", 1)
        if k not in KEYS:
            die("%s: KEY must be one of %s, got %r" % (what, "|".join(KEYS), k))
        out.append((k, [x for x in val.split(",") if x]))
    return out


def build_parser():
    p = argparse.ArgumentParser(
        prog=WORDS["prog"],
        description="Skeleton of a patch's questions sheet (never overwrites a sheet).")
    p.add_argument("--patch", required=True, help="patch name")
    p.add_argument("--out", required=True, help="skeleton file (*.skeleton.md)")
    p.add_argument("--commits", action="append", metavar="KEY=SHA[,SHA...]",
                   help="commits per repo (KEY in source|series|core|wrapper)")
    p.add_argument("--files", action="append", metavar="KEY=PATH[,PATH...]",
                   help="touched files given by hand")
    p.add_argument("--area", action="append", metavar="AREA",
                   help="force an area (any area name of the configuration, or an unknown one)")
    p.add_argument("--pr", action="append", metavar="REPO#N",
                   help="the pull request the sheet belongs to, e.g. <organization>/core#401 "
                        "(written as the header line that sheet_gate.py reads)")
    p.add_argument("--existing", help="existing sheet to compare with (read only)")
    p.add_argument("--compare-out", help="where to write the comparison")
    p.add_argument("--local-root", default=CFG["paths"]["repos_root"])
    p.add_argument("--global-rules", default=CFG["paths"]["global_rules"])
    p.add_argument("--repo-root", action="append", metavar="KEY=DIR")
    return p


# --------------------------------------------------------------- main logic
def area_trigger(area, touched, forced):
    """Return reason string if the area is on, else None. touched=[(key,path)]."""
    if area.get("always"):
        return WORDS["reason_always"]
    if area["name"] in forced:
        return "--area"
    if area.get("only_forced"):
        return None
    for key, path in touched:
        if key in area.get("keys", []):
            return "%s %s" % (key, path)
        segs = path.split("/")
        base = segs[-1]
        if any(path.startswith(p) for p in area.get("paths", [])):
            return "%s %s" % (key, path)
        if any(s in area.get("segs", []) for s in segs[:-1]) or \
                (area.get("segs") and base in area["segs"]):
            return "%s %s" % (key, path)
        if any(base.startswith(p) for p in area.get("base_prefix", [])):
            return "%s %s" % (key, path)
        if area.get("base_re") and re.match(area["base_re"], base):
            return "%s %s" % (key, path)
        if base in area.get("basenames", []):
            return "%s %s" % (key, path)
    return None


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    args = build_parser().parse_args(argv)

    out_path = os.path.abspath(args.out)
    if args.existing and os.path.abspath(args.existing) == out_path:
        die("--out equals --existing: refusing to write over an existing sheet")
    if os.path.exists(out_path) and not out_path.endswith(".skeleton.md"):
        die("--out %s already exists and is not a .skeleton.md file" % args.out)
    if bool(args.existing) != bool(args.compare_out):
        die("--existing and --compare-out go together")
    if args.compare_out and args.existing and \
            os.path.abspath(args.compare_out) == os.path.abspath(args.existing):
        die("--compare-out equals --existing: refusing to write over an existing sheet")
    if args.compare_out and os.path.abspath(args.compare_out) == out_path:
        die("--compare-out equals --out")

    repos = dict(DEFAULT_REPOS)
    for k, vals in kv_list(args.repo_root, "--repo-root"):
        repos[k] = vals[0] if vals else repos[k]

    commits = kv_list(args.commits, "--commits")
    handfiles = kv_list(args.files, "--files")

    # touched files
    touched, seen = [], set()

    def add_file(k, p):
        p = p.replace("\\", "/")
        if (k, p) not in seen:
            seen.add((k, p))
            touched.append((k, p))

    hook_folders = set()
    commit_label = []
    for k, shas in commits:
        for sha in shas:
            commit_label.append("%s %s" % (k, sha))
            rc, outp = git(repos[k], "show", "--name-only", "--format=", sha)
            if rc != 0:
                die("git show %s failed in %s" % (sha, repos[k]), 1)
            for p in outp.split("\n"):
                if p.strip():
                    add_file(k, p.strip())
            rc, diff = git(repos[k], "show", "--format=", sha)
            for line in diff.split("\n"):
                if line[:1] in "+-" and not line.startswith(("+++", "---")):
                    for m in HOOK_RE.finditer(line):
                        hook_folders.add(m.group(1))
    for k, paths in handfiles:
        for p in paths:
            add_file(k, p)

    forced = list(args.area or [])
    known = {a["name"] for a in AREAS}
    areas_on = []  # (area, reason)
    for a in AREAS:
        reason = area_trigger(a, touched, forced)
        if reason:
            areas_on.append((a, reason))
    for f in forced:
        if f not in known:
            areas_on.append(({"name": f, "local": [], "repo": None}, "--area"))

    # local sources
    root = args.local_root
    local_cache = {}

    def local(path_label, path):
        if path_label not in local_cache:
            local_cache[path_label] = read_local(path)
        return local_cache[path_label]

    rows = Rows()
    src_counts = {}

    def add_rows(label, pairs):
        n = 0
        for tag, text in pairs:
            rows.add(tag, text, label)
            n += 1
        src_counts[label] = src_counts.get(label, 0) + n

    def source_label_local(name, sha):
        return TEXTS["local_source"] % (name, sha)

    test_cache = {}

    def test_sections():
        if "t" not in test_cache:
            text, sha = local("test", under(root, XPATHS["test_rules_rel"]))
            test_cache["t"] = (parse_test_rules(text) if text else {}, sha)
        return test_cache["t"]

    # repo access
    repo_state = {}

    def repo_info(key):
        if key in repo_state:
            return repo_state[key]
        rc, sha = git(repos[key], "rev-parse", "origin/main")
        if rc != 0:
            warn("no origin/main in %s: repo docs skipped" % repos[key])
            repo_state[key] = None
        else:
            repo_state[key] = sha.strip()
        return repo_state[key]

    def repo_show(key, path):
        rc, text = git(repos[key], "show", "origin/main:" + path)
        return text if rc == 0 else None

    def repo_ls(key, path):
        rc, outp = git(repos[key], "ls-tree", "--name-only", "origin/main", path)
        return [x for x in outp.split("\n") if x.strip()] if rc == 0 else []

    def match_reason(text):
        para = files_paragraph(text)
        if not para:
            return None
        for _, p in touched:
            if p in para:
                return WORDS["reason_file"] % p
            base = p.split("/")[-1]
            if base not in GENERIC_BASENAMES and word_in(base, para):
                return WORDS["reason_file"] % base
        for f in sorted(hook_folders):
            if word_in(f, para):
                return WORDS["reason_folder"] % f
        return None

    selected_decisions = []  # (key, id, reason, n)
    done_decisions = set()
    done_docs = set()

    for area, reason in areas_on:
        # local sources
        for spec in area.get("local", []):
            if spec[0] == "general":
                ctext, csha = local("project", under(root, XPATHS["project_rules_rel"]))
                cpairs = parse_rules(ctext) if ctext else []
                first = sorted((p for p in cpairs if is_first_question(p[0])),
                               key=lambda p: first_rank(p[0]))
                if first:
                    add_rows(source_label_local(TEXTS["label_project_rules"], csha), first)
                if ctext:
                    found = {first_rank(p[0]) for p in first}
                    for i, sec in enumerate(FIRST_SECTIONS):
                        if i not in found:
                            warn(MSG["warn_no_first"] % sec)
                text, sha = local("global", args.global_rules)
                if text:
                    add_rows(source_label_local(TEXTS["label_global_rules"], sha),
                             parse_global_rules(text))
                if ctext:
                    add_rows(source_label_local(TEXTS["label_project_rules"], csha),
                             [p for p in cpairs if not is_first_question(p[0])])
                text, sha = local("workflow", under(root, XPATHS["workflow_rel"]))
                if text:
                    on_names = {a["name"] for a, _ in areas_on}
                    add_rows(source_label_local(TEXTS["label_workflow"], sha),
                             [(tag, t) for tag, t, areas in parse_workflow(text)
                              if on_names.intersection(areas)])
            elif spec[0] == "test":
                secs, sha = test_sections()
                add_rows(source_label_local(TEXTS["label_test_rules"] + spec[1], sha),
                         secs.get(spec[1], []))
            elif spec[0] == "skill":
                name = spec[1]
                text, sha = local("skill:" + name,
                                  os.path.join(under(root, XPATHS["skills_rel"]), name, "SKILL.md"))
                if text:
                    add_rows(source_label_local(TEXTS["label_skill"] % name, sha),
                             parse_skill(name, text))
        # repo sources
        r = area.get("repo")
        if not r:
            continue
        if r["key"] == "touched_files":
            keys_for_area = []
            for k, p in touched:
                if any(p.startswith(x) for x in area.get("paths", [])):
                    kk = "series" if k == "source" else k
                    if kk != "source" and kk not in keys_for_area:
                        keys_for_area.append(kk)
        else:
            keys_for_area = [r["key"]]
        for key in keys_for_area:
            sha = repo_info(key)
            if not sha:
                continue
            decs = [x for x in repo_ls(key, XPATHS["decisions_rel"]) if x.endswith(".md")]
            for path in decs:
                fname = path.split("/")[-1]
                did = "-".join(fname[:-3].split("-")[:2])
                if (key, did) in done_decisions:
                    continue
                why = None
                if any(did.startswith(p) for p in r.get("always_prefix", [])) or \
                        did in r.get("always_id", []):
                    why = WORDS["reason_always"]
                text = None
                if why is None and r.get("match"):
                    text = repo_show(key, path)
                    if text is not None:
                        why = match_reason(text)
                if why is None:
                    continue
                if text is None:
                    text = repo_show(key, path)
                if text is None:
                    continue
                done_decisions.add((key, did))
                pairs = parse_decision(key, did, text)
                label = TEXTS["repo_label"] % (key, path, sha[:10])
                add_rows(label, pairs)
                selected_decisions.append((key, did, why, len(pairs)))
            if r.get("docs"):
                docs = [XPATHS["agents_doc"]] + [x for x in repo_ls(key, XPATHS["repo_docs_rel"])
                                                 if x.endswith(".md")]
                for path in docs:
                    if (key, path) in done_docs:
                        continue
                    done_docs.add((key, path))
                    text = repo_show(key, path)
                    if text is None:
                        continue
                    pairs = parse_repo_md(key, path.split("/")[-1], text)
                    if pairs:
                        add_rows(TEXTS["repo_label"] % (key, path, sha[:10]), pairs)

    # ------------------------------------------------------------ write out
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = []
    lines.append(TEXTS["sheet_title"] % args.patch)
    lines.append("")
    lines.append(TEXTS["sheet_generated"] % now)
    lines.append(TEXTS["sheet_commits"]
                 % (", ".join(commit_label) if commit_label else TEXTS["none_masc"], len(touched)))
    if args.pr:
        lines.append(TEXTS["sheet_pr"] + ", ".join(args.pr))
    lines.append(TEXTS["sheet_areas"] + ", ".join("%s (%s)" % (a["name"], r_) for a, r_ in areas_on))
    if selected_decisions:
        lines.append(TEXTS["sheet_decisions"] + ", ".join(
            "%s/%s (%s)" % (k, d, why) for k, d, why, _ in selected_decisions))
    srcs = [("%s%s" % (lbl, "")) for lbl in src_counts]
    lines.append(TEXTS["sheet_sources"] + ", ".join(srcs))
    lines.append("")
    lines.append(TEXTS["table_head"])
    lines.append("|---|---|---|---|")
    for i, (tag, text, _src) in enumerate(rows.rows, 1):
        lines.append("| %d | %s (%s) | %s | %s |" % (i, text, tag, NOT_YET, NOT_YET))
    lines.append("")
    lines.append(TEXTS["details_open"])
    lines.append("")
    for k, p in touched:
        lines.append("- %s %s" % (k, p))
    lines.append("</details>")
    lines.append("")
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))

    # --------------------------------------------------------------- compare
    ncommon = None
    if args.existing:
        ncommon = compare(args, rows, now)

    # ----------------------------------------------------------- stdout
    print(TEXTS["out_areas"])
    for a, r_ in areas_on:
        print("  %s <- %s" % (a["name"], r_))
    print(TEXTS["out_rows"] % len(rows.rows))
    print(TEXTS["out_rows_per_source"])
    for lbl, n in src_counts.items():
        print("  %4d  %s" % (n, lbl))
    if selected_decisions:
        print(TEXTS["out_decisions"])
        for k, d, why, n in selected_decisions:
            print(TEXTS["out_decision_line"] % (k, d, why, n))
    print(TEXTS["out_touched"] % len(touched))
    print(TEXTS["out_written"] % out_path)
    if ncommon is not None:
        print(TEXTS["out_compare"] % (args.compare_out, ncommon))
    return 0


def split_cells(line):
    parts = re.split(r"(?<!\\)\|", line.strip())
    return [c.strip() for c in parts[1:-1]] if len(parts) >= 3 else []


def last_group(cell):
    """Content of the last balanced (...) group at the end of a cell."""
    cell = cell.strip()
    if not cell.endswith(")"):
        return None
    depth = 0
    for i in range(len(cell) - 1, -1, -1):
        if cell[i] == ")":
            depth += 1
        elif cell[i] == "(":
            depth -= 1
            if depth == 0:
                return cell[i + 1:-1].strip()
    return None


def compare(args, rows, now):
    try:
        with open(args.existing, "r", encoding="utf-8", errors="replace") as f:
            text = f.read().replace("\r\n", "\n")
    except OSError as e:
        die("cannot read --existing: %s" % e, 1)
    existing = {}  # tag -> summary
    order = []
    for line in text.split("\n"):
        if not re.match(r"^\|\s*\d+\s*\|", line):
            continue
        cells = split_cells(line)
        if len(cells) < 2:
            continue
        tag = last_group(cells[1])
        if not tag:
            continue
        c3 = cells[2] if len(cells) > 2 else ""
        c4 = cells[3] if len(cells) > 3 else ""
        summary = (c3 if not c4 else "%s | %s" % (c3, c4))[:80]
        if tag not in existing:
            order.append(tag)
        existing[tag] = summary
    skel = {tag: t for tag, t, _ in rows.rows}
    only_skel = [t for t in skel if t not in existing]
    only_exist = [t for t in order if t not in skel]
    common = [t for t in skel if t in existing]
    out = [TEXTS["compare_title"] % args.patch, "",
           TEXTS["compare_generated"] % (now, args.existing), "",
           TEXTS["compare_only_skeleton"] % len(only_skel), ""]
    out += ["- `%s`: %s" % (t, skel[t]) for t in only_skel] or [TEXTS["none_fem_item"]]
    out += ["", TEXTS["compare_only_existing"] % len(only_exist), ""]
    out += ["- `%s`: %s" % (t, existing[t]) for t in only_exist] or [TEXTS["none_fem_item"]]
    out += ["", TEXTS["compare_common"] % len(common), ""]
    cpath = os.path.abspath(args.compare_out)
    os.makedirs(os.path.dirname(cpath) or ".", exist_ok=True)
    with open(cpath, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out))
    return len(common)


if __name__ == "__main__":
    sys.exit(main())
