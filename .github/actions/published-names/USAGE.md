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

Every commit of the range: the added lines, the names of added files, the message, the author and the committer (of a
merge commit, what none of its parents has). The name of the pushed branch. The title, the body and the branch name of
the pull request. A line the base already has in the same file, and a file the base already has, are not counted. Of the
author and the committer only the listed names are looked for. In a commit GitHub wrote itself (its merge button, its
queue, its editor: GitHub itself as committer, author on a `users.noreply.github.com` address) the author is not read:
it is the name the account shows, which no commit chooses.

An e-mail address under a top-level name that RFC 2606 and 6761 reserve (`.test`, `.example`, `.invalid`,
`.localhost`) is nobody's address and is not counted; the domain has to end in that name.

A binary file is read like the others, so a NUL byte hides nothing. In a file that is not text (it has a NUL byte and is
neither UTF-16 with its byte order mark nor UTF-8) e-mail and public addresses are not looked for: fonts and archives
carry those of their authors.

Not read: what is compressed or encoded inside a file, and the names and messages of tags (a job that runs on branches
never sees one).

| Event | Range | Already public | Text of the pull request |
|---|---|---|---|
| pull request | merge base to head | the base | from the event |
| merge queue | the group | its base | asked to GitHub by the number in the ref of the group |
| push to the default branch, `release/**`, `engine/**` | before to after | before (and the default branch) | asked to GitHub for each commit |
| push to another branch | merge base with the default branch to head | the default branch | none |
| run by hand, on a branch with commits of its own | merge base with the default branch to head | the default branch | none |
| run by hand, head already on the default branch | the last merge, `HEAD^1..HEAD` | `HEAD^1` | asked to GitHub for each commit |

A run by hand on the default branch reads its last merge (or its last commit), not the history before it. Red, because
a green would say nothing: any other event, a push to the default branch without the commit it had, a shallow checkout, a
merge group that does not name its pull request, a pull request text GitHub does not give. A merge group carries one pull
request: the queue must ask every group to be green.

A pull request from a fork, or by Dependabot, gets no secret: the job says
`not checked here: read again in the merge queue / on the push`, checks what needs no list, and the listed names, the
title, the body and the branch name included, are read in the merge queue or on the push to the default branch. Every
other run without the key is red. In a repository without a merge queue that reading comes after the merge; a title or
body changed later is not read again.

## A pull request of an author who is not us

The core's `names-of-pr.yml` reads it before it is merged, with the key. It is started by hand, from `main`:

    gh workflow run names-of-pr.yml -R oss-invisible/core --ref main -f repo=<repository> -f pr=<number> -f sha=<head>

`of_pull_request.py` fetches the pull request into a bare clone and reads it as data: nothing of it is checked out or
run. The log says `clean`, `found N` or `not read` and why, and the title of the run says which repository, pull request
and commit it read. A new commit, or a title or body changed after the run, needs a new run.

## The list

`names.hmac` holds `HMAC-SHA256(key, sha256(name))` for each name, for each name of ours that is also looked for inside
a word, for each directory of ours and for each exception, and a last control row that only the right key matches. It is
written by the holder of the key, never by hand. A new name is a new commit of this file, and every workflow then cites
that commit.

A name matches across case, punctuation and separators, over runs of up to three words, on one line or broken over two
lines that follow each other; a longer word that contains it does not match. A name of ours is found inside a longer word too, and across two words that follow
each other.

## The log

It is public: how many, of which kind, in which sort of place, and the command that shows the places on a PC that has
the key. The command is refused inside a run.
