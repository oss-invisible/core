"""The GPU personas a Windows Firefox presents, and the real devices behind them.

A persona is the renderer and vendor pair a page reads, with what comes with it: the getParameter values and the
shader precisions of `data/machine/webgl_gpu_pool.json`, and the extension lists of `data/retail/webgl_extensions.json`.
Which persona and which device a seed has is drawn with the rest of the profile (`_fpforge/profile.py`); this module
reads them back for the prefs. A renderer ends ", D3D11)", the full ANGLE
wire format, or Firefox's SanitizeRenderer answers "Generic Renderer".
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from .data import RETAIL, read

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


#: The pref that carries the GPU a page reads: ONE pref in place of the three (renderer, vendor, int_params) the persona's record holds, so the
#: engine takes the three in one read and a worker never reads a renderer of one GPU beside the parameters of another. Three lines separated by
#: ``\n``, each key once and in this order: ``renderer=<text>``, ``vendor=<text>``, ``int_params=ENUM|value,ENUM|value,...``.
WEBGL_PERSONA_PREF = "zoom.stealth.webgl.persona"
#: The graphics features of the device, one ``NAME|STATUS[|FAILURE]`` row each, comma separated.
GFX_FEATURE_STATUS_PREF = "zoom.stealth.gfx.feature_status"
_RENDERER_KEY, _VENDOR_KEY, _INT_PARAMS_KEY = ("zoom.stealth.webgl.renderer", "zoom.stealth.webgl.vendor",
                                               "zoom.stealth.webgl.int_params")
#: The three keys of the persona's record (the pool file's own names) that the pref stands for: the record keeps them, the prefs never do.
PERSONA_RECORD_KEYS = (_RENDERER_KEY, _VENDOR_KEY, _INT_PARAMS_KEY)
_PERSONA_LINES = ("renderer", "vendor", "int_params")


def compose_webgl_persona(renderer: str, vendor: str, int_params: str) -> str:
    """The value of ``WEBGL_PERSONA_PREF`` for a GPU. A ValueError for a value the engine would refuse: a line break or a missing value."""
    for name, value in zip(_PERSONA_LINES, (renderer, vendor, int_params)):
        if not isinstance(value, str) or not value or "\n" in value or "\r" in value:
            raise ValueError("the GPU's %s must be one non-empty line, got %r" % (name, value))
    return "renderer=%s\nvendor=%s\nint_params=%s" % (renderer, vendor, int_params)


def parse_webgl_persona(text: str) -> Dict[str, str]:
    """``{renderer, vendor, int_params}`` of a ``WEBGL_PERSONA_PREF`` value; a ValueError for any other shape (the order, the keys and their
    number are the format)."""
    lines = text.split("\n") if isinstance(text, str) else []
    keys = [line.partition("=")[0] for line in lines]
    if keys != list(_PERSONA_LINES) or not all(line.partition("=")[2] for line in lines):
        raise ValueError("the GPU pref must be the lines renderer=, vendor= and int_params=, each once, in that order, got %r" % (text,))
    return {key: line.partition("=")[2] for key, line in zip(keys, lines)}


def webgl_persona_of(persona: Dict) -> str:
    """The pref for a persona of the pool (its record's three prefs)."""
    return compose_webgl_persona(persona["prefs"][_RENDERER_KEY], persona["prefs"][_VENDOR_KEY], persona["prefs"][_INT_PARAMS_KEY])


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



#: What the personas and their devices are answered from, read once when the module is born: a translation of one profile
#: asked for these three files five times. Frozen by `read`, so no caller can change what the next one gets.
_EXTENSIONS = read("webgl_extensions", RETAIL)
_WINDOWS_POOL = read("webgl_gpu_pool")["win"]
_GFX = read("win_gfx_devices")


def _gpu_pool() -> List[Dict]:
    """The Windows personas of the pool (a session always claims Windows), one for each persona of gpu_personas.json,
    a new list on every call: {key, renderer, vendor, prefs}, the prefs being the
    zoom.stealth.webgl.* values the persona declares."""
    pool: List[Dict] = []
    for e in _WINDOWS_POOL:
        prefs = _with_retail_extensions(e["prefs"], _EXTENSIONS)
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
# device: `data/machine/win_gfx_devices.json`, measured on the retail build with
# Mozilla's MOZ_GFX_SPOOF_* variables (coord/gfxinfo). The engine answers
# GetFeatureStatus from them on every host, so the host adapter decides nothing.
def _gfx_devices() -> Dict[str, List[Dict]]:
    """{renderer: its devices}."""
    devices: Dict[str, List[Dict]] = _GFX["by_renderer"]
    return devices


def feature_status_read_by(declaration: str, major: int) -> str:
    """`zoom.stealth.gfx.feature_status` in the words of an engine of Firefox `major`: the engine refuses a row of a feature it does not have,
    and the whole launch with it, so the row of a feature that entered later (`_meta.features_since`) is left out. The others are unchanged."""
    since: Dict[str, int] = _GFX["_meta"]["features_since"]
    return ",".join(row for row in declaration.split(",") if since.get(row.split("|", 1)[0], major) <= major)


def say_the_features_as_the_engine_reads_them(prefs: Dict[str, Any], engine: "Optional[str | os.PathLike[str]]") -> None:
    """The graphics features are declared by name, and an engine does not start on a name it does not have (`stealth: ... unknown or retired
    feature`): an engine older than this package's (a caller's own `binary_path`, the one left in a cache) is told the features it has. The
    version is the engine's `application.ini`; one that cannot be read leaves the declaration as composed."""
    declared = prefs.get(GFX_FEATURE_STATUS_PREF)
    if engine is None or not declared:
        return
    from .juggler._profile import read_version
    major = int(read_version(str(engine)).split(".")[0])
    if major:
        prefs[GFX_FEATURE_STATUS_PREF] = feature_status_read_by(declared, major)


def gfx_device_for(renderer: str, label: str) -> Optional[Dict]:
    """The device a Profile declares - a READ of `Profile.gpu.device`, like `persona_for`."""
    devices = _gfx_devices()
    if renderer not in devices:
        return None
    for d in devices[renderer]:
        if d["label"] == label:
            return d
    return None
