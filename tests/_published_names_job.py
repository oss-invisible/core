"""The job `published-names` as every repository has it, and the jobs of a workflow. Read by the test that holds the job
and by the test of the limits of git; a module of its own, because a test file imports no other test file."""
import re

# The whole job, comments aside. No `needs`, no `if`, no `env` and no step but these two: it runs on every round, and the
# job that holds the key runs none of the code of the change it reads.
JOB = re.compile(
    r"    runs-on: ubuntu-latest\n"
    r"    timeout-minutes: 5\n"
    r"    permissions:\n"
    r"      contents: read\n"
    r"      pull-requests: read(?: +#.*)?\n"
    r"    steps:\n"
    r"      - uses: actions/checkout@[0-9a-f]{40}(?: +#.*)?\n"
    r"        with:\n"
    r"          fetch-depth: 0\n"
    r"          persist-credentials: false\n"
    r"      - uses: oss-invisible/core/\.github/actions/published-names@[0-9a-f]{40}(?: +#.*)?\n"
    r"        with:\n"
    r"          key: \$\{\{ secrets\.INVISIBLE_NAMES_KEY \}\}\n")


def jobs(text):
    """{name: the lines of the job, without comments and blank lines}."""
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):[ \t]*\n", text.split("\njobs:\n", 1)[1])
    return {name: "".join(line + "\n" for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#"))
            for name, block in zip(parts[1::2], parts[2::2])}
