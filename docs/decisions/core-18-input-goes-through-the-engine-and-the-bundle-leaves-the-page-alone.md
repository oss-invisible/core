# core-18: input and mutations go through the engine, and the bundle leaves the page alone

**Rule.** Input reaches the page as an event Firefox itself makes, and the injected script is invisible to the page.
- Firefox runs the mutations and the input through `Page.selectOptions`, `Page.setUserInput` and `Page.setFileInputFiles`. The script only resolves indexes and the normalised value.
- `fill` on a text field returns `needsinput` and the text is typed; on date, color, range and time it returns `done`.
- `dispatchMouseEvent` answers after the page handled the event. `Page.dispatchKeyEvent` accepts only `keydown` and `keyup`.
- The bundle does not touch the window, neither at construction nor after. It has no listener on real events and sends no `CustomEvent` to the page. The hit-target check is a pure DOM read. The properties of the site are read with `Object.getOwnPropertyDescriptor`, with no getter invoked.
- The script is loaded whole in the world `__ctx_aux__` with `isUtilityWorld=true` and `isUnderTest=false`. `checkElementStates` is always awaited. `fill` and `selectOption` resolve instead of writing `value`.
- The bundle changes only inside the blocks marked `MODIFIED by invisible_playwright`; `scripts/gen_injected_source.py` refuses an extract that does not carry the marker.

**Enforced by.** `tests/test_injected_page_surface.py::test_the_bundle_does_not_touch_the_page` fails when the bundle touches the window in any phase. `tests/test_injected_page_surface.py::test_the_gate_catches_a_listener_planted_in_the_constructor`, `::test_the_gate_catches_a_listener_planted_in_the_hit_target_check` and `::test_the_gate_catches_a_probe_dispatched_on_the_page` fail when the gate itself stops seeing a planted listener or probe. `tests/test_injected_page_surface.py::test_the_hit_target_check_still_answers` fails when the check stops answering. `tests/test_juggler_actions.py::test_select_option_hands_the_resolved_options_to_the_engine` and `::test_a_picked_value_is_committed_by_the_engine` fail when a value is written by the script instead of the engine. `tests/test_juggler_actions.py::test_keyup_NEVER_carries_the_text` fails when a `keyup` carries text. `tests/test_input_is_born_before_the_page_sees_it.py::test_every_key_event_carries_a_latency_when_the_session_has_one` fails when the input events lose their birth latency. `tests/test_injected_generator_names_no_dead_path.py::test_without_a_bundle_it_stops_and_says_how_to_get_one` fails when the generator takes a default bundle path. The wrapper's e2e suite checks the trusted input events in a real browser.

**Why.** A synthetic event from a script is not trusted, while the events Firefox generates are. The page must not see the automation, and the bundle runs in the utility world. A touch of the window or a listener would be visible to the page.

**Files.** `src/invisible_core/juggler/injected.js`, `src/invisible_core/juggler/injected.py`, `src/invisible_core/juggler/protocol.py`, `scripts/gen_injected_source.py`, `tests/gates/injected_page_surface.js`.

**Don't.**
- Add listeners or events towards the page, write `element._ariaRef` outside the ai mode, set `isUnderTest=true`, or replace the bundle with an upstream one.
- Simulate input with events dispatched by the script, add `Page.dispatchTrustedInputEvents`, or send a `keyup` with `text`.
