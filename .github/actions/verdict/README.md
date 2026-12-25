# verdict, attest-verdict, verify-verdict

The rule of each is at the top of its script. Cite them by commit.

## Limits

- `verdict` judges the whole run: only the last job of the run can use it. A gate inside a reusable workflow that runs
  while other jobs of the run are still going is red.
- The second attempt (a red run again is still red; a preparation job run again and green is green) is proved by the unit
  tests of `tests/test_verdict_action.py` with the job list of the API written by hand, not by a run on GitHub.
