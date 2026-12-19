# core-23: no seed gives a value that no real machine has

**Rule.** The machine of every seed keeps the invariants of `tests/_no_impossible_value.py`. An invariant is a fact about a real Windows machine running Firefox, written with its source: the vendor is its renderer's, an integrated GPU comes with a thread count of a processor of its family, the work area ends at the taskbar. *Question:* Does every seed keep every invariant, and does each invariant name where it is known from (test)?
- An invariant is read where a page reads it, in the prefs, and on the two things the prefs carry only in part: the device and the browsing history. *Question:* Is each invariant read from the prefs, or from the device or the browsing history of the profile (file:line)?
- The 2,000 seeds of the gate keep them in the suite, and 200,000 in the `wide-judge` job of CI, which `gate` requires. *Question:* Are the invariants checked on 2,000 seeds in the suite and on 200,000 in the job that `gate` requires (test)?
- A seed is not drawn again, and no seed is filtered out, to keep an invariant: the tables and the parents of a field keep it for every seed (core-22). *Question:* Is any seed drawn again or filtered to avoid an impossible value (grep result)?
- A pin is the caller's will: a pinned machine may break an invariant, and the test makes its known-bad machines that way. *Question:* Does a pin that makes an impossible machine go through as it is given (test)?

**Enforced by.** `tests/test_no_seed_gives_an_impossible_value.py::test_no_seed_of_the_gate_gives_an_impossible_value` fails when a seed of the gate breaks an invariant. `::test_an_invariant_is_red_on_a_machine_that_breaks_it_and_holds_on_the_seed_s_own` fails when an invariant no longer sees the machine that breaks it, and `::test_every_invariant_has_a_machine_that_breaks_it` when an invariant has no such machine. `::test_every_invariant_names_its_source_and_a_file_it_names_is_there` fails when an invariant has no source or names a file that is gone. `tests/test_wide_judge_needed.py::test_ci_runs_wide_where_the_script_says_and_gate_requires_it` fails when the job no longer checks the 200,000 seeds or `gate` stops requiring it.

**Why.** A page cross-checks what it reads: a thread count against the GPU, the work area against the screen, the vendor against the renderer. On main's generator, over the same 200,000 seeds, 3.0% had an odd thread count, 15.3% an integrated GPU with a count that no processor of its family has, and 41.2% a codec off that Firefox ships on: 52.5% of seeds broke at least one (#419).

**Files.** `tests/_no_impossible_value.py`, `tests/test_no_seed_gives_an_impossible_value.py`, `scripts/tables/sources/integrated-gpu-processors.json`, `.github/workflows/ci.yml` (`wide-judge`).

**Don't.**
- Add an invariant without its source, or one that only repeats a table. *Question:* Does an invariant lack a source, or hold only what its own table says (file:line)?
- Keep an invariant by drawing a seed again or by leaving seeds out. *Question:* Is a seed redrawn or left out to keep an invariant (grep result)?
