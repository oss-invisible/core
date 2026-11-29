# page-04: canvas noise is applied only on read, only on WebGL and WebGPU

**Rule.** Noise is a projection applied when a page reads pixels (`toDataURL`, `toBlob`, `getImageData`, `readPixels`). It applies only to WebGL, WebGPU and GPU offscreen canvases, and it is deterministic on the seed. One pure function serves every reader, so two readers of the same bytes get the same result and no state is shared.
- The core declares the two inputs: `zoom.stealth.fpp.hw_seed` (from `render_noise_seed`, see [page-07](page-07-the-gpu-is-one-validated-persona.md)) and `zoom.stealth.canvas.edge_tolerance` (4; the engine refuses a launch without it and refuses a value outside 0..255).
- The exemptions for system, chrome and resource principals apply only to the automation's own canvases, such as screenshots. The principal of the canvas that holds the pixels decides, never the caller's.
- The projection touches only a pixel with alpha above zero that sits on an edge. It never changes alpha. A pixel is left alone when its 3x3 neighbourhood is a blend of two colours within the edge tolerance, so text, edges between two fills and two-stop gradients stay byte exact. The low bit of a colour channel is replaced by one bit of the key, the same bit on every channel written; a channel is written only if it differs from that channel in all eight neighbours. The key is the seed plus the sum of the neighbourhood, so it does not depend on the order of the neighbours or on how the channels are stored. The projection is idempotent.
- The core keeps `privacy.baselineFingerprintingProtection` on with only its canvas target, as retail ships it. The PNG `deBG` chunk therefore stays as in retail: its key is random per session in retail and in this product, and the pixels are untouched.

**Enforced by.** `tests/test_prefs.py::test_the_canvas_noise_spares_two_colour_blends_on_both_builds` fails when `zoom.stealth.canvas.edge_tolerance` is not declared as `4` on both platforms. `tests/test_cleartype_tuning.py::test_baseline_protection_is_on_with_only_its_canvas_target` fails when the baseline protection, which keeps the PNG `deBG` chunk as in retail, is off or has another target. `tests/test_prefs_surface.py::test_the_same_seed_produces_byte_identical_prefs` and `::test_the_emitted_hardware_seed_is_positive_for_every_seed` fail when the seed is not deterministic or is zero. `firefox_antidetect_patch: fingerprint/canvas/noise-projection/src/gfx/tests/gtest/TestStealthCanvasProjection.cpp` fails when the projection changes alpha, touches a blend of two colours or is not idempotent.

**Why.** Several readers of the browser read the same canvases. They must agree without sharing state. Text, sharp edges and gradients must not break, because a real machine differs from another in which blend a pixel gets, never by a third colour.

**Files.** `src/invisible_core/prefs.py` (`_apply_render_seed`, `zoom.stealth.canvas.edge_tolerance`, `privacy.baselineFingerprintingProtection`), `firefox_antidetect_patch: fingerprint/canvas/noise-projection/FEATURE.md`.

**Don't.**
- Derive the projection again in another file, or let the page choose the output.
- Change alpha, tie the key to the order of the neighbours or of the channels, or pass a tolerance outside 0..255.
