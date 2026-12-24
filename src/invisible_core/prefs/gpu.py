"""The prefs of the GPU a page reads: the persona of the pool with its WebGL values, the blocklist outcomes of the real
device behind it, the multisampling and the compositing (page-07, page-08, core-15)."""
from __future__ import annotations

from typing import Any, Dict

from .._fpforge.declare import fixed, pref, pref_block
from .._webgl_personas import PERSONA_RECORD_KEYS, WEBGL_PERSONA_PREF, gfx_device_for, persona_for, webgl_persona_of
from ..constants import MSAA_SAMPLES


def _persona(renderer: str, vendor: str) -> Dict[str, Any]:
    """The persona of the pool that the profile drew, read back by its renderer and vendor."""
    persona = persona_for(renderer, vendor)
    if not persona:
        # The engine refuses to start on an empty pair (the declaration gate), so the cause is named here instead.
        raise ValueError("no validated GPU persona for renderer %r / vendor %r: a session always presents one from the "
                         "pool" % (renderer, vendor))
    return persona


def _persona_record(renderer: str, vendor: str) -> str:
    """The renderer, the vendor and the integer parameters, ONE pref: the engine reads the three in one take, and a
    change of the GPU while the session runs (the persona file) is one write."""
    return webgl_persona_of(_persona(renderer, vendor))


def _persona_prefs(renderer: str, vendor: str) -> Dict[str, Any]:
    """Every other WebGL value of the persona: the extension lists, the getParameter values and the shader precisions,
    so that the name a page reads (`_persona_record`) and the numbers beside it are one GPU, on every host. The engine
    takes the declared values and never asks the host."""
    out: Dict[str, Any] = {}
    for key, value in _persona(renderer, vendor)["prefs"].items():
        if key == "zoom.stealth.webgl2.enabled":
            out["webgl.enable-webgl2"] = bool(value)
        elif key not in PERSONA_RECORD_KEYS:
            out[key] = value
    return out


# Software compositing for every persona, declared by the core, the same on every machine (owner's decision
# 2026-11-15). The decision is the one official Firefox 159 takes on a Windows machine with no GPU, measured on GitHub
# windows-2022 (adapter Microsoft Hyper-V Video 0x000b): Direct3D11 compositing and WebRender are blocklisted with
# FEATURE_FAILURE_VM_VENDOR, and the GPU process stays up (WebGL needs it: gfxPlatform.cpp). Only the compositing
# features are replaced; WebGL, WebGPU, media and every other feature keep what the persona's real device declares.
# DIRECT3D_11_LAYERS is the feature behind the "D3D11_COMPOSITING" line of about:support; WEBRENDER_ANGLE_METAL is OK
# on that runner too, as every device declares it.
_VM_FAILURE = "FEATURE_FAILURE_VM_VENDOR"
_SOFTWARE_COMPOSITING_STATUS: Dict[str, str] = {
    "DIRECT3D_9_LAYERS": "4|" + _VM_FAILURE,
    "DIRECT3D_10_LAYERS": "4|" + _VM_FAILURE,
    "DIRECT3D_10_1_LAYERS": "4|" + _VM_FAILURE,
    "DIRECT3D_11_LAYERS": "4|" + _VM_FAILURE,
    "GPU_PROCESS": "1",
    "WEBRENDER": "4|" + _VM_FAILURE,
    "WEBRENDER_COMPOSITOR": "4|" + _VM_FAILURE,
    "WEBRENDER_SCISSORED_CACHE_CLEARS": "4|" + _VM_FAILURE,
    "WEBRENDER_OPTIMIZED_SHADERS": "4|" + _VM_FAILURE,
    "WEBRENDER_SHADER_CACHE": "4|" + _VM_FAILURE,
    "WEBRENDER_PARTIAL_PRESENT": "4|" + _VM_FAILURE,
    "WEBRENDER_DCOMP": "4|" + _VM_FAILURE,
    "WEBRENDER_ANGLE_METAL": "1",
    "D3D11_KEYED_MUTEX": "4|" + _VM_FAILURE,
    "DX_INTEROP2": "4|" + _VM_FAILURE,
    "CANVAS2D_ACCELERATION": "4|" + _VM_FAILURE,
    "ACCELERATED_CANVAS2D": "4|" + _VM_FAILURE,
}


def _declare_software_compositing(table: str) -> str:
    """The persona's feature table with ONLY the compositing features replaced by the decision official Firefox 159
    takes with no GPU. Order, names and every other entry are the device's own."""
    out = []
    for entry in table.split(","):
        name = entry.split("|", 1)[0]
        out.append("%s|%s" % (name, _SOFTWARE_COMPOSITING_STATUS[name])
                   if name in _SOFTWARE_COMPOSITING_STATUS else entry)
    return ",".join(out)


def _feature_status(renderer: str, label: str) -> str:
    """The blocklist outcome of every gfx feature, as official Firefox 159 gives it for the real device behind the
    persona's bucket (NAME|STATUS[|failureId]): the engine answers GetFeatureStatus from it on every host, before the
    gfx.blacklist.* prefs and both blocklists, so the host adapter decides nothing."""
    device = gfx_device_for(renderer, label)
    if not device:
        raise ValueError("the persona %r has no device %r to declare" % (renderer, label))
    return _declare_software_compositing(device["feature_status"])


NODES = (
    pref(WEBGL_PERSONA_PREF, ("gpu.renderer", "gpu.vendor"), _persona_record, live="gpu"),
    pref_block(("gpu.renderer", "gpu.vendor"), _persona_prefs, names=("webgl.", "zoom.stealth.webgl")),
    pref("zoom.stealth.gfx.feature_status", ("gpu.renderer", "gpu.device"), _feature_status),
    # Windows only: on Linux the compositor is already software (llvmpipe goes to software WebRender through
    # gfx.webrender.reject-software-driver, true on GTK), so no pref there.
    fixed("gfx.webrender.software", True, on="win32",  # STEALTH-HOOK declared software compositing: owner's decision 2026-11-15, same on every machine
          source="owner's decision 2026-11-15: software compositing on every machine"),
    fixed("gfx.webrender.software.d3d11", False, on="win32",  # STEALTH-HOOK declared software compositing: owner's decision 2026-11-15, no D3D11 compositor, same on every machine
          source="owner's decision 2026-11-15: no D3D11 compositor"),
    # MSAA: Firefox's default for ANGLE, the same on both builds, so gl.SAMPLES and the parameters hash it enters are
    # one for every session. The profile's `webgl.msaa_samples` is this constant too, and is not a pin.
    fixed("webgl.msaa-samples", MSAA_SAMPLES, source="constants.MSAA_SAMPLES"),
    fixed("webgl.msaa-force", MSAA_SAMPLES > 0, source="constants.MSAA_SAMPLES"),
    # The seed of the noise of the canvas, WebGL and audio readbacks (one of a calibrated clean list): one seed, so a
    # change of it moves the three together.
    pref("zoom.stealth.fpp.hw_seed", ("webgl.render_noise_seed",), live="canvas_noise_seed"),
)

_SHADER = "ANGLE on Windows emits ESSL, on every host (page-08)"
_CANVAS = "official Firefox 159 for Windows, measured 2026-11-01; the noise is on WebGL only (core-16)"
_WEBGPU = "a Windows Firefox exposes navigator.gpu; Firefox leaves it off on Linux (core-15)"

BASELINE = (
    # A host whose GL context is not GLES would emit desktop GLSL from the same translator, which ANGLE never does.
    fixed("zoom.stealth.webgl.shader_output_language", "essl", source=_SHADER),
    # Canvas 2D on the CPU: accelerated, the bytes follow the host's GPU. A pixel whose 3x3 neighbourhood is a blend of two
    # colours within `edge_tolerance` levels is left alone; the engine refuses a launch without it.
    fixed("gfx.canvas.accelerated", False, source=_CANVAS),
    fixed("zoom.stealth.canvas.substitute_pixels", True, source=_CANVAS),
    fixed("zoom.stealth.canvas.edge_tolerance", 4, source=_CANVAS),
    fixed("dom.webgpu.enabled", True, source=_WEBGPU),
    # The same default, one line down (StaticPrefList.yaml `dom.webgpu.service-workers.enabled`: true on XP_WIN, early
    # beta only elsewhere): a retail Windows service worker has `navigator.gpu`.
    fixed("dom.webgpu.service-workers.enabled", True, source=_WEBGPU),
)
