"""The GPU personas a Windows Firefox presents, and the real devices behind them.

A persona is the renderer and vendor pair a page reads, with what comes with it: the getParameter values and the
shader precisions of `_fpforge/data/webgl_gpu_pool.json`, and the extension lists of `data/retail/webgl_extensions.json`.
Which persona and which device a seed has is drawn with the rest of the profile (`_fpforge/profile.py`); this module
reads them back for the prefs. A renderer ends ", D3D11)", the full ANGLE
wire format, or Firefox's SanitizeRenderer answers "Generic Renderer".
"""
from __future__ import annotations

from typing import Dict, List, Optional

from . import _retail
from ._fpforge.tables import read

# Vendor-independent ext lists (native order, Arc host capture). Identical for every persona
# because the set+order is fixed by Firefox+ANGLE on D3D11 FL11_0, not by the GPU vendor.
_EXT1 = (
    "ANGLE_instanced_arrays,EXT_blend_minmax,EXT_color_buffer_half_float,EXT_float_blend,"
    "EXT_frag_depth,EXT_shader_texture_lod,EXT_sRGB,EXT_texture_compression_bptc,"
    "EXT_texture_compression_rgtc,EXT_texture_filter_anisotropic,OES_element_index_uint,"
    "OES_fbo_render_mipmap,OES_standard_derivatives,OES_texture_float,OES_texture_float_linear,"
    "OES_texture_half_float,OES_texture_half_float_linear,OES_vertex_array_object,"
    "WEBGL_color_buffer_float,WEBGL_compressed_texture_s3tc,WEBGL_compressed_texture_s3tc_srgb,"
    "WEBGL_debug_renderer_info,WEBGL_debug_shaders,WEBGL_depth_texture,WEBGL_draw_buffers,"
    "WEBGL_lose_context,WEBGL_provoking_vertex"
)
_EXT2 = (
    "EXT_color_buffer_float,EXT_float_blend,EXT_texture_compression_bptc,"
    "EXT_texture_compression_rgtc,EXT_texture_filter_anisotropic,OES_draw_buffers_indexed,"
    "OES_texture_float_linear,OVR_multiview2,WEBGL_compressed_texture_s3tc,"
    "WEBGL_compressed_texture_s3tc_srgb,WEBGL_debug_renderer_info,WEBGL_debug_shaders,"
    "WEBGL_lose_context,WEBGL_provoking_vertex"
)


_ENABLED = True


def _with_retail_extensions(prefs: Dict, lists: Dict) -> Dict:
    """The persona's prefs with the two extension lists the retail captures give (R23 of
    captures/pinned.json, `data/retail/webgl_extensions.json`), put where the pool file used
    to carry them, after the vendor. The file holds no list: one pair serves every Windows persona."""
    if "zoom.stealth.webgl.extensions" in prefs or "zoom.stealth.webgl2.extensions" in prefs:
        raise ValueError("the pool file carries an extension list: it belongs to data/retail/webgl_extensions.json")
    out: Dict = {}
    for key, value in prefs.items():
        out[key] = value
        if key == "zoom.stealth.webgl.vendor":
            out["zoom.stealth.webgl.extensions"] = ",".join(lists["webgl1"])
            out["zoom.stealth.webgl2.extensions"] = ",".join(lists["webgl2"])
    return out



def _gpu_pool() -> List[Dict]:
    """The Windows personas of the pool (a session always claims Windows), one for each persona of gpu_personas.json,
    read from the file on every call: {key, renderer, vendor, prefs}, the prefs being the
    zoom.stealth.webgl.* values the persona declares."""
    lists = _retail.table("webgl_extensions")
    pool: List[Dict] = []
    for e in read("webgl_gpu_pool")["win"]:
        prefs = _with_retail_extensions(e["prefs"], lists)
        renderer = prefs["zoom.stealth.webgl.renderer"]
        vendor = prefs["zoom.stealth.webgl.vendor"]
        pool.append({"key": e["renderer_out"][:48], "renderer": renderer, "vendor": vendor,
                     "prefs": prefs})
    return pool


def persona_for(renderer: str, vendor: str) -> Optional[Dict]:
    """The persona of a Profile's GPU, read back by its renderer and vendor: the profile drew it, and the prefs read
    it."""
    if not _ENABLED:
        return None
    for p in _gpu_pool():
        if p["renderer"] == renderer and p["vendor"] == vendor:
            return p
    return None


# ── The real device behind the persona (2026-11-01) ──────────────────────────
# A pool renderer is a SanitizeRenderer bucket ("GeForce GTX 980" stands for every
# GeForce from the 900 series up), but the gfx blocklist decides per real device and
# driver, and inside three buckets the outcomes differ (video decoder reuse, zero-copy
# decode, hardware encode, native GL WebGL). So a persona also declares one real
# device of its bucket, and the blocklist outcomes official Firefox 159 gives that
# device: `_fpforge/data/win_gfx_devices.json`, measured on the retail build with
# Mozilla's MOZ_GFX_SPOOF_* variables (coord/gfxinfo). The engine answers
# GetFeatureStatus from them on every host, so the host adapter decides nothing.
def _gfx_devices() -> Dict[str, List[Dict]]:
    """{renderer: its devices}, read from the file on every call."""
    devices: Dict[str, List[Dict]] = read("win_gfx_devices")["by_renderer"]
    return devices


def gfx_device_for(renderer: str, label: str) -> Optional[Dict]:
    """The device a Profile declares - a READ of `Profile.gpu.device`, like `persona_for`."""
    devices = _gfx_devices()
    if renderer not in devices:
        return None
    for d in devices[renderer]:
        if d["label"] == label:
            return d
    return None
