# page-08: WebGL extensions and the shader language are declared

**Rule.** The core declares the WebGL1 and WebGL2 extension lists (`zoom.stealth.webgl.extensions`, `zoom.stealth.webgl2.extensions`) and the shader language (`zoom.stealth.webgl.shader_output_language`, `essl`). The extension lists are in the order of Firefox's own extension enum, the only order retail can produce, and they name only extensions the engine knows. They are never empty by default.
- The engine decides the list once, in the WebGL host: at the end of `MakeLimits` the limits handed to the content process take the declared list. Every limit computed inside `MakeLimits` still uses what the GL serves. The content process has no list of its own: `getSupportedExtensions` and `IsSupported` read the limits.
- A declared extension the GL cannot serve is not created, and its entry points answer without an assertion.
- Rendering always compiles for the real driver. The declared language reaches only the translated string a page reads with `getTranslatedShaderSource`. The translator is the ANGLE one built into the engine.
- WebGL2 and accelerated ANGLE are never decided by the host's blocklist: the declaration says they are on.
- `MAX_VIEWS_OVR` is declared wherever `OVR_multiview2` is.

**Enforced by.** `tests/test_webgl_extensions_follow_the_engine.py::test_every_list_is_in_the_order_the_engine_returns_and_names_only_its_extensions` fails when a declared list has an unknown extension or is out of the engine's order. `::test_a_persona_of_the_measured_gpu_family_matches_the_official_build_exactly` fails when the lists of a measured GPU family differ from retail. `tests/test_webgl_lists_are_in_firefox_order.py::test_the_list_is_in_firefox_s_order` fails when a declared list, or the default list, is in another order. `tests/test_webgl_multiview_views_declared.py::test_a_persona_with_multiview_declares_its_views` fails when `OVR_multiview2` is declared without `MAX_VIEWS_OVR`. `tests/test_webgl_not_decided_by_host_blocklist.py::test_webgl_is_declared_ok_on_every_host` fails when WebGL2 or accelerated ANGLE depends on the host. `firefox_antidetect_patch: fingerprint/webgl/parameters/src/dom/canvas/gtest/TestStealthWebGLParams.cpp` fails when the engine's WebGL parameters do not follow the declaration.

**Why.** What a page reads must stay consistent with the declaration on every host. ANGLE never emits desktop GLSL, so a page that reads desktop GLSL from a browser whose renderer says ANGLE sees a contradiction inside one page.

**Files.** `src/invisible_core/prefs.py` (`zoom.stealth.webgl.shader_output_language`, the extension lists), `src/invisible_core/_webgl_personas.py`, `src/invisible_core/_fpforge/data/webgl_gpu_pool.json`, `firefox_antidetect_patch: fingerprint/webgl/parameters/FEATURE.md`, `firefox_antidetect_patch: fingerprint/webgl/shader-language/FEATURE.md`.

**Don't.**
- Serve an extension the host's GL does not support, or expose an extension that is not declared.
- Change the compile language for the driver, or show desktop GLSL to the page.
