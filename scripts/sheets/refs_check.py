"""Every path cited in the documents exists.

Reads the configured documents (project rules, docs, rule folders and the research index); for
every path between backticks it looks, in this order, on disk, on the main branch of the product
repos (git ls-tree origin/main), in the source tree, for a shortened name (the prefix of a file or
the tail of a path of a repo), and inside the research folder. It also checks that every entry of
the research folder is named in its index.

Exit status: 0 when everything holds; 1 with, for every broken reference, where (file:line), what
(the path), how to fix it and the rule. A path that must not exist here (an example, a path of
another machine) goes in the exceptions of the local configuration with the reason; the list only
gets shorter.

Every value of one workspace (paths, repos, documents, exceptions, messages) is read from the local
configuration, see tools_config.py. Run it from any folder: it changes to the repos root.

Usage: python -I refs_check.py
"""
import fnmatch
import glob
import io
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tools_config  # noqa: E402

CFG = tools_config.section("refs_check")
MSG = CFG["messages"]
BS = chr(92)
ROOT = CFG["paths"]["repos_root"]
SOURCE = CFG["paths"]["source_tree"]
CLONES = [(os.path.basename(repo["clone"].rstrip("/" + BS)), repo["clone"]) for repo in CFG["repos"].values()]
RULE = CFG["words"]["rule"]
SKIP_PREFIX = tuple(CFG["words"]["skip_prefixes"])
DOC_FILES = CFG["paths_extra"]["doc_files"]
DOC_GLOBS = CFG["paths_extra"]["doc_globs"]
EXTRA_BASES = CFG["paths_extra"]["extra_bases_rel"]
RESEARCH = CFG["paths_extra"]["research_rel"]
INDEX = RESEARCH + "/INDEX.md"
ELLIPSIS = chr(0x2026)


def repo_index():
    files, dirs = set(), set()
    for name, clone in CLONES:
        out = subprocess.run(['git', '-C', clone, 'ls-tree', '-r', '--name-only', 'origin/main'],
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout.split('\n')
        for f in filter(None, out):
            files.add(f'{name}/{f}')
            files.add(f)
            parts = f.split('/')
            for i in range(1, len(parts)):
                dirs.add('/'.join(parts[:i]))
                dirs.add(f'{name}/' + '/'.join(parts[:i]))
    return files, dirs


def research_index():
    found = set()
    for dp, dn, fn in os.walk(f'{ROOT}/{RESEARCH}'):
        dn[:] = [d for d in dn if d not in ('.git', 'node_modules', '__pycache__')]
        rel = os.path.relpath(dp, f'{ROOT}/{RESEARCH}').replace(BS, '/')
        for n in dn + fn:
            found.add(n if rel == '.' else f'{rel}/{n}')
    return found


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    os.chdir(ROOT)
    files, dirs = repo_index()
    research = research_index()
    every = files | dirs
    tails = {p.split('/', 1)[1] for p in every if '/' in p}
    allowed = {e['path'] for e in CFG['exceptions']}
    idx_text = io.open(INDEX, encoding='utf-8').read()
    # the clones of the study repos that the index names with an absolute path
    clones = sorted({p.replace(BS, '/').rstrip('/') for p in re.findall(r'`([A-Za-z]:[\\/][^`]+)`', idx_text)
                     if os.path.isdir(p)})
    bases = ([f'{ROOT}'] + [f'{ROOT}/{b}' for b in EXTRA_BASES] + [SOURCE] + clones
             + [os.path.dirname(c) for c in clones])
    # a study clone can lag behind its main (a local commit of another line keeps it from moving):
    # what is on its origin/main counts too, as for the product repos
    for c in clones:
        if os.path.isdir(f'{c}/.git'):
            out = subprocess.run(['git', '-C', c, 'ls-tree', '-r', '--name-only', 'origin/main'],
                                 capture_output=True, text=True, encoding='utf-8').stdout.splitlines()
            for f in filter(None, out):
                every.add(f)
                parts = f.split('/')
                for i in range(1, len(parts)):
                    every.add('/'.join(parts[:i]))

    def exists(t):
        t = t.replace(BS, '/').rstrip('/')
        if re.match(r'^[A-Za-z]:/', t):
            return any(c in t for c in '<*' + ELLIPSIS) or os.path.exists(t)
        t = re.split(r'[#:\[]', t)[0]
        if any(c in t for c in '<*' + ELLIPSIS + '{') or '...' in t or '/' not in t:
            return True
        if t.startswith('../'):
            t = t[3:]
        if t in every or any(os.path.exists(f'{b}/{t}') for b in bases):
            return True
        if glob.glob(f'{ROOT}/{glob.escape(t)}*'):
            return True
        if any(p.startswith(t) for p in every) or any(x.endswith('/' + t) or x == t for x in tails):
            return True
        if any(r == t or r.endswith('/' + t) for r in research):
            return True
        return False

    docs = list(DOC_FILES)
    for pattern in DOC_GLOBS:
        docs += glob.glob(pattern, recursive=True)
    docs.append(INDEX)
    broken = []
    for f in docs:
        for n, line in enumerate(io.open(f, encoding='utf-8'), 1):
            for m in re.finditer(r'`([^`\s]+)`', line):
                t = m.group(1)
                if (BS not in t and '/' not in t) or t.startswith(SKIP_PREFIX) or t in allowed:
                    continue
                if not exists(t):
                    broken.append((f.replace(BS, '/'), n, t))

    patterns = [p for p in re.findall(r'`([^`\s]*\*[^`\s]*)`', idx_text)]
    unlisted = [e for e in sorted(os.listdir(RESEARCH))
                if e != 'INDEX.md' and e not in idx_text
                and not any(fnmatch.fnmatch(e, p) for p in patterns)]

    for f, n, t in broken:
        print(MSG['broken'].format(file=f, line=n, ref=t, rule=RULE))
    for e in unlisted:
        print(MSG['unlisted'].format(entry=e, rule=RULE))
    if broken or unlisted:
        return 1
    print(MSG['ok'].format(count=len(docs)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
