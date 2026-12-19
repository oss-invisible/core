#!/usr/bin/env python3
"""question_sheet.py: builds the skeleton of a patch's question sheet.

Every rule line that carries a question marker and applies to the files the
patch touches, plus the general ones, becomes a row born "not yet proved". It
never writes over an existing sheet. Python 3 stdlib only.

The questions of the PROCESS (one answer per release, or per pull request) are
not in the sheet of a patch: they go in one process sheet per release
(--process). The question kinds table says which question is of which kind.

Nothing that belongs to one workspace is held here: the paths of the rule
documents, the tables (areas, question kinds, section names), and every word
the sheets are written in come from the local configuration read by
tools_config (the file named by SHEET_TOOLS_CONFIG), section "question_sheet".

    python -I question_sheet.py --patch NAME --out PATH
        [--commits KEY=SHA[,SHA...]]... [--files KEY=PATH[,PATH...]]...
        [--area AREA]... [--existing PATH --compare-out PATH]
        [--local-root DIR] [--global-rules PATH] [--repo-root KEY=DIR]...

    python -I question_sheet.py --process --release TAG
        --pr OWNER/REPO#N [--pr ...] --out PATH
        [--existing PATH --compare-out PATH]
        [--local-root DIR] [--global-rules PATH]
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

KEYS = ["source", "series", "core", "wrapper"]
FALLBACK_PROGRAM = "question_sheet.py"

# --------------------------------------------------------------------------
# Configuration. Everything below is read from the local configuration, on the
# first use, so that importing this module (for split_cells and last_group)
# needs no configuration file.
#
# Tables in the "question_sheet" section:
#   areas: the areas table. An area is on when its trigger matches a touched
#     file (KEY, path) or when it is forced with --area.
#       keys: source/series/core/wrapper = the KEY of the touched file
#       paths: prefixes of the path; segs: directory names; base_prefix:
#         basename starts with; base_re: basename matches (re.match)
#       local: ["skill", name] | ["test", first word of the test rules section]
#         | ["general"]  (the project rules, the global rules, the workflow)
#       repo: key of the repo whose decisions are selected for this area
#         (or "touched_files": the repos of the touched files that match the
#         area paths):
#         always_prefix / always_id = ids always taken; match = take matched
#         ones; docs = also the agents file and the docs of the repo
#       basenames: basenames of a touched file that turn the area on
#       only_forced: the area is on only with --area
#       not_areas / not_ext / not_dirs: the area is on for a touched file that
#         is in none of these areas (their own per-file trigger), has none of
#         these extensions and has none of these directory names in its path
#       files: per-KEY file rules, a list of {"key", "not_dirs",
#         "not_base_prefix", "basenames"}
#   workflow_areas: areas of the questions of the workflow document. Key =
#     section number (leading number of the heading) or the heading text when
#     unnumbered. A list = every question of the section has these areas. A
#     dict = a mixed section: key = lead text of the row (first cell of a table
#     row, or the bold text at the start of a bullet), prefix match,
#     case-insensitive, longest key wins. A question the table does not know
#     goes to the default area and is warned.
#   question_kinds: kind and areas of every question of the rule documents, the
#     workflow and the release skill. A question is found by source, section
#     and, where needed, the start of its text (lowercase, no leading spaces),
#     never by its number:
#       [source, section | null = any, start of the text | null = every
#        question, kind, areas]
#     kind: "release" = PROCESS, one answer per release (section "release" of
#     the process sheet); "pr" = PROCESS, one answer per pull request;
#     "patch" = the sheet of a patch, when one of `areas` is on ("a+b" = both
#     on). The entry with the longest start wins over the entry of the whole
#     section. A question of the project or global rules that no entry covers
#     is warned on stderr and is treated as a "patch" question of the default
#     area.
# --------------------------------------------------------------------------
_CONF = {}


def conf():
    if not _CONF:
        _CONF.update(tools_config.section("question_sheet"))
    return _CONF


def need(*keys):
    """The value at conf()[k1][k2]...; a missing key is an error that names it."""
    cur = conf()
    done = []
    for k in keys:
        done.append(k)
        try:
            cur = cur[k]
        except (KeyError, TypeError):
            raise tools_config.ConfigError(
                "%s lacks tools.question_sheet.%s" % (tools_config.config_path(), ".".join(done))) from None
    return cur


def word(name):
    return need("words", name)


def tag_format(name):
    return need("tags", name)


def source_name(name):
    return need("source_names", name)


def pattern(name):
    return need("patterns", name)


def extra_path(name):
    return need("paths_extra", name)


def areas_table():
    return need("areas")


def default_repos():
    return {
        "source": need("paths", "source_tree"),
        "series": need("repos", "series", "clone"),
        "core": need("repos", "core", "clone"),
        "wrapper": need("repos", "wrapper", "clone"),
    }


def local_file(root, key):
    """A rule document under the local root: its place relative to the repos root, joined to `root`."""
    rel = os.path.relpath(need("paths", key), need("paths", "repos_root"))
    return os.path.join(root, rel)


def skill_file(root, name):
    rel = os.path.relpath(need("paths", "skills_dir"), need("paths", "repos_root"))
    return os.path.join(root, rel, name, extra_path("skill_file"))


def question_re():
    if "qre" not in _CONF:
        _CONF["qre"] = re.compile(
            r"\*(?:%s):\*" % "|".join(re.escape(m) for m in pattern("question_markers")))
    return _CONF["qre"]


# ------------------------------------------------------------------ helpers
def source_label_of(name, sha):
    return word("label_local") % (name, sha)


def program():
    try:
        return word("program")
    except Exception:
        return FALLBACK_PROGRAM


def die(msg, code=2):
    print(program() + ": " + msg, file=sys.stderr)
    sys.exit(code)


def warn(msg):
    print(program() + ": warning: " + msg, file=sys.stderr)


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


def clean_question(line, start):
    """Text after a marker; for a table row, up to the next cell boundary."""
    rest = line[start:]
    if line.lstrip().startswith("|"):
        parts = re.split(r"(?<!\\)\|", rest, maxsplit=1)
        rest = parts[0]
    nxt = question_re().search(rest)
    if nxt:
        rest = rest[:nxt.start()]
    rest = rest.strip().replace("\\|", "|").replace("|", "\\|")
    return rest


def find_questions(line):
    """List of question texts on a line (usually 0 or 1)."""
    return [clean_question(line, m.end()) for m in question_re().finditer(line)]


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


# The sections of the project rules whose questions every sheet answers first,
# in the order of the first_sections table: their rows open the table, before
# the global rules and the rest of the project rules.
def first_sections():
    return need("first_sections")


def first_rank(tag):
    """The place of the tag's section in the first sections table, None for any other row."""
    for i, sec in enumerate(first_sections()):
        base = tag_format("project_one") % sec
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
def parse_project_rules(text):
    """[(tag, text, section)] in document order."""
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
    tagged = number_group(items, lambda g: tag_format("project_one") % g,
                          lambda g, k: tag_format("project_many") % (g, k))
    return [(tag, t, g) for (g, _), (tag, t) in zip(items, tagged)]


def parse_global_rules(text):
    """[(tag, text, section)] in document order."""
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
                m = re.match(pattern("level"), body)
                label = tag_format("level_prefix") + m.group(1) if m else first_word(body)
            elif not line.strip():
                pass
        for q in find_questions(line):
            out.append((tag_format("global") % (sec, label or "0"), q, sec))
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
        # A blank line does not end a bullet: its question may stand as an
        # indented paragraph after the sub-bullets, separated by a blank line.
        return prev
    if line[0] in " \t" and prev:
        return prev
    return line.strip()


def workflow_areas(sec, lead):
    """Areas of a workflow question, or None when the table does not know it."""
    spec = need("workflow_areas").get(sec)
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
    """[(tag, text, section, lead)] in document order; k counts all questions of
    the section, so a tag does not depend on the areas that are on."""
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
                          lambda g: tag_format("workflow_one") % g,
                          lambda g, k: tag_format("workflow_many") % (g, k))
    return [(tag, t, g, lead) for (g, _, lead), (tag, t) in zip(items, tagged)]


def question_kind(source, section, text):
    """(kind, areas) of a question per the question kinds table, or None when no entry covers it."""
    low = text.strip().lower()
    best = None
    for src, sec, start, kind, areas in need("question_kinds"):
        if src != source:
            continue
        if sec is not None and sec.lower() != section.lower():
            continue
        if start is not None and not low.startswith(start):
            continue
        rank = len(start) if start else -1
        if best is None or rank > best[0]:
            best = (rank, kind, areas)
    return None if best is None else (best[1], best[2])


def area_on(exprs, on_names):
    """exprs: area names, "a+b" = both on; true when any of them is on."""
    return any(all(n in on_names for n in e.split("+")) for e in exprs)


def classify_rules(source, triples):
    """[(tag, text, kind, areas)] for the rows of the project rules or of the global rules;
    a question no entry of the question kinds table covers is warned and is a patch question
    of the default area."""
    out = []
    for tag, text, section in triples:
        k = question_kind(source, section, text)
        if k is None:
            warn("%s (%s) is not in QUESTION_KINDS: treated as a patch question, always"
                 % (tag, text[:60]))
            k = ("patch", [need("default_area")])
        out.append((tag, text, k[0], k[1]))
    return out


def classify_workflow(quads):
    """[(tag, text, kind, areas)] for parse_workflow rows: a question of the process per
    the question kinds table, else the areas of the workflow areas table (not there: warned,
    default area)."""
    out = []
    for tag, text, section, lead in quads:
        k = question_kind(source_name("workflow"), section, text)
        if k is None:
            areas = workflow_areas(section, lead)
            if areas is None:
                warn("%s (%s) has no area in WORKFLOW_AREAS: put in %s"
                     % (tag, lead[:60], need("default_area")))
                areas = [need("default_area")]
            k = ("patch", areas)
        out.append((tag, text, k[0], k[1]))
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
    tagged = number_group(items, lambda g: tag_format("test_one") % g,
                          lambda g, k: tag_format("test_many") % (g, k))
    out = {}
    for (g, _), (tag, t) in zip(items, tagged):
        out.setdefault(g, []).append((tag, t))
    return out


def parse_skill(name, text):
    """Questions in document order, tags per the spec."""
    entries = []  # (kind, group, text); kind 'num' | 'out' | 'check'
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
        if name == need("check_skill"):
            mb = re.match(pattern("check"), line)
            if mb:
                entries.append(("check", tag_format("check_prefix") + mb.group(1),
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
        if kind == "check":
            out.append((tag_format("check") % g, q))
        elif kind == "num":
            seen_n[g] = seen_n.get(g, 0) + 1
            suffix = chr(96 + seen_n[g]) if cnt[g] > 1 else ""
            out.append((tag_format("skill_num") % (name, g, suffix), q))
        else:
            seen_o[g] = seen_o.get(g, 0) + 1
            out.append((tag_format("skill_out") % (name, g, seen_o[g]), q))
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
    marker = pattern("files_marker")
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith(marker):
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
        prog=program(),
        description="Skeleton of a patch's question sheet (never overwrites a sheet).")
    p.add_argument("--patch", help="patch name (the sheet of a patch)")
    p.add_argument("--process", action="store_true",
                   help="the process sheet of a release (needs --release and --pr), "
                        "not the sheet of a patch")
    p.add_argument("--release", metavar="TAG", help="release tag, with --process")
    p.add_argument("--out", required=True, help="skeleton file (*.skeleton.md)")
    p.add_argument("--commits", action="append", metavar="KEY=SHA[,SHA...]",
                   help="commits per repo (KEY in source|series|core|wrapper)")
    p.add_argument("--files", action="append", metavar="KEY=PATH[,PATH...]",
                   help="touched files given by hand")
    p.add_argument("--area", action="append", metavar="AREA",
                   help="force an area by its name")
    p.add_argument("--pr", action="append", metavar="REPO#N",
                   help="the pull request the sheet belongs to, e.g. org/repo#401 "
                        "(written as the header line `PR:` that the sheet gate reads); "
                        "with --process, once per pull request of the release")
    p.add_argument("--existing", help="existing sheet to compare with (read only)")
    p.add_argument("--compare-out", help="where to write the comparison")
    p.add_argument("--local-root", default=need("paths", "repos_root"))
    p.add_argument("--global-rules", default=need("paths", "global_rules"))
    p.add_argument("--repo-root", action="append", metavar="KEY=DIR")
    return p


# --------------------------------------------------------------- main logic
def file_in_area(area, key, path):
    """True when the touched file (KEY, path) turns the area on by itself."""
    if key in area.get("keys", []):
        return True
    segs = path.split("/")
    base = segs[-1]
    for spec in area.get("files", []):
        if key == spec["key"] and \
                not any(d in spec.get("not_dirs", []) for d in segs[:-1]) and \
                not any(base.startswith(p) for p in spec.get("not_base_prefix", [])) and \
                ("basenames" not in spec or base in spec["basenames"]):
            return True
    if any(path.startswith(p) for p in area.get("paths", [])):
        return True
    if any(s in area.get("segs", []) for s in segs[:-1]) or \
            (area.get("segs") and base in area["segs"]):
        return True
    if any(base.startswith(p) for p in area.get("base_prefix", [])):
        return True
    if area.get("base_re") and re.match(area["base_re"], base):
        return True
    return base in area.get("basenames", [])


def area_trigger(area, touched, forced):
    """Return reason string if the area is on, else None. touched=[(key,path)]."""
    if area.get("always"):
        return word("reason_always")
    if area["name"] in forced:
        return word("reason_forced")
    if area.get("only_forced"):
        return None
    others = [a for a in areas_table() if a["name"] in area.get("not_areas", [])]
    negative = "not_areas" in area or "not_ext" in area
    for key, path in touched:
        if negative:
            # on for a file in none of the other areas, with no such extension or directory
            if not any(file_in_area(o, key, path) for o in others) and \
                    not path.lower().endswith(tuple(area.get("not_ext", []))) and \
                    not any(d in area.get("not_dirs", []) for d in path.split("/")[:-1]):
                return "%s %s" % (key, path)
        elif file_in_area(area, key, path):
            return "%s %s" % (key, path)
    return None


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        return run(argv)
    except tools_config.ConfigError as e:
        die(str(e))


def run(argv):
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
    if args.process:
        return process_main(args)
    if not args.patch:
        die("--patch is required (or --process)")
    if args.release:
        die("--release goes with --process")

    repos = default_repos()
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
                    for m in re.finditer(pattern("hook"), line):
                        hook_folders.add(m.group(1))
    for k, paths in handfiles:
        for p in paths:
            add_file(k, p)

    forced = list(args.area or [])
    known = {a["name"] for a in areas_table()}
    areas_on = []  # (area, reason)
    for a in areas_table():
        reason = area_trigger(a, touched, forced)
        if reason:
            areas_on.append((a, reason))
    for f in forced:
        if f not in known:
            areas_on.append(({"name": f, "local": [], "repo": None}, word("reason_forced")))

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

    test_cache = {}

    def test_sections():
        if "t" not in test_cache:
            text, sha = local("test", local_file(root, "test_rules"))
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
                return word("reason_file") % p
            base = p.split("/")[-1]
            if base not in need("generic_basenames") and word_in(base, para):
                return word("reason_file") % base
        for f in sorted(hook_folders):
            if word_in(f, para):
                return word("reason_folder") % f
        return None

    selected_decisions = []  # (key, id, reason, n)
    done_decisions = set()
    done_docs = set()

    for area, reason in areas_on:
        # local sources
        for spec in area.get("local", []):
            if spec[0] == "general":
                on_names = {a["name"] for a, _ in areas_on}
                ctext, csha = local("project", local_file(root, "project_rules"))
                cpairs = [(tag, t) for tag, t, kind, areas in
                          classify_rules(source_name("project"),
                                         parse_project_rules(ctext) if ctext else [])
                          if kind == "patch" and area_on(areas, on_names)]
                first = sorted((p for p in cpairs if is_first_question(p[0])),
                               key=lambda p: first_rank(p[0]))
                if first:
                    add_rows(source_label_of(source_name("project"), csha), first)
                if ctext:
                    found = {first_rank(p[0]) for p in first}
                    for i, sec in enumerate(first_sections()):
                        if i not in found:
                            warn("%s has no question under the section \"%s\": the sheet "
                                 "does not open with it" % (source_name("project"), sec))
                text, sha = local("global", args.global_rules)
                gpairs = [(tag, t) for tag, t, kind, areas in
                          classify_rules(source_name("global"),
                                         parse_global_rules(text) if text else [])
                          if kind == "patch" and area_on(areas, on_names)]
                if gpairs:
                    add_rows(source_label_of(source_name("global"), sha), gpairs)
                rest = [p for p in cpairs if not is_first_question(p[0])]
                if rest:
                    add_rows(source_label_of(source_name("project"), csha), rest)
                text, sha = local("workflow", local_file(root, "workflow_doc"))
                if text:
                    add_rows(source_label_of(word("label_workflow"), sha),
                             [(tag, t) for tag, t, kind, areas in
                              classify_workflow(parse_workflow(text))
                              if kind == "patch" and area_on(areas, on_names)])
            elif spec[0] == "test":
                secs, sha = test_sections()
                add_rows(source_label_of(word("label_test_rules") + spec[1], sha),
                         secs.get(spec[1], []))
            elif spec[0] == "skill":
                name = spec[1]
                text, sha = local("skill:" + name, skill_file(root, name))
                if text:
                    add_rows(source_label_of(word("label_skill") % name, sha),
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
            decs = [x for x in repo_ls(key, extra_path("decisions_dir")) if x.endswith(".md")]
            for path in decs:
                fname = path.split("/")[-1]
                did = "-".join(fname[:-3].split("-")[:2])
                if (key, did) in done_decisions:
                    continue
                why = None
                if any(did.startswith(p) for p in r.get("always_prefix", [])) or \
                        did in r.get("always_id", []):
                    why = word("reason_always")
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
                label = word("label_repo_doc") % (key, path, sha[:10])
                add_rows(label, pairs)
                selected_decisions.append((key, did, why, len(pairs)))
            if r.get("docs"):
                docs = [extra_path("agents_file")] + [
                    x for x in repo_ls(key, extra_path("repo_docs_dir")) if x.endswith(".md")]
                for path in docs:
                    if (key, path) in done_docs:
                        continue
                    done_docs.add((key, path))
                    text = repo_show(key, path)
                    if text is None:
                        continue
                    pairs = parse_repo_md(key, path.split("/")[-1], text)
                    if pairs:
                        add_rows(word("label_repo_doc") % (key, path, sha[:10]), pairs)

    # ------------------------------------------------------------ write out
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    not_yet = word("not_yet")
    lines = []
    lines.append(word("sheet_title") % args.patch)
    lines.append("")
    lines.append(word("sheet_generated") % now)
    lines.append(word("commits_line")
                 % (", ".join(commit_label) if commit_label else word("no_commits"), len(touched)))
    if args.pr:
        lines.append(word("pr_line") + ", ".join(args.pr))
    lines.append(word("areas_line") + ", ".join("%s (%s)" % (a["name"], r_) for a, r_ in areas_on))
    if selected_decisions:
        lines.append(word("decisions_line") + ", ".join(
            "%s/%s (%s)" % (k, d, why) for k, d, why, _ in selected_decisions))
    srcs = list(src_counts)
    lines.append(word("sources_line") + ", ".join(srcs))
    lines.append("")
    lines.append(word("table_header"))
    lines.append("|---|---|---|---|")
    for i, (tag, text, _src) in enumerate(rows.rows, 1):
        lines.append("| %d | %s (%s) | %s | %s |" % (i, text, tag, not_yet, not_yet))
    lines.append("")
    lines.append(word("files_open"))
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
        ncommon = compare(args, [("", tag, text) for tag, text, _ in rows.rows], now)

    # ----------------------------------------------------------- stdout
    print(word("out_areas"))
    for a, r_ in areas_on:
        print("  %s <- %s" % (a["name"], r_))
    print(word("out_rows") % len(rows.rows))
    print(word("out_rows_by_source"))
    for lbl, n in src_counts.items():
        print("  %4d  %s" % (n, lbl))
    if selected_decisions:
        print(word("out_decisions"))
        for k, d, why, n in selected_decisions:
            print(word("out_decision_item") % (k, d, why, n))
    print(word("out_files") % len(touched))
    print(word("out_written") % out_path)
    if ncommon is not None:
        print(word("out_compare") % (args.compare_out, ncommon))
    return 0


PR_REF_RE = re.compile(r"^[\w.-]+/[\w.-]+#\d+$")


def process_main(args):
    """--process: the process sheet of a release. The release section has the questions
    of kind release; the section of each pull request has those of kind pr, once per pull request."""
    if not args.release:
        die("--process needs --release TAG")
    if not args.pr:
        die("--process needs at least one --pr OWNER/REPO#N")
    for ref in args.pr:
        if not PR_REF_RE.match(ref):
            die("--pr expects OWNER/REPO#N, got %r" % ref)
    if len(set(args.pr)) != len(args.pr):
        die("--pr given twice for the same pull request")
    if args.patch or args.commits or args.files or args.area or args.repo_root:
        die("--process does not take --patch, --commits, --files, --area or --repo-root")
    out_path = os.path.abspath(args.out)

    kinds = {"release": [], "pr": []}  # kind -> [(tag, text, source label)]
    labels = []

    def take(source_label, classified):
        for tag, text, kind, _areas in classified:
            if kind in kinds:
                kinds[kind].append((tag, text, source_label))
        if source_label not in labels and any(c[2] in kinds for c in classified):
            labels.append(source_label)

    root = args.local_root
    ctext, csha = read_local(local_file(root, "project_rules"))
    if ctext:
        take(source_label_of(source_name("project"), csha),
             classify_rules(source_name("project"), parse_project_rules(ctext)))
    gtext, gsha = read_local(args.global_rules)
    if gtext:
        take(source_label_of(source_name("global"), gsha),
             classify_rules(source_name("global"), parse_global_rules(gtext)))
    wtext, wsha = read_local(local_file(root, "workflow_doc"))
    if wtext:
        take(source_label_of(word("label_workflow"), wsha),
             classify_workflow(parse_workflow(wtext)))
    skill_name = need("process_skill")
    stext, ssha = read_local(skill_file(root, skill_name))
    if stext:
        skill = []
        for tag, t in parse_skill(skill_name, stext):
            kind, areas = question_kind(source_name("release_skill"), "", t) \
                or ("patch", [need("default_area")])
            skill.append((tag, t, kind, areas))
        take(source_label_of(word("label_skill") % skill_name, ssha), skill)

    def section_rows(kind):
        rows = Rows()
        for tag, text, label in kinds[kind]:
            rows.add(tag, text, label)
        return rows.rows

    sections = [(word("process_release_section"), section_rows("release"))]
    sections += [(word("process_pr_section") % ref, section_rows("pr")) for ref in args.pr]

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    not_yet = word("not_yet")
    header = word("table_header")
    lines = [word("process_title") % args.release, "",
             word("process_release_line") % args.release,
             word("pr_line") + ", ".join(args.pr),
             word("process_generated") % (now, ", ".join(labels) or word("none_sources")), ""]
    for title, rows in sections:
        lines += ["## " + title, "", header, "|---|---|---|---|"]
        for i, (tag, text, _src) in enumerate(rows, 1):
            lines.append("| %d | %s (%s) | %s | %s |" % (i, text, tag, not_yet, not_yet))
        lines.append("")
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))

    ncommon = None
    if args.existing:
        ncommon = compare(args, [(title, tag, text) for title, rows in sections
                                 for tag, text, _ in rows], now)
    print(word("out_process") % args.release)
    for title, rows in sections:
        print("  %4d  %s" % (len(rows), title))
    print(word("out_written") % out_path)
    if ncommon is not None:
        print(word("out_compare") % (args.compare_out, ncommon))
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


def compare(args, skel_rows, now):
    """skel_rows: [(section, tag, text)]. Rows are matched by (section, tag); a skeleton
    without sections (the sheet of a patch) matches the existing sheet whatever its
    headings."""
    try:
        with open(args.existing, "r", encoding="utf-8", errors="replace") as f:
            text = f.read().replace("\r\n", "\n")
    except OSError as e:
        die("cannot read --existing: %s" % e, 1)
    sectioned = any(sec for sec, _, _ in skel_rows)
    existing = {}  # (section, tag) -> summary
    order = []
    section = ""
    for line in text.split("\n"):
        h = re.match(r"^##\s+(.*?)\s*$", line)
        if h:
            section = re.sub(r"\s+", " ", h.group(1)) if sectioned else ""
            continue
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
        if (section, tag) not in existing:
            order.append((section, tag))
        existing[(section, tag)] = summary
    skel = {(sec, tag): t for sec, tag, t in skel_rows}
    only_skel = [k for k in skel if k not in existing]
    only_exist = [k for k in order if k not in skel]
    common = [k for k in skel if k in existing]

    def item(k, body):
        sec, tag = k
        return "- `%s`%s: %s" % (tag, " [%s]" % sec if sec else "", body)

    none_item = word("compare_none")
    out = [word("compare_title") % (args.patch or args.release), "",
           word("compare_generated") % (now, args.existing), "",
           word("compare_only_skeleton") % len(only_skel), ""]
    out += [item(k, skel[k]) for k in only_skel] or [none_item]
    out += ["", word("compare_only_existing") % len(only_exist), ""]
    out += [item(k, existing[k]) for k in only_exist] or [none_item]
    out += ["", word("compare_common") % len(common), ""]
    cpath = os.path.abspath(args.compare_out)
    os.makedirs(os.path.dirname(cpath) or ".", exist_ok=True)
    with open(cpath, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out))
    return len(common)


if __name__ == "__main__":
    sys.exit(main())
