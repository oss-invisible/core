# published-names

Red when a change brings into a public repository a listed name, a path of ours, an e-mail or public address, or a
machine name. It is the check on GitHub; a pre-push hook on the writer's side runs before it, and only the hook can
stop a word before it is public.

## In a workflow

```yaml
  published-names:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: read
      pull-requests: read
    steps:
      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4 (v4.4.0)
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: oss-invisible/core/.github/actions/published-names@<40 hex>
        with:
          key: ${{ secrets.INVISIBLE_NAMES_KEY }}
```

The `gate` of the workflow has the job in its `needs` and demands `success` of it.

## What it reads

The added lines, the names of added files and the commit messages of the range, both the net change and every commit of
it (of a merge commit, what none of its parents has); the title, the body and the branch name of the pull request. A
line the base already has in the same file, and a file the base already has, are not counted. Binary files are not read.

| Event | Range | Already public | Text of the pull request |
|---|---|---|---|
| pull request | merge base to head | the base | from the event |
| merge queue | the group | its base | asked to GitHub for each commit |
| push to the default branch, `release/**`, `engine/**` | before to after | before (and the default branch) | asked to GitHub for each commit |
| push to another branch | merge base with the default branch to head | the default branch | none |
| run by hand, on a branch with commits of its own | merge base with the default branch to head | the default branch | none |
| run by hand, head already on the default branch | the last merge, `HEAD^1..HEAD` | `HEAD^1` | asked to GitHub for each commit |

A run by hand on the default branch reads its last merge (or its last commit), not the history before it. Red, because
a green would say nothing: any other event, a push to the default branch without the commit it had, a shallow checkout, a
pull request text GitHub does not give.

A pull request from a fork, or by Dependabot, gets no secret: the job says
`not checked here: read again in the merge queue / on the push`, checks what needs no list, and the listed names, the
title, the body and the branch name included, are read in the merge queue or on the push to the default branch. Every
other run without the key is red. In a repository without a merge queue that reading comes after the merge; a title or
body changed later is not read again.

## The list

`names.hmac` holds `HMAC-SHA256(key, sha256(name))` for each name, for each name of ours that is also looked for inside
a word, for each directory of ours and for each exception, and a last control row that only the right key matches. It is
written by the holder of the key, never by hand. A new name is a new commit of this file, and every workflow then cites
that commit.

A name matches across case, punctuation and line-internal separators, over runs of up to three words; a longer word
that contains it does not match. A name of ours is found inside a longer word too, and across two words that follow
each other.

## The log

It is public: how many, of which kind, in which sort of place, and the command that shows the places on a PC that has
the key. The command is refused inside a run.
