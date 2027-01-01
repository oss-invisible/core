"""The prefs of the audio output, the media devices, the codecs and the WebGPU adapter (core-15, page-11).

Every value is retail Windows Firefox's, declared: the host's decoders, audio stack and adapter are not asked. AV1
hardware decoding is the declared card's own (data/machine/video_decode.json, from the makers' matrices).
"""
from __future__ import annotations

from .._fpforge.declare import fixed, pref
from ..data import RETAIL as _RETAIL, read as _read_data

_CARD_DECODES_AV1 = _read_data("video_decode")["av1"]

# Retail Windows 159 decodes these in software and hardware (AAC in software); AV1 is the card's; NEWLINE-separated, because a comma is
# inside the value of a multi-codec type.
# HEVC is "no", retail Windows without the HEVC Video Extensions: the engine has no HEVC decoder of its own, so what a
# host could decode is not declared. 51.1% of the Windows Firefox of the release channel answer no (GLAM,
# media_playback_device_hardware_decoder_support{hevc} "never", Firefox 162, read on 2026-12-26).
_WIN_DECODE_SUPPORT = chr(10).join([
    "video/avc|swhw",
    "video/hevc|no",
    "video/vp8|swhw",
    "video/vp9|swhw",
    "audio/mp4a-latm|sw",
])

# What retail Windows 159 ENCODES for WebRTC, software only for all four video codecs (data/retail/media_encode.json,
# written by scripts/retail/gen_tables.py). The engine refuses to start when this is empty.
_WIN_ENCODE_SUPPORT = chr(10).join(_read_data("media_encode", _RETAIL)["encode_support"])

# mediaCapabilities.decodingInfo, three digits per line: supported, smooth, powerEfficient. Keyed by container plus
# codec family, because powerEfficient is not a property of the track's mime type; measured on retail run HEADED
# (headless answers false for avc1, av01 and vp09).
_WIN_DECODING_INFO = chr(10).join([
    "video/mp4|avc1|111",
    "video/mp4|avc3|111",
    "video/mp4|hev1|000",
    "video/mp4|hvc1|000",
    "video/mp4|av01|111",
    "video/mp4|vp09|111",
    "video/webm|av01|111",
    "video/webm|vp09|111",
    "video/webm|vp8|110",
    "video/webm|vp9|110",
])

# The WebGPU adapter: retail Firefox 159 gave the same features and limits for an RTX 5080, an Intel iGPU and WARP, so
# they are constants of its D3D12 backend (data/retail/webgpu.json, written by scripts/retail/gen_tables.py).
_WEBGPU = _read_data("webgpu", _RETAIL)
_WIN_WEBGPU_FEATURES = chr(10).join(_WEBGPU["features"])
_WIN_WEBGPU_LIMITS = chr(10).join(f"{name}={value}" for name, value in _WEBGPU["limits"])


def _decode_support(av1_enabled: bool, device: str) -> str:
    """AV1 follows media.av1.enabled: off, every one of retail's decoders declines it, so it is "no". On, it is "sw"
    on a card with no AV1 decoder, which retail decodes in software."""
    av1 = "no" if not av1_enabled else "swhw" if _CARD_DECODES_AV1[device] else "sw"
    return chr(10).join([_WIN_DECODE_SUPPORT, "video/av1|" + av1])


def _decoding_info(device: str) -> str:
    """On a card with no AV1 decoder the AV1 rows are not power efficient: retail answers powerEfficient with the
    hardware decoder (MediaCapabilities::CreateVideoDecodingInfo), which the card does not have."""
    if _CARD_DECODES_AV1[device]:
        return _WIN_DECODING_INFO
    return chr(10).join(row[:-3] + "110" if row.split("|")[1] == "av01" else row
                        for row in _WIN_DECODING_INFO.split(chr(10)))


NODES = (
    pref("media.cubeb.force_sample_rate", ("audio.sample_rate",)),
    pref("zoom.stealth.audio.output_latency_ms", ("audio.output_latency_ms",)),
    pref("zoom.stealth.audio.start_delay_min_ms", ("audio.start_delay_min_ms",)),
    pref("zoom.stealth.audio.start_delay_max_ms", ("audio.start_delay_max_ms",)),
    pref("zoom.stealth.audio.max_channel_count", ("audio.max_channel_count",)),

    # While a context has a proxy of its own the engine answers SpeechRecognition.available() itself, after the time of
    # a request to Mozilla's model hub: the first call of a browser, then a list each later call takes one of at random.
    pref("zoom.stealth.speech.available_first_ms", ("hardware.speech_available_first_ms",)),
    pref("zoom.stealth.speech.available_ms", ("hardware.speech_available_ms",), lambda times: ",".join(map(str, times))),

    pref("media.navigator.streams.fake", ("hardware.fake_media_devices",), bool),
    # With the fake devices the enumeration is declared: the engine takes this long on the first one and does not ask
    # the host's audio stack for its speakers. 0, stock Firefox, when the devices are real.
    pref("zoom.stealth.media.enumeration_ms", ("hardware.media_enumeration_ms", "hardware.fake_media_devices"),
         lambda ms, fake: int(ms) if fake else 0, live="media_devices_delay_ms"),

    fixed("media.eme.enabled", True, source="StaticPrefList: true on Windows, false on Linux"),
    pref("media.av1.enabled", ("codec.av1_enabled",)),
    pref("media.encoder.webm.enabled", ("codec.webm_encoder_enabled",)),
    pref("media.webm.enabled", ("codec.mediasource_webm",)),
    pref("media.mp4.enabled", ("codec.mediasource_mp4",)),
    # The declared answers, consulted by the engine before any decoder is asked.
    pref("zoom.stealth.media.decode_support", ("codec.av1_enabled", "gpu.device"), _decode_support),
    fixed("zoom.stealth.media.encode_support", _WIN_ENCODE_SUPPORT, source="data/retail/media_encode.json"),
    pref("zoom.stealth.media.decoding_info", ("gpu.device",), _decoding_info),
    # GTK builds drop the hardware bit of VP8 after the declared answer unless this is on; Windows has no such step.
    fixed("media.navigator.mediadatadecoder_vp8_hardware_enabled", True,
          source="MediaDataCodec.cpp, AdjustWebrtcDecodeSupportVP8"),

    fixed("zoom.stealth.webgpu.adapter", "d3d12", source="every persona has Direct3D 12"),
    fixed("zoom.stealth.webgpu.features", _WIN_WEBGPU_FEATURES, source="data/retail/webgpu.json"),
    fixed("zoom.stealth.webgpu.limits", _WIN_WEBGPU_LIMITS, source="data/retail/webgpu.json"),
)

_SPEECH = "speechSynthesis on a Windows Firefox; the voices are HardwareProfile.voices (page-11)"

BASELINE = (
    fixed("media.webspeech.synth.enabled", True, source=_SPEECH),
)
