#!/usr/bin/env bash
# Prints only the verdict of a log of `pytest -q -rs` of a test that reads the engine: the engine is private and the log of this repository is public,
# so no path and no line of its code goes into it. Printed: the names of the tests that failed or errored (parameters dropped), the count line of pytest
# and the number of skip lines. To see the rest, run the same test on a checkout of the engine. $1: the log.
sed -n -E -e 's/^(FAILED|ERROR) ([^[ ]+).*/\1 \2/p' -e '/^[0-9]+ (passed|failed|skipped|deselected|errors?|warnings?)[ ,]/p' -e '/^no tests ran/p' "$1"
echo "skip lines: $(grep -c '^SKIPPED' "$1")"
