"""The declared media tables are retail Windows's on every persona, for the card the persona declares.

HEVC is "no" on every persona, as on a retail Windows without the HEVC Video Extensions: the engine has no HEVC decoder
of its own, so a persona never declares what only some hosts could play.

Retail Windows answers the same for every other codec on every persona but one: AV1 is decoded by the video block of the
device, and a card without an AV1 decoder (the makers' matrices, data/machine/video_decode.json) decodes it in
software. Its decode_support says "sw" and its AV1 rows of decodingInfo are not power efficient, so the page reads
what `gpu.device` can do. Every other persona keeps retail Windows's answer.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import invisible_core
from invisible_core.prefs import compose
from invisible_core.prefs.media import NODES, _WIN_DECODING_INFO

pytestmark = pytest.mark.unit

MACHINE = Path(invisible_core.__file__).parent / "data" / "machine"
POOL = MACHINE / "webgl_gpu_pool.json"
#: The devices whose maker's matrix gives no AV1 decoder (NVIDIA NVDEC matrix: GeForce 900 and GTX 16; Intel
#: media-driver: Kaby Lake, Coffee Lake and Ice Lake; AMD: Polaris and Renoir).
NO_AV1 = {"gtx980_58278", "gtx1650_62101", "uhd620_2145", "uhd630_2145", "icl_2145", "rx580_21925", "renoir_21925"}
AV1_INFO = ("video/mp4|av01|", "video/webm|av01|")


def tables(renderer, device="rtx3060_62101", av1=True):
    codec = SimpleNamespace(av1_enabled=av1, webm_encoder_enabled=True,
                            mediasource_webm=True, mediasource_mp4=True)
    codecs = [n for n in NODES if all(p.startswith(("codec.", "gpu.")) for p in n.parents)]
    prefs = compose(codecs, SimpleNamespace(codec=codec, gpu=SimpleNamespace(renderer=renderer, device=device)))
    support = dict(l.split("|", 1) for l in prefs["zoom.stealth.media.decode_support"].split(chr(10)))
    return support, prefs["zoom.stealth.media.decoding_info"]


def windows_renderers():
    pool = json.loads(POOL.read_text(encoding="utf-8"))
    return sorted({e["prefs"]["zoom.stealth.webgl.renderer"] for e in pool["win"]})


def persona_devices():
    by_renderer = json.loads((MACHINE / "win_gfx_devices.json").read_text(encoding="utf-8"))["by_renderer"]
    return [(r, d["label"]) for r in windows_renderers() for d in by_renderer[r]]


def test_the_devices_without_av1_are_of_the_pool():
    assert NO_AV1 < {label for _, label in persona_devices()}


@pytest.mark.parametrize("renderer, device", persona_devices())
def test_av1_is_what_the_declared_card_decodes(renderer, device):
    support, info = tables(renderer, device)
    for mime in ("video/avc", "video/vp8", "video/vp9"):
        assert support[mime] == "swhw", (device, mime)
    rows = info.split(chr(10))
    retail = _WIN_DECODING_INFO.split(chr(10))
    if device in NO_AV1:
        assert support["video/av1"] == "sw", device
        assert rows == [r[:-3] + "110" if r.startswith(AV1_INFO) else r for r in retail], device
    else:
        assert support["video/av1"] == "swhw", device
        assert rows == retail, device


@pytest.mark.parametrize("renderer, device", persona_devices())
def test_hevc_is_no_on_every_persona(renderer, device):
    """The engine decodes HEVC with what the host happens to have, so no persona declares it: a "yes" was a codec a
    page was told of and could not play on a host without it."""
    support, info = tables(renderer, device)
    assert support["video/hevc"] == "no", device
    assert {"video/mp4|hev1|000", "video/mp4|hvc1|000"} <= set(info.split(chr(10))), device


@pytest.mark.parametrize("device", ["rtx3060_62101", "gtx980_58278"])
def test_av1_off_is_no(device):
    support, _ = tables("ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0, D3D11)", device, av1=False)
    assert support["video/av1"] == "no"
