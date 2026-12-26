# docs

Read this first; open a decision only when your change touches it. Each decision says the rule, the test that fails
when the code breaks it, why, the files, and what not to do. Each rule and each Don't ends with its question, answered with a proof (file:line, command or run).

## Files

| File | What it holds |
|---|---|
| [releasing.md](releasing.md) | The rounds, the signed verdict and the promotion to PyPI |
| [retail-captures.md](retail-captures.md) | The format of a retail capture and the registry that every measured value of the core comes from |
| [retail-runner-capture.md](retail-runner-capture.md) | Capturing retail Firefox on a GitHub runner |
| `decisions/` | One file per rule, listed below |

## The core

| Id | Rule |
|---|---|
| [core-01](decisions/core-01-seal-is-the-one-source-of-engine-identity.md) | The seal is the one source of the engine's identity. |
| [core-02](decisions/core-02-identity-is-declared-by-the-core.md) | The core declares every identity value, the engine reads only the declaration. |
| [core-03](decisions/core-03-binary-verified-before-every-use.md) | The binary is downloaded from the seal and verified before every use. |
| [core-04](decisions/core-04-cache-is-keyed-by-the-seal.md) | The cache is keyed by the seal, and cleaning touches only the engine. |
| [core-05](decisions/core-05-core-stands-alone-with-an-exact-pin.md) | The core is a stand-alone package, and the exact pin has three verdicts. |
| [core-06](decisions/core-06-one-direct-launch-with-a-complete-environment.md) | One direct launch path, with a complete process environment. |
| [core-07](decisions/core-07-prefs-go-to-user-js-from-one-composition.md) | Prefs are written to user.js before the start, from one composition. |
| [core-08](decisions/core-08-product-and-session-baselines-are-declared-by-the-core.md) | The product baseline and the session baseline are declared by the core. |
| [core-09](decisions/core-09-juggler-protocol-over-a-pipe-generated-from-the-shipped-binary.md) | The Juggler protocol runs on a pipe and is generated from the shipped binary. |
| [core-10](decisions/core-10-the-browser-is-always-headed-on-a-hidden-surface.md) | The browser is always headed, on a hidden surface. |
| [core-11](decisions/core-11-one-proxy-endpoint-and-no-road-around-it.md) | One proxy endpoint per session, and no road around it. |
| [core-12](decisions/core-12-webrtc-the-core-declares-only-the-machine-network.md) | WebRTC, the core declares only the network of the machine. |
| [core-13](decisions/core-13-geo-zone-and-language-from-one-resolution-per-session.md) | Geo, time zone and language come from one resolution per session. |
| [core-14](decisions/core-14-screen-scale-and-touch-are-declared-by-the-persona.md) | Screen, scale and DPR are declared by the persona, with coherent touch. |
| [core-15](decisions/core-15-gpu-webgl-webgpu-and-codecs-from-retail-windows.md) | GPU, WebGL, WebGPU and codecs are declared from the retail Windows 11 browser. |
| [core-16](decisions/core-16-canvas-on-the-cpu-noise-on-webgl-and-declared-text.md) | Canvas 2D on the CPU, noise on WebGL only, fonts and text declared. |
| [core-17](decisions/core-17-keyboard-click-and-drag-persona-and-path-from-the-seed.md) | Keyboard, click and drag come from a persona and a path generated from the seed. |
| [core-18](decisions/core-18-input-goes-through-the-engine-and-the-bundle-leaves-the-page-alone.md) | Input and mutations go through the engine, and the bundle leaves the page alone. |
| [core-19](decisions/core-19-names-resolved-by-doh-through-the-proxy.md) | Behind a proxy, names are resolved by the DoH of Firefox through the proxy. |
| [core-20](decisions/core-20-a-difference-from-retail-cites-its-stock-test.md) | A written gap with retail or stock needs the test that compares it. |
| [core-21](decisions/core-21-one-seed-one-draw-one-pick.md) | One kind of seed, read by one draw, with one pick. |
| [core-22](decisions/core-22-every-table-is-written-by-its-script-from-a-pinned-source.md) | Every table of the generator is what its script writes from a pinned source. |
| [core-23](decisions/core-23-no-seed-gives-a-value-no-real-machine-has.md) | No seed gives a value that no real machine has. |
| [core-24](decisions/core-24-the-generator-is-layers-and-a-generation-changes-nothing.md) | The generator is layers, an import goes down only, and a generation changes nothing. |

## What a page reads

Values the core declares and the engine reads. The engine side of each one is in
[firefox_antidetect_patch](https://github.com/oss-invisible/firefox_antidetect_patch), in the folder each decision names.

| Id | Rule |
|---|---|
| [page-01](decisions/page-01-engine-version-comes-from-the-seal.md) | The engine is a retail release and its version comes from the seal. |
| [page-02](decisions/page-02-the-core-declares-the-engine-obeys.md) | The core declares finite-domain values, the engine obeys. |
| [page-03](decisions/page-03-canvas-2d-is-as-drawn.md) | Canvas 2D and its text are read as drawn, with no noise. |
| [page-04](decisions/page-04-webgl-noise-in-the-shaders.md) | The WebGL noise is in the shaders; reading a canvas changes nothing. |
| [page-05](decisions/page-05-text-is-directwrite-default-mode.md) | Text is DirectWrite of Windows 11, in DEFAULT mode. |
| [page-06](decisions/page-06-fonts-come-only-from-the-bundle.md) | Fonts come only from the bundle, always on. |
| [page-07](decisions/page-07-the-gpu-is-one-validated-persona.md) | The GPU is one validated persona. |
| [page-08](decisions/page-08-webgl-extensions-and-shader-language-are-declared.md) | WebGL extensions and the shader language are declared. |
| [page-09](decisions/page-09-window-and-screen-are-declared-at-one-scale.md) | Window and screen are declared, from the scale Windows names and the one a page lives. |
| [page-10](decisions/page-10-navigator-hardware-and-theme-come-from-the-persona.md) | Navigator, hardware and theme come from the persona. |
| [page-11](decisions/page-11-voices-codecs-branding-and-audio-come-from-the-profile.md) | Voices, codecs, branding and audio come from the profile. |
| [page-12](decisions/page-12-timezone-and-language-follow-the-exit.md) | Timezone and language follow the exit, network calls follow retail. |
| [page-13](decisions/page-13-pointer-motion-takes-its-shape-from-the-seed.md) | Pointer motion takes its shape from the seed, humanize is on by default. |
| [page-14](decisions/page-14-no-test-surface-in-the-page-world.md) | No test surface in the page world, the Playwright API unchanged. |
| [page-15](decisions/page-15-the-network-of-the-machine-is-declared-by-the-core.md) | The network of the machine is declared by the core. |
