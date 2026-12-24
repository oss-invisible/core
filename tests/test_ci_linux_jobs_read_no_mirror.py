"""No Linux job of the core's workflows reads Ubuntu's mirror: their apt reads only the run's linux-deps repository.

A leg of the wrapper-on-this-core job was cancelled at its time limit after 20 minutes inside `apt-get` / `playwright install-deps`, with no step red. The speed of a
mirror is a third party's. The wrapper's .github/workflows/linux-deps.yml (called from here at a commit, not copied) reads Ubuntu's archive once per runner image and
list, keeps the files in a cache and hands the jobs of the run a repository, the artifact linux-deps-<name>. Its own form is checked by the wrapper's test of the same
name; here the callers are checked, on the files themselves:

  1. In a job the only apt lines are the `update` and the `install --no-download` of the local repository, and no job runs `playwright install-deps` or
     `playwright install --with-deps`.
  2. A job that installs names a linux-deps call in its `needs`, downloads its artifact into /tmp/linux-deps and does so before the install.
  3. A job that starts `xvfb-run` installs from such a job.

The checker is run on known-bad inputs first. PyYAML is not a dependency, so the files are read as text.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
INSTALL_DEPS = r"(?<![-\w])(install-deps|--with-deps)(?![-\w])"
CALL = "uses: oss-invisible/playwright/.github/workflows/linux-deps.yml@"
APT_LOCAL = ("-o Dir::Etc::SourceList=/tmp/linux-deps-apt/sources.list -o Dir::Etc::SourceParts=/tmp/linux-deps-apt/parts "
             "-o Dir::State::Lists=/tmp/linux-deps-apt/lists -o Acquire::Languages=none")
UPDATE = "sudo apt-get $APT update"
INSTALL = "sudo apt-get $APT install -y --no-download --no-install-recommends $(cat /tmp/linux-deps/roots.txt)"
ALLOWED = (UPDATE, INSTALL)
SOURCES_LINE = 'echo "deb [trusted=yes] file:/tmp/linux-deps ./" | sudo tee /tmp/linux-deps-apt/sources.list >/dev/null'
COPY = "sudo cp /tmp/linux-deps/*.deb /var/cache/apt/archives/"
APT_WORDS = re.compile(r"apt-get|apt install|apt update|apt upgrade|apt-cache")
DOWNLOAD = re.compile(
    r"uses: actions/download-artifact@\S+[^\n]*\n\s+with:\s*\n\s+name: \$\{\{ needs\.([A-Za-z0-9_-]+)\.outputs\.artifact \}\}\n\s+path: /tmp/linux-deps\b")


def jobs_of(text):
    """{name: code of the job}, from the header `  <name>:` to the next one; comments dropped, a line that ends with a backslash joined to the next."""
    head, sep, body = text.partition("\njobs:\n")
    assert sep, "no jobs: in the workflow"
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):[ ]*$", body)
    out = {}
    for name, chunk in zip(parts[1::2], parts[2::2]):
        lines = [l for l in chunk.splitlines() if not l.lstrip().startswith("#")]
        out[name] = re.sub(r"\\\n\s*", " ", "\n".join(lines))
    return out


def needs_of(code):
    inline = re.search(r"(?m)^    needs:[ ]*(.+)$", code)
    if inline:
        return set(re.findall(r"[A-Za-z0-9_-]+", inline.group(1)))
    block = re.search(r"(?m)^    needs:[ ]*\n((?:      - .+\n?)+)", code)
    return set(re.findall(r"[A-Za-z0-9_-]+", block.group(1))) if block else set()


def violations(name, text):
    """What `text` (the workflow `name`) breaks of the rules, one line each."""
    bad = []
    jobs = jobs_of(text)
    callers = {j: c for j, c in jobs.items() if CALL in c}
    names = []
    for job, code in jobs.items():
        lines = code.splitlines()
        apt_lines = [l.strip() for l in lines if APT_WORDS.search(l)]
        for line in lines:
            if re.search(INSTALL_DEPS, line):
                bad.append("%s %s: `playwright install-deps` installs from the archive: %s" % (name, job, line.strip()))
        for line in apt_lines:
            if line not in ALLOWED:
                bad.append("%s %s: an apt line that is not one of the two the repository allows: %s" % (name, job, line))
        installs = [m.start() for m in re.finditer(re.escape(INSTALL), code)]
        if apt_lines or installs:
            for need in ALLOWED:
                if need not in apt_lines:
                    bad.append("%s %s: lacks `%s`" % (name, job, need))
            if ('APT="%s"' % APT_LOCAL) not in code:
                bad.append("%s %s: APT is not the local sources list, sources folder and lists folder under /tmp/linux-deps-apt, with Acquire::Languages=none" % (name, job))
            if SOURCES_LINE not in code:
                bad.append("%s %s: the sources list is not the one line `deb [trusted=yes] file:/tmp/linux-deps ./`" % (name, job))
            if [l.strip() for l in lines if "sources.list" in l and not l.lstrip().startswith("APT=")] != [SOURCES_LINE]:
                bad.append("%s %s: something else writes or names the sources list" % (name, job))
            if COPY not in code:
                bad.append("%s %s: lacks `%s`" % (name, job, COPY))
            elif installs and code.index(COPY) > installs[0]:
                bad.append("%s %s: copies the files into apt's archives after the install" % (name, job))
        if installs:
            wanted = DOWNLOAD.search(code)
            if not wanted:
                bad.append("%s %s: installs from the repository but does not download the artifact of a linux-deps job into /tmp/linux-deps" % (name, job))
            else:
                source = wanted.group(1)
                if source not in callers:
                    bad.append("%s %s: downloads the artifact of %s, which is not a call of linux-deps.yml" % (name, job, source))
                if source not in needs_of(code):
                    bad.append("%s %s: downloads the artifact of %s without `needs` on it" % (name, job, source))
                if wanted.start() > installs[0]:
                    bad.append("%s %s: installs before it downloads the artifact" % (name, job))
        elif "xvfb-run" in code and CALL not in code:
            bad.append("%s %s: runs `xvfb-run` and installs no package from a linux-deps job" % (name, job))
        if CALL in code:
            m = re.search(r"\n      name: (\S+)", code)
            if not m:
                bad.append("%s %s: a call of linux-deps.yml without a name" % (name, job))
            else:
                names.append(m.group(1))
            if re.search(r"(?m)^      playwright:", code):
                bad.append("%s %s: the input `playwright` is gone (the pin is read from `playwright_wrapper_ref`)" % (name, job))
    if len(names) != len(set(names)):
        bad.append("%s: two calls of linux-deps.yml with the same name (one artifact for both)" % name)
    return bad


def repository_workflows():
    return sorted(WORKFLOWS.glob("*.yml"))


GOOD = """name: x
jobs:
  linux-deps-x:
    name: linux-deps-x
    uses: oss-invisible/playwright/.github/workflows/linux-deps.yml@0000000000000000000000000000000000000000
    with:
      name: x
      packages: xvfb
  leg:
    needs: [core, linux-deps-x]
    runs-on: ubuntu-24.04
    steps:
      - name: The Linux packages (the run's linux-deps-x job, no mirror)
        uses: actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093 # v4
        with:
          name: ${{ needs.linux-deps-x.outputs.artifact }}
          path: /tmp/linux-deps
      - name: System deps
        run: |
          set -euo pipefail
          read -r OS VER < /tmp/linux-deps/image.txt
          echo "the repository was read on $OS $VER; this runner is $ImageOS $ImageVersion"
          sudo mkdir -p /tmp/linux-deps-apt/lists/partial /tmp/linux-deps-apt/parts
          echo "deb [trusted=yes] file:/tmp/linux-deps ./" | sudo tee /tmp/linux-deps-apt/sources.list >/dev/null
          APT="-o Dir::Etc::SourceList=/tmp/linux-deps-apt/sources.list -o Dir::Etc::SourceParts=/tmp/linux-deps-apt/parts -o Dir::State::Lists=/tmp/linux-deps-apt/lists -o Acquire::Languages=none"
          sudo apt-get $APT update
          sudo cp /tmp/linux-deps/*.deb /var/cache/apt/archives/
          sudo apt-get $APT install -y --no-download --no-install-recommends $(cat /tmp/linux-deps/roots.txt)
          xvfb-run -a true
"""
APT_UPDATE = "          sudo apt-get $APT update\n"
APT_INSTALL = "          sudo apt-get $APT install -y --no-download --no-install-recommends $(cat /tmp/linux-deps/roots.txt)\n"
FIRST_FORM = ('          set -- /tmp/linux-deps/*.deb\n'
              '          sudo apt-get install -y -qq --no-download --no-install-recommends "$@"\n')


def test_the_good_input_is_clean():
    assert violations("good.yml", GOOD) == []


@pytest.mark.parametrize("old, new, said", [
    ('sudo apt-get $APT update\n', 'sudo apt-get update\n', "not one of the two"),
    ("          xvfb-run -a true\n", "          sudo python -m playwright install-deps firefox\n          xvfb-run -a true\n", "installs from the archive"),
    ("          xvfb-run -a true\n", "          python -m playwright install --with-deps firefox\n          xvfb-run -a true\n", "installs from the archive"),
    ("    needs: [core, linux-deps-x]\n", "    needs: [core]\n", "without `needs`"),
    ("          path: /tmp/linux-deps\n", "          path: /tmp/other\n", "does not download the artifact"),
])
def test_a_job_that_reads_the_mirror_or_skips_the_repository_is_red(old, new, said):
    assert GOOD.count(old) == 1
    bad = violations("x.yml", GOOD.replace(old, new))
    assert any(said in line for line in bad), bad


def test_no_workflow_of_the_core_reads_the_mirror():
    files = repository_workflows()
    assert any(CALL in f.read_text(encoding="utf-8") for f in files), "no workflow calls linux-deps.yml: the check would say nothing"
    bad = [line for f in files for line in violations(f.name, f.read_text(encoding="utf-8"))]
    assert bad == [], "\n".join(bad)
