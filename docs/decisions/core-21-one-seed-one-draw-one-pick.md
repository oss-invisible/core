# core-21: one kind of seed, one draw, one pick

**Rule.** A seed is an int in `0 .. 2**31 - 1`. A bool, a float, a str, a negative int or a larger one is a `ValueError` where the seed enters: `generate_profile`, `resolve_session_seed` (the seed given and the one a profile records) and `record_session_seed`, so `get_default_stealth_prefs` refuses it before it asks the network. *Question:* Is a value outside `0 .. 2**31 - 1`, a bool, a float or a str refused at each of these entries, before the network (test)?
- `draw(seed, field, option)` is BLAKE2b over the JSON text of `[seed, field, option]`, cut to 64 bits, with no state. *Question:* Does a draw depend on the seed, the field and the option only, with the same bits on Windows and Linux (test)?
- `pick` is weighted rendezvous hashing: every option scores `weight / -ln(u)`, with `u = (2d + 1) / 2**65` from its own draw `d`, and the highest score wins. Scores are compared as exact fractions. `-ln(u)` is an integer in units of `2**-96`, built from a table of `decimal`'s correctly rounded `ln`, and no floating-point logarithm is used. *Question:* Is `-ln(u)` within `2**-90` of the exact value, with no floating-point logarithm in the module (test)?
- A change of a table moves only the seeds that enter or leave the rows that changed, and the order of the rows changes nothing. *Question:* On the thread table, does taking rows out, adding one, or lowering or raising a weight move only those seeds, and does reversing the rows move none (test)?

**Enforced by.** `tests/test_one_seed_one_draw_one_pick.py::test_a_seed_out_of_range_is_refused_where_it_enters` and `::test_a_profile_that_records_a_seed_out_of_range_is_refused` fail when an entry accepts a seed out of range. `::test_the_draws_and_the_picks_are_the_same_bits_on_every_system` fails when a draw, a logarithm or a pick changes, on either system of the CI. `::test_the_integer_logarithm_is_within_2_to_the_minus_90_of_the_exact_one` and `::test_the_draw_module_uses_no_floating_point_logarithm` fail when the logarithm drifts or comes from the platform. `::test_a_change_of_a_table_moves_only_the_seeds_that_enter_or_leave_the_rows_that_changed` fails when a change moves a seed it does not concern.

**Why.** A field drawn from a shared stream moves every field drawn after it, and Python does not promise the same `choices`, `randint` and `randrange` across versions. With a cumulative walk, taking the odd thread counts out moved 23.4% of the seeds, where 3.0% had one; this pick moves exactly those 3.0% (#419). `math.log` comes from the platform's C library, which does not promise the same last bit everywhere.

**Files.** `src/invisible_core/_fpforge/_draw.py`, `src/invisible_core/session_seed.py`, `src/invisible_core/_fpforge/profile.py` (`generate_profile`).

**Don't.**
- Give `pick` a cumulative walk, a float score or `math.log`. *Question:* Does `pick` walk cumulative weights, score in floats or call a floating-point logarithm (grep result)?
- Let an entry convert a seed with `int()`. *Question:* Does an entry convert a seed with `int()` instead of refusing what is not one (grep result)?
