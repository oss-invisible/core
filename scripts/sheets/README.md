# Sheet tools

Small command-line tools that build, fill and check the question sheet of a change: a table with one row per question, each
row with an answer and the proof of it. Python 3 standard library only, plus `gh` for the ones that read pull requests.

| file | what it does |
|---|---|
| `question_sheet.py` | writes the skeleton of the sheet of a change, and compares a sheet with its skeleton |
| `question_sheet_legacy.py` | the skeleton as it was before the short sheets |
| `process_sheet.py` | fills the factual rows of a release process sheet from the repositories and the runs |
| `sheet_gate.py` | blocks the merge of a pull request whose sheet is missing or incomplete (a hook, or `--check`) |
| `sheet_watch.py` | reports the pull requests whose sheet is incomplete, and what changed since the last run |
| `refs_check.py` | checks that every path cited in the rule documents exists |
| `tools_config.py` | reads the local configuration file the tools share |

## Local data

The tools hold no value of a workspace: paths, repository names, committer identities, the tables of rules and the words
the sheets are written in all come from one JSON file, named by `SHEET_TOOLS_CONFIG` (by default `local.json` beside
`tools_config.py`). That file is not part of this repository.

The data of this workspace stays in that local file, and in an encrypted bundle (`data/bundle.tar.gpg`, symmetric
AES-256) that holds the same file, the documents the tools read and the fixtures of the tests. The key is a secret of the
repository and is never in a file.

## Tests

The tests read the opened bundle from the folder named by `SHEET_TOOLS_BUNDLE`. Without that variable `conftest.py` leaves
them out of the collection, so the default suite does not run them.

They run in the `sheets.yml` workflow, which opens the bundle with the secret, runs the tests on Linux and on Windows, and
prints only the number of tests and the names of the failing ones (never an assertion, a traceback or any text of the
bundle). The report is red when fewer tests ran than expected (`report.py --at-least N`), and the report that judges
is the one of `main`, not the one of the branch. The full report of a failing run is encrypted with the same key before
it is uploaded. A second job, `bite`, first checks that the report itself is red when it must be (`bite.py --check-judge`),
then breaks each tool on purpose and requires its tests to fail (`bite.py`). A last job, `verdict`, is the one verdict of
the workflow: green only when `tests` and `bite` are both green.

A pull request from a fork has no access to the secret: the workflow stops at once, and a maintainer runs the tests on a
branch of this repository.
