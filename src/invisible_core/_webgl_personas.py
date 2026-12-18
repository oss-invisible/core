"""The GPU personas a Windows Firefox presents, and the real devices behind them.

A persona is the renderer and vendor pair a page reads, with what comes with it: the getParameter values and the
shader precisions of `_fpforge/data/webgl_gpu_pool.json`, and the extension lists of `data/retail/webgl_extensions.json`.
Which persona and which device a seed has is drawn with the rest of the profile (`_fpforge/profile.py`); this module
reads them back for the prefs, and gives the class a persona is drawn for. A renderer ends ", D3D11)", the full ANGLE
wire format, or Firefox's SanitizeRenderer answers "Generic Renderer".
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from . import _retail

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
_POOL_PATH = Path(__file__).parent / "_fpforge" / "data" / "webgl_gpu_pool.json"


def classify_gpu(gpu_value: Dict[str, str]) -> str:
    """The class of a persona, one of six, from its renderer: the class the screen, the audio and the browsing
    history are drawn for. Every table conditioned on it has a row for each class (`_fields.check_tables`)."""
    r = gpu_value.get("renderer", "")

    if re.search(r"Intel.*HD Graphics (3000|4000|2500)", r):
        return "integrated_old"
    # Discrete Intel Arc DESKTOP/dGPU cards (A-series / B-series, e.g. A750,
    # A770, B580) are discrete GPUs (~RTX 3060 tier for A7xx), NOT the
    # integrated "Arc 130T/140T/Graphics" iGPUs in Core Ultra chips. Route the
    # discrete SKUs to a coherent discrete-GPU class so the conditioned bundle
    # (cores, screen, storage) matches a real discrete-GPU machine; A3xx are
    # entry discrete -> low_end, A5xx/A7xx/Bxxx -> mid_range. Bare "Arc 1x0(T/V)"
    # integrated names do NOT match and fall through to integrated_modern below.
    m = re.search(r"Intel.*\bArc(?:\(TM\))?\s+([AB])(\d)\d\d\b", r)
    if m:
        return "low_end" if m.group(2) == "3" else "mid_range"
    if re.search(
        r"Intel.*(HD Graphics (4[56]|5\d\d|6\d\d)|UHD Graphics|Graphics Family|Iris|Arc)",
        r,
    ):
        return "integrated_modern"
    if re.search(
        r"AMD.*(Radeon(\(TM\))? (Graphics|6\d\dM|7\d\dM|8\d\dM)|Vega [0-9]|"
        r"Renoir|Rembrandt|TM Graphics)",
        r, re.IGNORECASE,
    ):
        return "integrated_modern"

    # NVIDIA: Firefox SanitizeRenderer.cpp collapses every GeForce into one of
    # 3 vintage buckets (8800 GTX / GTX 480 / GTX 980). The renderer string
    # exposed to JS is therefore vintage; pairing it with modern cores/screen
    # creates an internal mismatch that the studied system's tampering_ml flags. We pick
    # `low_end` for all 3 buckets so cores stay 4-12 and screen 1080-1440p,
    # consistent with what a real user with each of those (vintage) cards
    # would have. Workstation overrides keep their high-tier classification.
    if re.search(
        r"(GeForce (8\d\d\d?|9\d\d\d?|GTX 980|GTX 480|GT 1030|GT 710|GT 730|"
        r"GT 220|GT 240|210|310)|Quadro K\d|Radeon HD [1234]\d\d\d)", r,
    ):
        return "low_end"

    # NVIDIA discrete (any other GeForce - should be rare after the pool was
    # collapsed to the 3 sanitize buckets, but kept as a safety net).
    m = re.search(r"GeForce\s+(?:GTX\s+|RTX\s+)?(\d{3,4})", r)
    if m:
        if "Quadro" in r or "Workstation" in r:
            return "workstation"
        # Anything that survives the sanitize collapse stays low_end to avoid
        # the modern-cores/vintage-renderer pairing.
        return "low_end"

    # AMD discrete
    m = re.search(r"Radeon[^0-9]*(\d{3,4})", r)
    if m:
        n = int(m.group(1))
        if "FirePro" in r or "Radeon Pro" in r:
            return "workstation"
        if n >= 5700:
            return "high_end"
        if 5500 <= n <= 5600 or 580 <= n <= 590:
            return "mid_range"
        return "low_end"

    # Fallback
    return "mid_range"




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
    """The Windows personas of the pool (a session always claims Windows), read from the file on every call: {key,
    renderer, vendor, gpu_class, prefs}, the prefs being the zoom.stealth.webgl.* values the persona declares."""
    raw = json.loads(_POOL_PATH.read_text(encoding="utf-8"))
    lists = _retail.table("webgl_extensions")
    pool: List[Dict] = []
    for e in raw.get("win", []):
        prefs = _with_retail_extensions(e["prefs"], lists)
        renderer = prefs["zoom.stealth.webgl.renderer"]
        vendor = prefs["zoom.stealth.webgl.vendor"]
        pool.append({"key": e.get("renderer_out", renderer)[:48], "renderer": renderer, "vendor": vendor,
                     "gpu_class": classify_gpu({"renderer": renderer, "vendor": vendor}), "prefs": prefs})
    return pool


def persona_for(renderer: str, vendor: str) -> Optional[Dict]:
    """The persona of a Profile's GPU, read back by its renderer and vendor: the profile drew it, and the prefs read
    it. Entries of the pool that share a renderer and a vendor carry the same prefs, so the first one is the persona."""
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
_DEVICES_PATH = _POOL_PATH.with_name("win_gfx_devices.json")


def _gfx_devices() -> Dict[str, List[Dict]]:
    return json.loads(_DEVICES_PATH.read_text(encoding="utf-8"))["by_renderer"]


def gfx_device_for(renderer: str, label: str) -> Optional[Dict]:
    """The device a Profile declares - a READ of `Profile.gpu.device`, like `persona_for`."""
    for d in _gfx_devices().get(renderer, []):
        if d["label"] == label:
            return d
    return None
