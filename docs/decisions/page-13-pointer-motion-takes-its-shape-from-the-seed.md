# page-13: pointer motion takes its shape from the seed, humanize is on by default

**Rule.** `InvisiblePlaywright` uses `humanize=True` by default. The shape of a pointer path comes from the session seed: the geometry of the arm, the control nodes, the easing, the duration, the sampling step, the tremor, the overshoot, the repeated pixels and the macro parameters. The same seed gives the same path byte for byte. Different seeds give different families of paths. *Question:* Is `humanize=True` the default of `InvisiblePlaywright`, and does every shape parameter of the pointer path come from the session seed, with the same seed giving the same bytes and different seeds different families (file:line, test)?
- The source holds only safety limits, never shape. *Question:* Does the source hold only safety limits and no shape (grep result, test)?

**Enforced by.** `tests/test_motion.py::test_same_seed_is_byte_identical` fails when the same seed does not give the same path. `tests/test_motion.py::test_different_seeds_draw_different_styles`, `tests/test_motion.py::test_shape_family_differs_between_seeds` and `tests/test_motion.py::test_two_sessions_trace_visibly_different_curves` fail when the shape stops depending on the seed. `tests/test_motion.py::test_every_style_field_is_covered_by_a_derived_bound` and `tests/test_motion.py::test_every_style_draw_lands_inside_its_own_source_range` fail when a style field is not drawn from a range, which is what a constant in the source looks like. `tests/test_motion_fingerprint.py::test_the_dispatched_pixels_are_unchanged` fails when the paths move without a decision. `invisible_playwright: tests/test_cursor_wiring.py::test_humanize_default_is_still_on` fails when the default of `humanize` is no longer `True`.

**Why.** The path is observable by the page, so every constant that decides its shape is a decision. A teleporting pointer is recognised as generic automation, and a constant shared by all the code of the path is a signature shared by all accounts.

**Files.** `src/invisible_core/juggler/_motion.py`, `src/invisible_core/juggler/_behaviour.py`, `invisible_playwright: src/invisible_playwright/_cursor.py`, `invisible_playwright: src/invisible_playwright/launcher.py`.

**Don't.**
- Write into the source a constant that decides the shape of the path. *Question:* Is a constant that decides the shape of the path written in the source (grep result)?
- Make `humanize=False` the default. *Question:* Is `humanize=False` the default anywhere (file:line)?
