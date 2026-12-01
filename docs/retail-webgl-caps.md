# Capturing what retail Firefox answers to WebGL

`.github/workflows/retail-webgl-caps.yml` records what the official retail Firefox answers to WebGL, for WebGL1 and
WebGL2, on a GitHub Windows runner (ANGLE on WARP, the Microsoft Basic Render Driver) and on an Ubuntu runner (Mesa
llvmpipe). It is a reference to test a caps model extracted from the binary against: every `getParameter` of the
context's constants, the supported extensions and the parameters each one defines (read after `getExtension`, with
`OVR_multiview2` `MAX_VIEWS_OVR`), the shader precisions, the context attributes and the unmasked vendor and renderer.
It captures no persona: the page is `captures/pages/webgl-caps-1.html`, and its read logic is the `glAll` probe of
`host-gate-2.html`.

## Trigger and jobs

The workflow runs when a pull request, or a push to `main`, changes `captures/WEBGL_CAPS_REQUEST.json`
(`{"firefox_version": "159.0", "round": 1}`; raising `round` runs it again). Four jobs:

| Job | What it does |
|---|---|
| `request` | validates the request file |
| `windows` (windows-2025) | fetches and verifies the win64 build, then three launches, each with a fresh profile: `a`, `gfxinfo`, `a2` |
| `linux` (ubuntu-24.04) | fetches and verifies the linux-x86_64 tarball, then under `xvfb-run` with `LIBGL_ALWAYS_SOFTWARE=1` two plain launches: `glx` (default) and `egl` (`MOZ_WEBGL_FORCE_EGL=1`) |
| `judge` | the one verdict over both artifacts |

The Linux archive ships `distribution/distribution.ini`; `policies.json` is refused always, and the ini is accepted
only when it is byte-identical to the member `firefox_build.py` recorded in `build.json` right after the verified
extraction (`distribution_ini`: sha256 and text, with the archive URL and sha256) and has no `[Preferences]` or
`[LocalizablePreferences]` section. One guard, `install_problems` in `scripts/retail/run_retail_capture.py`, serves
every capture launcher.

Each capture job uploads one artifact (90 days, also when a step is red): the raw JSON of each launch,
`launch-<name>.json` (how it ended, processes left), `build.json` (installer or tarball sha256, `BuildID`) and
`meta.json`. Every browser tree is ended and counted at the end of each launch and again at the end of the job.

## The three Windows launches

* `a`: the plain launch of [retail-runner-capture.md](retail-runner-capture.md): no preference, no automation.
  On the runner `getContext('webgl2')` is `null`: Firefox gates WebGL2 on the `FEATURE_WEBGL2` status of
  `nsIGfxInfo` (`gfxVars::AllowWebgl2()`), which the WARP adapter does not pass. The page records the
  `statusMessage` of the `webglcontextcreationerror` event of the canvas, attached before `getContext`.
* `gfxinfo`: the one launch with `-marionette` (and `MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1`, which Marionette needs to run
  chrome script). It reads from the chrome `getFeatureStatus` of `FEATURE_WEBGL` and `FEATURE_WEBGL2` with their
  failure ids, and the adapter vendor, device, driver version and description: why WebGL2 is refused.
* `a2`: a user.js that sets one preference, `webgl.force-enabled = true`. It skips the blocklist gate on WebGL2 and
  changes no capability, so WebGL2 exists and can be read. This is the only preference the capture accepts, and it is
  allowed here only: a persona capture sets nothing (a preference changes what the page reads), but this is a caps
  reference whose purpose is a context the gate refuses, and the judge proves the preference changed nothing.
  `scripts/retail/run_webgl_caps.py` takes `--pref webgl.force-enabled=true` and refuses any other name or value.

## What the judge checks

`scripts/retail/judge_webgl_caps.py` prints the WebGL2 answer of `a` with its `statusMessage`, the `gfxinfo` statuses
and failure ids, the adapter and the unmasked renderers, and is red when:

* a folder or a file of either artifact is missing, a launch ended without a result or left a process;
* WebGL1 of `a` differs from WebGL1 of `a2` (parameters, extensions and their parameters, precisions, attributes,
  unmasked renderer): the preference must change no capability;
* `a` has no WebGL1, or `a2` has no WebGL2;
* `gfxinfo.json` has no status for `FEATURE_WEBGL` or `FEATURE_WEBGL2`;
* a Linux launch has no WebGL1 or no WebGL2 context, or its unmasked renderer is not llvmpipe.

The tests are `tests/test_*webgl_caps*.py`; the workflow runs no test.
