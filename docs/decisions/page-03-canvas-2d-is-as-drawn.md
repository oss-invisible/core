# page-03: canvas 2D and its text are read as drawn, with no noise

**Rule.** A 2D canvas, on the page or offscreen, is drawn on the CPU and reads back the bytes that were drawn. The core declares `gfx.canvas.accelerated` as `False` on every host. *Question:* Is a 2D canvas drawn on the CPU and read back byte for byte, with `gfx.canvas.accelerated` declared `False` by the core for every host (file:line, test)?
- No noise, no projection and no hook on `getImageData`, `toDataURL`, `toBlob`, `drawImage`, `createPattern` or `createImageBitmap`. *Question:* Is there no noise, projection or hook on `getImageData`, `toDataURL`, `toBlob`, `drawImage`, `createPattern` or `createImageBitmap` (grep result, test)?
- Canvas text gets no per-session ClearType or gamma offset and no jitter per glyph or per run. Where real machines differ on a 2D canvas, they differ in how they draw (display scale, ClearType tuning, fonts), and those are declared by the profile. *Question:* Is canvas text free of any ClearType or gamma offset and glyph or run jitter, with real differences declared by the profile (grep result, test)?
- A `bitmaprenderer` canvas used as a source stays as drawn. `measureText` stays consistent on a whole string and on the same string split in pieces. *Question:* Does a `bitmaprenderer` source stay as drawn, and does `measureText` agree on a whole string and on its pieces (test)?

**Enforced by.** `tests/test_canvas_2d_on_the_cpu.py::test_canvas_is_not_accelerated_on_any_host` fails when `gfx.canvas.accelerated` is not `False` on any platform or display mode. `tests/test_canvas_2d_on_the_cpu.py::test_declared_once_not_in_a_platform_table` fails when the pref is declared in a platform table. `firefox_antidetect_patch: fingerprint/canvas/noise-projection/src/gfx/tests/gtest/TestStealthCanvasProjection.cpp` fails when the projection reaches a 2D canvas.

**Why.** On a real Firefox the 2D canvas does not change between two reads, so any noise on it is a visible difference. A public test draws random 1x1 pixels and reads them back. Accelerated 2D drawing follows the host's GPU, so the declaration cannot be left to the host. A per-run text offset would break `measureText` on split strings.

**Files.** `src/invisible_core/prefs.py` (`gfx.canvas.accelerated`), `firefox_antidetect_patch: fingerprint/canvas/as-drawn/FEATURE.md`, `firefox_antidetect_patch: fingerprint/canvas/noise-projection/FEATURE.md`, `firefox_antidetect_patch: fingerprint/canvas/text-metrics/FEATURE.md`, `firefox_antidetect_patch: fingerprint/fonts/metrics/FEATURE.md`.

**Don't.**
- Add noise, colour thresholds or acceleration to the 2D canvas. *Question:* Is noise, a colour threshold or acceleration added to the 2D canvas (grep result)?
- Add noise to text, or a per-run offset. *Question:* Is noise or a per-run offset added to text (grep result)?
- Declare `gfx.canvas.accelerated` in a platform table: it is declared once, for every host. *Question:* Is `gfx.canvas.accelerated` declared in a platform table instead of once for every host (grep result)?
