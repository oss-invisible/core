"""Every value a seed gives is held, so that a change of the generator moves only what it says it moves.

A seed is one machine: a profile directory, a cookie jar or a seed somebody wrote down has to come back as that machine,
value by value and type by type. These digests hold what the core makes of 2,000 seeds, with no pin and with a pin of
every kind, one digest per declared field with no pin. What a surface is, and why its values but the hand's are the
same on every host, is in `_every_value_of_a_seed.py`. The machine, the prefs and the cookies were taken on the generator of #419,
which moved every seed once; the hand, the WebRTC network and the position are main's, which #419 does not touch. The
hand is read whole, and the last bit of its floats is the libm's, so its digests are one for each system the CI runs.
The screen, the browsing history and the class of the GPU moved once more for the 77: the screen is drawn from the Mozilla
report and StatCounter with no parent, the history is one row, and `gpu.class_tier` is gone (a surface that does not exist
any more is not held). They move the surfaces `screen.*`, `browsing_history`, `cookies`, `prefs`, `prefs on Linux`, and the
`profile` of the sets with a pin, which holds every field of the registry; no other surface moves (the GPU, the hardware,
the audio, the fonts and the hand are the digests they had). The bridge test that found the `profile` digests of before
the field `windows_version` again is gone: its digests were of a profile that no longer exists.

The prefs moved once more for the 78: AV1 hardware decoding follows the declared card (data/machine/video_decode.json,
from the makers' matrices), so `zoom.stealth.media.decode_support` and `.decoding_info` differ on the seeds whose card
does not decode it; only `prefs` and `prefs on Linux` moved, and the digests of before the GPU pref are found again with
the two put back.
The prefs moved once more for the 77, for the seeds whose scale is 1.75, 2.25, 3.5 or 4.5: a page lives the scale 60 / apd
(34, 27, 17, 13 app units per device pixel), so `screen.width / height` are the panel in app units rounded to CSS pixels,
not the panel divided by the scale Windows names (6 of the 2,000 seeds of the gate, all 2880x1800 at 2.25: 1296x810 for
1280x800; retail 159.0 at 175%, r14: 1600x1200 reads 907x680). Only the surfaces `prefs` and `prefs on Linux` moved.

The persona file of the 77 moved two things, and `BEFORE_THE_GPU_PREF` holds the digests from before the first: the GPU a page reads
is ONE pref (`zoom.stealth.webgl.persona`) in place of `.renderer`, `.vendor` and `.int_params` (the surfaces `prefs` and `prefs on
Linux` of every set and of the 200,000 seeds of `HELD_WIDE`, taken again from the wide judge of CI, where only these two surfaces moved; a test puts the three back and finds the digests of before, and the wide judge does the same over the 200,000 seeds with `wide-as-before`, so no seed gives a page another GPU), and the one
flag `hardware.accessibility_overrides` is four fields, `reduced_motion`, `reduced_transparency`, `inverted_colors` and
`accessibility_theme` (the `profile` of the sets with a pin; no pref moved for it).

The fonts of the 78 moved every seed once, in what is the same for every seed: the core declares no generic-family table (the CSS
generics come from the Windows font prefs of the engine) and the font manifest is the list of the Windows fonts the engine ships.
No drawn value moved: with no pin only the surfaces `font.manifest`, `prefs` and `prefs on Linux` moved, and with a pin `prefs` and
`profile`. The bridge tests below put the table and the old manifest (`_font_manifest_before.list`) back and find the digests of
before.

The disk moved the prefs and the profile of EVERY seed, by name and by fields: the pref `zoom.stealth.storage.quota_mb` is now the
volume of the profile (`zoom.stealth.storage.disk_capacity_kib`), and the profile has three new fields (`hardware.disk_size_gb`,
`disk_reserved_mib`, `disk_capacity_kib`), drawn with no parent in streams of their own. The bridges put the quota back from the
volume, and take the three fields out, and find the digests of before, so no other value of any seed moved.

The output latency of the audio device is drawn from the seed (22, 32 or 42 ms, where it was 20 for every seed), and the profile declares the two
bounds of the start delay (`audio.start_delay_min_ms`, `_max_ms`, the same for every seed). The surfaces that moved for it are `prefs`, `prefs on
Linux`, `audio.output_latency_ms`, the two new fields and the `profile` of the sets with a pin; the tests of before put the latency back at 20 and
take the two bounds out, and find the digests of before.

The prefs moved once more for the prefs of the Windows build (F127, F128, F176): the same value for every one of the seeds, so all of
them move and none becomes another machine. Only the surfaces `prefs` and `prefs on Linux` moved, and a test takes the new names out
and finds the digests of before.

The hand moved once more for F331 (the presses of a double click stay inside the double-click time of Windows): the pair
of a double click whose two draws reached 400 ms is drawn again, 64 of the 2,000 seeds of the gate and 8,223 of the
200,000. Against the core before the change, the whole hand compared seed by seed over the 2,000 moves in that pair only;
over the 200,000 the pair was compared seed by seed, and only the digest of the hand moves.

The last changes of the 78 moved `prefs` for every set, and `prefs on Linux` and `font.manifest` with no pin, and
`profile` with a pin: the two bars of the restored window (b417843f), the touch points under Firefox's pref
(adecef47), no readback noise (b22e410f), the other family names at birth (40b96da5, 17de0bc8), Candara Light at 300
(c6a4230a) and the seven optical-size aliases out (0d81955d). `BEFORE_THE_FINALE` holds the digests of before.

The prefs moved once more for the prefs that only the Linux build of Firefox sets (F374 and its class): a drag beyond its block, the
host's mime.types files, the keepalive probes and the HTTP/3 send segments take the value of the Windows build, the same for every seed,
so all of them move and none becomes another machine. Only `prefs` and `prefs on Linux` moved, and `BEFORE_THE_ONE_BUILD_PREFS` holds
the digests of before.

The coverage ladder went with the engine that read it: the text rasterizer computes the edge of a glyph from the declared
gamma and contrast, so the core declares no table, and the pref `zoom.stealth.text.coverage_ladder` and the field
`font.alpha_ladder` are gone, both functions of two constants. With no pin only `prefs` and `prefs on Linux` moved (the field
is a surface that does not exist any more), with a pin `prefs` and `profile`; `BEFORE_THE_LADDER_WENT` holds the digests of
before, and the older bridges put the two back first.

A red here means that a seed became another machine, and `python tests/_every_value_of_a_seed.py against <checkout of
main>` says how many seeds, and in what. A change that moves seeds on purpose takes the digests again in the same
commit, and says how many seeds move and why.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

import _every_value_of_a_seed as judge

pytestmark = pytest.mark.unit

#: {pin set: {surface: sha256}} over the 2,000 seeds of `judge.SEEDS`.
HELD = {
    "no pin": {
        "prefs": "4c3086d609fc242d520d64ae15d708de883dd37c52d91683ce1daef4b65d4e07",
        "seed": "add9cf75d598115ecd2ff06d8653b9d33397dceec7e60401fc894067679747b6",
        "gpu.persona": "86b80d35af6cf04aec611df1714eca0389e52359efbdd79b0ac01c680397c8ea",
        "gpu.vendor": "9f16e7664ce9799ede3a22ad5faf2f24914974eb90176f4701caf4039c24323d",
        "gpu.renderer": "413147f3c7fa990cc2ad3e9fb433a3a2b48e713387750cab575e1af079f563ef",
        "gpu.device": "554872c42072149a9cab90a73e3965f4c646a4a1edc1ee49be2cd206fe30ad78",
        "screen.panel": "4274751b4ef525c4988802c24eadabdeeb5469f57ab2a56542a509b5930c10c2",
        "screen.width": "5872858cdc9aabee84bb3a6282f44541e7baae5dd4bf7f62b8d67a24adabe554",
        "screen.height": "812e22f4ae7c7c8243cd61359c69b3ef526b09137e07e08be010bf419a6de378",
        "screen.dpr": "caf7399b83ee8b867cb21ca7a11fcd3b5b196ba26c88607b55a66009dd367f78",
        "screen.avail_width": "5872858cdc9aabee84bb3a6282f44541e7baae5dd4bf7f62b8d67a24adabe554",
        "screen.tier": "387265909cdd7584b8015a0ff21d69cb7657d17c7eb3523ba2554bd7a6e1c0b4",
        "screen.refresh_hz": "112289dc0cd2a47b79f67a37146b45eba93c0ebf023d3e0ca1a2be8bbb346a59",
        "screen.color_depth": "1cf27c04afdb71ebe40d45d404455fc0d1f55e79d2abc4f8bc2a5d1a3dfa67d9",
        "screen.taskbar_px": "2f41011fec5c74d1a5e0c619c53889b852da54478f1f6b19a51454a3b07b2dbb",
        "screen.avail_height": "90a4b3cb98cb2cda7990a38d98bfae72070582feced59c4eb2470374fa9e05de",
        "hardware.cpu_family": "c57f6a3825eecb0c00e01106f89fc0f92c6278dc7212931cfb71f898182fd968",
        "hardware.concurrency": "911411e7a9fb2953b5591a87ff8ad26364eeb7eb1284e2549f4826b4c3f1ce85",
        "hardware.storage_quota_mb": "e9a077dc3c5ad7619a566691e37250e6c1b44fe0b7013799b2870731ec2c096c",
        "hardware.disk_size_gb": "f6a7f54cc793a6fe5755edbbedf806de7c8fab7c934beed58401bafeac18c9c2",
        "hardware.disk_reserved_mib": "6b820d7622ba554d017e95955dc5784822dcc71959a63ff8eeb92676161cdde1",
        "hardware.disk_capacity_kib": "472e869e46b2b345105b259c3fedbcf79ab911d2e720a1540c11ffdeaca17452",
        "hardware.max_touch_points": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "hardware.platform_authenticator": "fb61b299386858e70ee85f80c18095663f1fe11ea0632f01fc449e05d9288511",
        "hardware.uvpaa_first_ms": "58bea3e9871eb41edc194885e1864bc1c98d3d9adc455dd1327be0372b340a6d",
        "hardware.uvpaa_ms": "76502066bc1b14a582e951f8e995c61b12edb9f0075778ed4c5579e7ab865138",
        "hardware.voices": "e4254b85b91934a487db572876a3b63d3b7c855b5911f5a81d418b0e4b2f27c4",
        "hardware.fake_media_devices": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "hardware.media_enumeration_ms": "66ac82398aaed77b31bcbd08a5fb08f820e2299f2e9efcd536bc7a5cb5a0e945",
        "hardware.storage_enabled": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "hardware.reduced_motion": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.reduced_transparency": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.inverted_colors": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.accessibility_theme": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "audio.sample_rate": "fcac6aacbf869e12ce3ed558f9e7bdd83098ffe740fcb255adb23e7bbf50121c",
        "audio.output_latency_ms": "bb4600c3ee9a60101068923089da284438ef4ac9383165b6be950af807a2e68f",
        "audio.start_delay_min_ms": "3c2d7c4352a91194282eb1e4acee807d76cb171db4315c84814a282ea3fadc96",
        "audio.start_delay_max_ms": "2cb7d92677dd20a4210efc759d345e4811b4671b7de3f49e0b44150921dc3f24",
        "audio.max_channel_count": "b7d6c9a414c5c4eae188ad5ab59b23cd66c5fb44fe1fa22d7f506f0bfccd04c3",
        "codec.av1_enabled": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "codec.webm_encoder_enabled": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "codec.mediasource_webm": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "codec.mediasource_mp4": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "webgl.msaa_samples": "0efa638f6eeb050510eebf2228e6ccd4eb047937ca0b8b47ffbc7412c4097a66",
        "webgl.render_noise_seed": "4f1faa2b69b5fd787bebf33fd847eafecf51d4c3de5199163c7a81086d758ba6",
        "font.ui_family": "ce62921e7a1d5a451b981afb391c687b5a5bbd3dd3211be3b0f835a5a0ffdc9d",
        "font.ui_size": "99579d04b268ab80e69b74b02c8b2a8ef390809d58f016dedadc50b0455f082a",
        "font.dialog_family": "1a54fa23f1ee9324c1ca7283fe27931f8446bfb4658c61a2f0616e9e447f4558",
        "font.monospace_size": "f83326e47e6c2b4641a38044266303925c326cadc6bab50785948c0aa23fe16b",
        "font.manifest": "e9bcb8c67a6de4a1dcd2a3e951e8a6053ec6ff8139a37de1208d271f03d07959",
        "font.cleartype_gamma": "0252f3a9ad2dd2dbc32328495fd0d533c8093151c053517a24a407c2c869e31a",
        "font.cleartype_contrast": "cc9ad5bb37739267b91537021d92beb3e154af050cc37871830b0b5b2d098df0",
        "font.cleartype_level": "cc9ad5bb37739267b91537021d92beb3e154af050cc37871830b0b5b2d098df0",
        "font.cleartype_pixel_structure": "b4ba5d3d0e1eb3c03774b780ce6ca9f9a8c72e9b234a89b124d64594f35b2b6a",
        "font.cleartype_rendering_mode": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "font.freetype_gamma": "28372be2e5066a9163397a9ab62317e09a8fb59a356c1c9d25e76a84c6f390c7",
        "font.freetype_contrast": "cc9ad5bb37739267b91537021d92beb3e154af050cc37871830b0b5b2d098df0",
        "font.system_text_quality": "aa69f16ddc2b6fe88af09208b1a6023676a1c6e10e637ea6688fc67683c84682",
        "desktop.text_scale": "cc9ad5bb37739267b91537021d92beb3e154af050cc37871830b0b5b2d098df0",
        "desktop.overlay_scrollbars": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "desktop.scrollbar_style": "aa69f16ddc2b6fe88af09208b1a6023676a1c6e10e637ea6688fc67683c84682",
        "desktop.scrollbar_size": "c21d277df92f49190bb81f3fd961352c7a1c6d0945147f572b7a73070568073d",
        "desktop.drag_threshold": "830fdc6a512cdff592229fcfe216fd3cd4b6531ad7d5746008347f663eaebc64",
        "desktop.scroll_to_click": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "desktop.document_colors": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "desktop.select_styling": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "desktop.word_select_eats_space": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "desktop.os_client_certs": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "desktop.theme_accent": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "desktop.hour_cycle": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "desktop.select_on_focus": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "desktop.palette": "65960b25562fad35f3840dde8285dd30568555d417dc0a08c0f312c599152027",
        "windows_version": "cb03ecb334ae9d46220b51a2ef7daf8911a6075b8dd25845b52087c9316a9626",
        "dark_theme": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "branding": "0204f823d5e9e2ffbafe8b33862797b79a59b1ebd7b91348817aaf6e89d75942",
        "browsing_history": "c24054d1806101ac2153c9552c8eac0842b344fe8fa611546d0478e43cd1a68f",
        "prefs on Linux": "856e5d8d2b4e413d4f77a5c434a1ad462587df28fc965d0e5a703eb47513e4ff",
        "cookies": "6f92d2f91ce7ae4e86499fed148743acbe41dfb36b79c899a589ec5d93ae8292",
        "hand": {"linux": "0227b92f297324782f9c9933886a5f8aef61efc52e301b333162d0d095e41133",
                 "win32": "18e9e66ee2c26f65eb9e434d084ccdaf18429ffdccdab4b1d54bbd3e00a5a12d"},
        "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
        "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
    },
    "gpu.renderer": {
        "prefs": "f23c3149995184c3135b941c46542432899f755f6876881fa8a4bd4dfa251ab7",
        "profile": "9b0235d8ebaad4a1d5e7d5e8ca28ead3adb38505b0cd36f0820af6e05ce1cb74",
    },
    "screen": {
        "prefs": "13072cb548f49e60a3fcff5749c15bafd8c07c5604fc1ec33f8377d4f7be58f3",
        "profile": "cf0a36012774def30f6e9508dbf5c544bc8624c0574a93feabe649b29d222958",
    },
    "gpu.device": {
        "prefs": "8db8485c69ec56ba4121bc11ba70137b324273f19b00972b5271406b6cd5c2bd",
        "profile": "e56dd7134aae2da4aed22a6b996e688f5dea60533da9570211555d70f76a3d1c",
    },
    "screen.taskbar_px": {
        "prefs": "580ad5623428d4f923a026dc30f4a4398597668184f6e28b3475329510e60235",
        "profile": "54b3b7f127b12f8f8caf2cb5217ba6ffd24b27405732b8d5e4e231040563c50c",
    },
    "codec": {
        "prefs": "4ac7fcf8b67592f145ca5acce6f782df74a250ca4ff5fbf406695c96bd349794",
        "profile": "e50b6b4eacf9999984899df4e02c465417284c0cb78227a50569e79b74eeab16",
    },
    "hardware.concurrency": {
        "prefs": "af277b54a35b6d3bd0911207ad1f1047507bbc4168bcfb27ea27fa9b65c49e5a",
        "profile": "d46218d35cd666586ca22a0196902e109fcbbe715f8a6e1c6eb252203c9b38c0",
    },
    "font": {
        "prefs": "ac1555310ce931347a624555c740ffbaa0bd3dc5921d67d9b85a0b176b2f2c14",
        "profile": "08c8e42be194cdb28180dcef06606c9446d5f7c2c31cc0d3b39fac6c328bb436",
    },
}

#: The same with no pin over 200,000 seeds, one digest per surface made of the digests of its intervals of 10,000 seeds
#: (`_every_value_of_a_seed.py`). The suite does not take it: `python tests/_every_value_of_a_seed.py wide`, or the pieces
#: of CI. These, the ones below and `MAIN_WIDE` were one sha256 over all the seeds: they were written again from one
#: computation of the sha256 of every seed that gave, for each surface, both the digest held before and the one held now.
#: The "hand" of the union of the 78 moves for two wanted changes: the wheel turns notches as a mouse does (8e94abb3)
#: and the press pair of a double click of the 77 line (125d4b0f).
HELD_WIDE = {
    "prefs": "82b4cebfac921c211fe46a2ca0c7ff3d9aba4d055620cede57a23adfe1ab4df4",
    "seed": "4141ff06ce60e8d6dda851e5b3130e6e8dbae941009b45878c53c7a65d13235f",
    "gpu.persona": "4b03d2a08f005904d5238925cf217e7ca0b0985be66ba1e3acc97c8ba4f629e6",
    "gpu.vendor": "9bf01e3073ec7c61956bc26eb430f72b7c7a2a2669bb3c1df8076c14f59910f7",
    "gpu.renderer": "a4de76edc587c0e44a8bc59f42a8bc5041bbdfc4c7ae665a0bf07880f5e69c24",
    "gpu.device": "72d856bb02d80e50f1254eba3b4faa869ac841517c9a8e98b961edc586ef24c6",
    "screen.panel": "7e8ae9ab079e6f2a09a6e64a22dd23e3ca22efaf66355f50384b73774878cb26",
    "screen.width": "bbc871c5d0bc1f428794911a0b470659da5577bb20557db90228c7b458757a46",
    "screen.height": "de734cff2088592c2efff53bd7eb7cbd79ba45d02e188ade2cf98ee7d43b1a56",
    "screen.dpr": "c601b2a2b825c7c8155fc4ffe04a8504925a6f7329d92592b3430f12d5092b44",
    "screen.avail_width": "bbc871c5d0bc1f428794911a0b470659da5577bb20557db90228c7b458757a46",
    "screen.tier": "61b83c76ec2a7438cc278a5f3da2b1403ea13e84594888fc150f810bd92773c6",
    "screen.refresh_hz": "eb3d81214769b9a4826707300c4c996e2db755192fa910386144f67f0f1e5bb7",
    "screen.color_depth": "ec2c7758668b78ea6c2a63d6aebdfa8c26a2da55bca27b43d7773203bba884ee",
    "screen.taskbar_px": "c8b9c66005cfb6f1a51fbedb499ae310d22cb2b1c6a3eaaf94dd02fcb0e2a739",
    "screen.avail_height": "4208c74f30407df19cd618989b745cd96c45d15b0316efbd9d963b2d93686b64",
    "hardware.cpu_family": "cc977bb4d6e82ccab2f5c74234432db84ef8f40c7cd6dc5084047eeda19c6071",
    "hardware.concurrency": "e3f332e02167fc97d6a36b9662a570869b8d1f1aad3b91a9ed9965962d3a55c3",
    "hardware.storage_quota_mb": "1ee1ffb1a15a09d885d66b5ebe2ef450e5e98e842803a4e3759f6368a13ad2c8",
    "hardware.disk_capacity_kib": "8fbcaf7c51af8ba52b4487ec0e5660317fecc9d0bb7237ac8bc45b10c2526c99",
    "hardware.disk_reserved_mib": "9cf96c7ea962e580e4573b3040517afd1ec517dd3d96e3b38d058f85f1f87745",
    "hardware.disk_size_gb": "8c43d87997bc55a213c0b614f7791cf70fd207ba2bfd34abaf5ff60d723c85e3",
    "hardware.max_touch_points": "b6538a393ef74feb290bda8eb5154c628f0763b295ad6bd33d60206313744dc6",
    "hardware.voices": "51f6f09f9cb26d382a0b19722195f302da3f8b2a83b62da0b462a73557b6df4c",
    "hardware.fake_media_devices": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "hardware.media_enumeration_ms": "ef84bebc4cc59824585380e2adfe5fe91e530a4b42058abe69f5eb126be93493",
    "hardware.storage_enabled": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "hardware.reduced_motion": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "hardware.reduced_transparency": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "hardware.inverted_colors": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "hardware.accessibility_theme": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "audio.sample_rate": "cfc98d2823b90f6f3b21ae27f1772577de8820434223ed1573193d3e9138d4ac",
    "audio.output_latency_ms": "fc9f7a74d9cea7d2dbe6a200bd029f9ac503bba2fbdc5e33b32a1c5a73feaf84",
    "audio.start_delay_min_ms": "6099ea82b5ba8f9815d1e6b8000c3abb7c7c8ef05819ebc16e3a513d525e2d71",
    "audio.start_delay_max_ms": "2a6c0976c4c34ee369724e2a47c78f3234c634ecee654c3a64ab70f981d950c4",
    "audio.max_channel_count": "567906323e5631e85be7c0cdf3e295163bbca8a942334941ab46d4d80581f000",
    "codec.av1_enabled": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "codec.webm_encoder_enabled": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "codec.mediasource_webm": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "codec.mediasource_mp4": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "webgl.msaa_samples": "802855626a1282270f032414bc4fb957ccef55946aac967d1e88bb60332c5790",
    "webgl.render_noise_seed": "088f4197745aae0ca193d9913208ce1e8230be78724e9e20d19254c85da0891a",
    "font.ui_family": "e5f5c9a2a37870d11f39379bda7dbdcb8667eac545dac3fdb9bbccaa6802b746",
    "font.ui_size": "e2f64b8f9d0bd49d9f0630de66a409815042e66e7cfca74b2bbe91f94bdb1f26",
    "font.dialog_family": "52c7cd81816382068260e813ea3ce95d2c162243cdeb66c12899c75ce4f58707",
    "font.monospace_size": "b20ea40003e61bafde13e0ae2e741a583f49a7136be94790d4ee94cf4f927cdd",
    "font.manifest": "d07cab2fd0a82b34993513d888a26507ade9e101c88b7f8fe617e481850e81e8",
    "font.cleartype_gamma": "d7d5fd9b031be26598433fa1214f64b34bda813e937146a88966519a8a77d13f",
    "font.cleartype_contrast": "b47b661a6d43657b45235f22b545e5377913fbe63c2c16f47ff8988965f490f9",
    "font.cleartype_level": "b47b661a6d43657b45235f22b545e5377913fbe63c2c16f47ff8988965f490f9",
    "font.cleartype_pixel_structure": "7389d303707d858aeb09f93a0d5f96accee4ac493bb643929c5cc2c15b37efd7",
    "font.cleartype_rendering_mode": "b6538a393ef74feb290bda8eb5154c628f0763b295ad6bd33d60206313744dc6",
    "font.freetype_gamma": "778fa27018c3a7aceef0e7bc544c6d6900f32cf230dd9c80e5bf3f1c3c72c9ba",
    "font.freetype_contrast": "b47b661a6d43657b45235f22b545e5377913fbe63c2c16f47ff8988965f490f9",
    "font.system_text_quality": "508fcacbe75682236b60b54741add8c12fbb62fe784d826f9ac69dddfae8d062",
    "desktop.text_scale": "b47b661a6d43657b45235f22b545e5377913fbe63c2c16f47ff8988965f490f9",
    "desktop.overlay_scrollbars": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "desktop.scrollbar_style": "508fcacbe75682236b60b54741add8c12fbb62fe784d826f9ac69dddfae8d062",
    "desktop.scrollbar_size": "a48df32c8c215c8189ef89483e298bb1ca0cde0add0633a751f5a9868e01e022",
    "desktop.drag_threshold": "7574062eeb845059bee481160c07a234cfb69c5206a5abb1765961a50c2fc086",
    "desktop.scroll_to_click": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "desktop.document_colors": "b6538a393ef74feb290bda8eb5154c628f0763b295ad6bd33d60206313744dc6",
    "desktop.select_styling": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "desktop.word_select_eats_space": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "desktop.os_client_certs": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "desktop.theme_accent": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "desktop.hour_cycle": "b6538a393ef74feb290bda8eb5154c628f0763b295ad6bd33d60206313744dc6",
    "desktop.select_on_focus": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "desktop.palette": "36a319b6f15973a6834bf5a640c7d50fdc1683e8689249b770f78eec67ea3d99",
    "windows_version": "a473dfa8c991bdce416cb94cc765cf567b41c34a38e24e42cfc93e48c56f5226",
    "dark_theme": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "branding": "8e8f7cb22bb74fd2cdc47679dacd81a91ed905819b6601f6e78f578d4d107175",
    "browsing_history": "fcac8b9794bd62a87bfcfc76a1220d4c8b0823fb336228f5e4b2f2c92a7083f5",
    "prefs on Linux": "7214987422a969841c0e12503f65f020467d7d952a00629a964e0f458ebfb354",
    "cookies": "a63e742318a8a1fe784e1849f637eb326209d9532b0ee1a6c31f87376a17ba65",
    "hand": {"linux": "6d877174bf55530823737261b3ff7d63e8dbe985baa9b4141e0b9288a40de469",
             "win32": "8df6be3390da6c825480da78065b0f7dc522a85393234343f3909156232b2c96"},
    "webrtc": "5b67625f0f060f1eca871d959e63dfc6a275e20917b472e924fc03ff2230796b",
    "geoposition": "b49184c43b92a2b312aa57f800a2f67ff846737ba9359f12db135b87f462236c",
}



#: The same two surfaces over the 200,000 seeds of `HELD_WIDE`, as the wide judge of CI gave them before the GPU pref (main of the 77, `1495820^`):
#: `python tests/_every_value_of_a_seed.py wide-as-before`, a step of the wide judge, puts the three back and finds them again.
BEFORE_THE_GPU_PREF_WIDE = {
    "prefs": "3dadea0ccdde4ab42147080676ca660421ad603c2cee33249bbe2d51bbac26db",
    "prefs on Linux": "9de96f33c80cfcc924d732bdb1ae497045293f3468631da4a6ed3549b6ea697b",
}

#: The `prefs` digests of each set as they were before the GPU a page reads became ONE pref (`zoom.stealth.webgl.persona`, in place of `.renderer`,
#: `.vendor` and `.int_params`): the same prefs but for that name, which a test below puts back to find them again.
BEFORE_THE_GPU_PREF = {
    "no pin": {"prefs": "999157c95200491575598f185da5528d3eccfb414929656a570d3826f5a8ad4e", "prefs on Linux": "4426cd40ec51630008f6cc6888ad5d27201b7dee385931a82824b857a07f2a61"},
    "gpu.renderer": {"prefs": "1fba9d425322c9bbbc1a954c5a5dcfaf355438e305277cf20b2265fc7352aa1a"},
    "screen": {"prefs": "5c92f158371f49cfb039336c02d8aef9881ba16ca8a550c9cf7aced5878fd003"},
    "gpu.device": {"prefs": "69d0cac05e262dbe156ba125fbbece48daebde2ef7cd38c329de2473e2a40d8d"},
    "screen.taskbar_px": {"prefs": "f6b4cf2bf1526a169d1de8df54c758d316a9ebf3eafd433c5b1518d4d7a2b00a"},
    "codec": {"prefs": "cdf7210b1ffa2cd63d3ba8cee12356e9fad6a9392976070073e6bb72eb4cdbba"},
    "hardware.concurrency": {"prefs": "a82f60f7076cb3d5ff7e321d0de586a263d380677c665dacd1627b377193c554"},
    "font": {"prefs": "a06d91a73a41e16d0a8f58f5c9a26d3bc2fffca20e17f569ff84a4ac27b8c099"},
}


#: In 78 the hand moved once, by the wheel: a notch of `plan_scroll` has no size (`dy` was 100 px times a drawn
#: factor; a mouse has no such thing). Every other byte of the hand is the one of before.
#: The `prefs` digests of each set as `HELD` had them before the prefs of one build (`judge.ONE_BUILD_PREFS`, F374 and its class): each is one
#: value for every seed. `HELD_WIDE` is taken again with them: `prefs` and `prefs on Linux`, the two surfaces the wide judge of CI gave as
#: moved over the 200,000 seeds; `wide-as-before` takes the five out and finds the digests of before, so no other preference of a seed moved.
BEFORE_THE_ONE_BUILD_PREFS = {
    "no pin": {"prefs": "85ed935d9c49eed3b567d360498d18c261d606aca72889bd96027478cfe29bf2", "prefs on Linux": "345dba2277af3987c198ece96e7a129c0cbe12de2ec7be12db3ccdd9bfb35d99"},
    "gpu.renderer": {"prefs": "3b4d67d0df3f4c914f97167350ebb9a54c33bb305a422a4ed230370c5a1041e4"},
    "screen": {"prefs": "5406d0c2c5450f00a0b6cd28ef28654f2e7c297ea752e38c63007fa9bf6a4e76"},
    "gpu.device": {"prefs": "4e2d6437b3d2ac4ed6c712635b9fdcdeda9bd481d27cb86a6ad560d9d817b002"},
    "screen.taskbar_px": {"prefs": "7fd5f9560b0e380b77faa7ac568458c73427439664dd111ef944422f6e50312e"},
    "codec": {"prefs": "3c3389ee5d035589496dbc1137547da8466a615c541cd3745aa7171c4948db3d"},
    "hardware.concurrency": {"prefs": "a91958a21779a306b6e8736b29179903236587ba749a0efb3d6072068e0fce64"},
    "font": {"prefs": "d87970498d087fdd57274fc514c2715cc8c94900da309ff4d5b6cc3861bf97be"},
}


#: The `prefs` digests of each set as they were before the prefs of the Windows build (`judge.WINDOWS_BUILD_PREFS`: F127, F128, F176).
BEFORE_THE_WINDOWS_BUILD_PREFS = {
    "no pin": {"prefs": "077f25b6855739f99a90efd1abfa077b8a7c17bd960910a0790e6f4f7105bc99", "prefs on Linux": "1854d548279f0261528761f98ce9d4783fbdc901605c3d2824cad20cba705453"},
    "gpu.renderer": {"prefs": "bec0710cd93e0835ff9f7bcbc965a3b3907ffb77a3c26c844264d637a86f2dbf"},
    "screen": {"prefs": "7b50e393f40751a3c0442e3ff37a0a62c90e2b0e9938487cc06749b191ec2cb2"},
    "gpu.device": {"prefs": "16b0788e9441b70ee0c209c3913759429ac2063b7ff7f3fa4e5b197ccb2410da"},
    "screen.taskbar_px": {"prefs": "0044ead21bf9ecbd180322cd09dddcaf4b75200f87e6e570ce92c8be1ffc610a"},
    "codec": {"prefs": "7a82c6e85ed8259ced8be2e2c1423b152d54005fcd98997b0a785e2810517049"},
    "hardware.concurrency": {"prefs": "47af4f9ac509e8323ac2a8aba7e19d6c9f72fef4915ce9b1ee24ddb3f06e0d80"},
    "font": {"prefs": "72d0e9d72b6197dc9908129635f617540b5bcd417597dafdcc75ec088653a17a"},
}


#: The digests of main for what #419 does not touch: the hand, the WebRTC network and the position, over the 2,000
#: seeds of the gate and the 200,000 of `wide`, taken on main's code (7e81d82), the hand's on Linux and on Windows; the
#: hand's were taken again for F331, and for the wheel's notches of 8e94abb3 (the Linux value from the jobs of CI on 6e60a902).
MAIN = {
    "hand": {"linux": "0227b92f297324782f9c9933886a5f8aef61efc52e301b333162d0d095e41133",
             "win32": "18e9e66ee2c26f65eb9e434d084ccdaf18429ffdccdab4b1d54bbd3e00a5a12d"},
    "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
    "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
}
MAIN_WIDE = {
    "hand": {"linux": "6d877174bf55530823737261b3ff7d63e8dbe985baa9b4141e0b9288a40de469",
             "win32": "8df6be3390da6c825480da78065b0f7dc522a85393234343f3909156232b2c96"},
    "webrtc": "5b67625f0f060f1eca871d959e63dfc6a275e20917b472e924fc03ff2230796b",
    "geoposition": "b49184c43b92a2b312aa57f800a2f67ff846737ba9359f12db135b87f462236c",
}


#: The surfaces of `HELD` that the last changes of the 78 moved, as `HELD` had them before (5f921e96), for every set.
#: `judge.prefs_before_the_finale` and `judge.manifest_before_the_finale` take those changes back, and a test below finds
#: every digest of then: no other value of any seed moved. `HELD_WIDE` is taken again with them: `prefs`,
#: `prefs on Linux` and `font.manifest`.
BEFORE_THE_FINALE = {
    "no pin": {
        "prefs": "201e44627ac5f4355f17b3aa0881ecd6a88fc8808c8c984dedfd8d3cb7e8f158",
        "font.manifest": "ccf61316f30507444408c75ff8887957bca082b61a507c8d724c588ef5078a86",
        "prefs on Linux": "93fe6dd85b4f65141946187abf15e475e0b5ecbb1a46535f2e705de2ec71714d",
    },
    "gpu.renderer": {
        "prefs": "b0bbea51fc718b7ca928f564790f6a7340f12f75ef8ca5099c3f22d1186ea11e",
        "profile": "a0d005eace605bd812475834b2f6c4e7da62e827ba46e5382d3cdb4319b31678",
    },
    "screen": {
        "prefs": "d2df3e5327e34465aed428f278b5c878e4719b0b3e2310daeb75c57164cdf550",
        "profile": "c2689c4e3f1339f83af382f63b7c9b82713f868120ecc2b85267bad5a76bcbc7",
    },
    "gpu.device": {
        "prefs": "462a6e636191665776a77f523fa8cb308b91c74dc2614320830725ac2aa81f43",
        "profile": "71816903353948d84f0cd08b9a3875633ce9a4f2caef64eac31419b9bea9f525",
    },
    "screen.taskbar_px": {
        "prefs": "97a4d54f61dfc583d2aa28fe9fcc3013278c7f6e5a79eb211daff5661811bc61",
        "profile": "26908e6d3b17493e4f4e1d4c219603047975a6fecbc4e51990c7d2b25843b37f",
    },
    "codec": {
        "prefs": "054c486b4d25094e8e8abbfdafab47a5e3c9631f24c60fed67b8eb03bb658193",
        "profile": "d3527d7b0e1bc02307b9ce82c4a59d60f9073abf10788afd293f16e9f3ab16b5",
    },
    "hardware.concurrency": {
        "prefs": "b09e1d916f035b359fac6f9bc86993404f883fe4ea1a20ab4502146c1e5386a1",
        "profile": "ee93cedf53cdba1414cfd99b7f38368b02f43e420a9661ce6590b2333db976fa",
    },
    "font": {
        "prefs": "308abed955b8f418ce2b33a766be3c7985133732fafca0c74532c328d515a53e",
        "profile": "fcce2631d8e33a9df53d5b118b96eef144f7eb34f232ea7d32e060ce6e3ede72",
    },
}


#: What `HELD` had before the render-noise seed was any positive int32 of the seed's own stream: each seed drew one of eight values.
BEFORE_THE_NOISE_OF_ANY_SEED = {
    "no pin": {
        "prefs": "60dacbef1e96966abe854c3c88da998fd9f8e544d4a273582ce76b6be7a6c2bd",
        "webgl.render_noise_seed": "ff6f3299a0c464a82ae862e2297a47e20cca3883d8d1bde659b3f9c2c03ef13b",
        "prefs on Linux": "a3d0190f5b25552d7ebdcb7f5f5f3b61ddbd83e57ff3c636dfb7c840a8d63ddd",
    },
    "gpu.renderer": {
        "prefs": "664fc3f3f7af0b0ff806da00a2ad772c6d0200af85945d7fa5ef08968f26f648",
        "profile": "da49506ef7edc97fcc8ee5401dbf8d11789542ea8a311daaa7d99ffb4fc4c11f",
    },
    "screen": {
        "prefs": "5218df5e2a184fd191dd851b66e857fc4eab12ed50cde40c5fcd1b06e6bc03e9",
        "profile": "43e2f9b38f254da8f7b53975f2d99facdcc8da68c8517feeb5c5df13d2e09181",
    },
    "gpu.device": {
        "prefs": "8e6d62b59cc809270c6d806a99415fc43ec7b82deedb9e2e8ad2e1db302def16",
        "profile": "900c67f32b239f5bcb15b5f98255b595dac5261922c612334b9fe443e780da84",
    },
    "screen.taskbar_px": {
        "prefs": "cdd041cf486dc4ccc0ca82a62a254811c474869bf1c1088ff705fc01cc1df9ec",
        "profile": "d2f149d54ac8d451a2c3db3501ecbf711128a7b73b4cd69d30d2057b0f7bb445",
    },
    "codec": {
        "prefs": "246d14e412c1390a0b80ebce60c6b45673a359bdbd9f2212112900ce482fe874",
        "profile": "3b5f0cf77d2185723bc9694a7b8a04acae6111e353100a01857dece88fe16013",
    },
    "hardware.concurrency": {
        "prefs": "b23c1ea7f275a70d6acf021515d72b150929d102d8be9b8da04d8f332ac943eb",
        "profile": "34fc3081c4ccf4572c487aeb746dd33ec8d6e98f3a41a138afaaab59a025a56c",
    },
    "font": {
        "prefs": "5fcbc26fec2f1d2b04969cf5f84d9d3d550cd66c669ae320727fda8ac60286ad",
        "profile": "11bbdfe08b7497eef2fb5a70d10e73b0dd39a00d81d8d545797a1e3c9553e5f1",
    },
}


#: F447 (the 80): `isUserVerifyingPlatformAuthenticatorAvailable` answers the declared machine, after the time it
#: declares. The profile has three fields more and the prefs three prefs more; `HELD` was taken again for the surfaces
#: below and this holds what they were.
PLATFORM_AUTHENTICATOR_FIELDS = ("hardware.platform_authenticator", "hardware.uvpaa_first_ms", "hardware.uvpaa_ms")
PLATFORM_AUTHENTICATOR_PREFS = ("zoom.stealth.webauthn.platform_authenticator",
                                "zoom.stealth.webauthn.uvpaa_first_ms", "zoom.stealth.webauthn.uvpaa_ms")
BEFORE_THE_PLATFORM_AUTHENTICATOR = {
    "no pin": {"prefs": "85ed935d9c49eed3b567d360498d18c261d606aca72889bd96027478cfe29bf2", "prefs on Linux": "345dba2277af3987c198ece96e7a129c0cbe12de2ec7be12db3ccdd9bfb35d99"},
    "gpu.renderer": {"prefs": "3b4d67d0df3f4c914f97167350ebb9a54c33bb305a422a4ed230370c5a1041e4", "profile": "9091ebc953dc4e4e062c3b6d773c5d969268cab7ca248d0c7d603f66cd4d1c19"},
    "screen": {"prefs": "5406d0c2c5450f00a0b6cd28ef28654f2e7c297ea752e38c63007fa9bf6a4e76", "profile": "5dbb70c77d6ded4f47505f7f30b815e55100c9d08d7d907a95c120f1697464b3"},
    "gpu.device": {"prefs": "4e2d6437b3d2ac4ed6c712635b9fdcdeda9bd481d27cb86a6ad560d9d817b002", "profile": "d4c8b7a6f2a3b6f065923a3faf9e617d72ee1bad749ef7819f4c42a5a44d3de1"},
    "screen.taskbar_px": {"prefs": "7fd5f9560b0e380b77faa7ac568458c73427439664dd111ef944422f6e50312e", "profile": "5c6f45f59a4999df4359dd14bca9d7d2d34a7f4d512f6020b8422c3a06bf8f4b"},
    "codec": {"prefs": "3c3389ee5d035589496dbc1137547da8466a615c541cd3745aa7171c4948db3d", "profile": "3edfccfa6850562def25ea6a5dc2e7b9bb161b4dff474b29452aaab1fe88eae8"},
    "hardware.concurrency": {"prefs": "a91958a21779a306b6e8736b29179903236587ba749a0efb3d6072068e0fce64", "profile": "dbbad5e6553c5d5026a01d40c0db8fb19a5be1ddaddcf136c5e1f82bf57ac84d"},
    "font": {"prefs": "d87970498d087fdd57274fc514c2715cc8c94900da309ff4d5b6cc3861bf97be", "profile": "ae3213ce5a4724be3a7ee9345ef6799544e02b7ca580e8a8eaabc300c6845b22"},
}


#: What `HELD` had while the core declared a coverage ladder: the pref `zoom.stealth.text.coverage_ladder` (the table of the
#: declared ClearType key on Linux, each byte its own value on Windows) and the profile field `font.alpha_ladder`. Only the
#: surfaces below moved when both went; a test puts them back and finds these again.
BEFORE_THE_LADDER_WENT = {
    "no pin": {
        "prefs": "50122c0ac3c189a6bc19d4af73ccecb54d9a86547243c80575f081800585e4ff",
        "font.alpha_ladder": "b0aa9c50410c68f050ca27c28b9a58da073d251ae4e59e874b65221915570e06",
        "prefs on Linux": "4dcc397685b7f25829d9c93e65663111a399a460e5fae318f45993049dffc3d8",
    },
    "gpu.renderer": {
        "prefs": "d44f48ecfc21df43fe03d817f03b3f116b2c25367914d74e25cb5860da9d8bb9",
        "profile": "05c068449be82aaac3bed98ca04e214aab68d659cc045660508136ffa0b4ff47",
    },
    "screen": {
        "prefs": "9fb14446423cf1548c45d34f10b7457ce897acabb9318777b9d5da3da7702c1e",
        "profile": "8eda0f5d8979bf35e8853e9d412c6c4ad77e16e850a2d1aed9408704f2c715a3",
    },
    "gpu.device": {
        "prefs": "212b99cdc38a6324dbe6c89bcb24c70e85a8f43bf0c0e9bb2f267bf95259b1d6",
        "profile": "c59c8c4181c181878e19efe9d503f41d9a7c6693c68a49d4f0f41ada48e886aa",
    },
    "screen.taskbar_px": {
        "prefs": "9e2a631c1050501699341aa5eee14a0431c15226610cc2a5192b32e965fb38b4",
        "profile": "1ccc86e57bcd3b6b0e2c5469e166af8cc3bb1c4323ce49810119e686270b1e61",
    },
    "codec": {
        "prefs": "11f78cc235d9f86cda48d01aae6fdce576f567a0c15cb99b63d740f9af148914",
        "profile": "f69bbac0febed4240acb05b4d99b50a29d7904dbf3e4f9e3fa5267d451247997",
    },
    "hardware.concurrency": {
        "prefs": "435fee717125d6fde1562555f3340bd0067a9ae08e2ec862e6cbd778bd51db95",
        "profile": "743f6d3ce3f13d1bf347c51cae94291e13c1ce8d6b0b26a394a3b88205adda93",
    },
    "font": {
        "prefs": "16f9f1686f88d4feb2b2920b1dcb2c56701ec6fce76a32471625b8f2d1b4ac0c",
        "profile": "1aa082141851c20006cff888f7ac85a65079fb8810341b28654fde3a66dfb9c6",
    },
}


def _with_the_coverage_ladder(monkeypatch):
    """The judge with the coverage ladder put back: the pref of each engine and the profile field."""
    real_prefs, real_values = judge._prefs, judge.values

    def prefs(profile, platform):
        ladder = (range(256) if platform == "win32"
                  else judge.LADDERS_BEFORE[(profile.font.cleartype_gamma, profile.font.cleartype_contrast)])
        return dict(real_prefs(profile, platform), **{judge.LADDER_PREF: ",".join(str(v) for v in ladder)})

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        fields = out if pins == "no pin" else dict(out["profile"])
        key = (fields["font.cleartype_gamma"], fields["font.cleartype_contrast"])
        fields["font.alpha_ladder"] = {"tuple": list(judge.LADDERS_BEFORE[key])}
        return out if pins == "no pin" else dict(out, profile=fields)

    monkeypatch.setattr(judge, "_prefs", prefs)
    monkeypatch.setattr(judge, "values", values)


def _held_before_the_ladder_went(pins):
    return {**HELD[pins], **BEFORE_THE_LADDER_WENT[pins]}


def _without_the_platform_authenticator(monkeypatch):
    """The judge without the fields and the prefs of F447."""
    real_prefs, real_values = judge._prefs, judge.values

    def prefs(profile, platform):
        return {k: v for k, v in real_prefs(profile, platform).items() if k not in PLATFORM_AUTHENTICATOR_PREFS}

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        for name in PLATFORM_AUTHENTICATOR_FIELDS:
            out.pop(name, None)
        if "profile" in out:
            profile = dict(out["profile"])
            for name in PLATFORM_AUTHENTICATOR_FIELDS:
                del profile[name]
            out["profile"] = profile
        return out

    monkeypatch.setattr(judge, "_prefs", prefs)
    monkeypatch.setattr(judge, "values", values)


def _held_before_the_platform_authenticator(pins):
    held = {k: v for k, v in _held_before_the_ladder_went(pins).items() if k not in PLATFORM_AUTHENTICATOR_FIELDS}
    return {**held, **BEFORE_THE_PLATFORM_AUTHENTICATOR[pins]}


def test_the_hand_the_webrtc_network_and_the_position_are_main_s():
    """What #419 does not touch gives main's digests: computed from the code over the 2,000 seeds of the gate, and
    compared with the digests taken on main's code."""
    got, main = judge.digests(judge.SEEDS), judge.on_this_system(MAIN)
    assert {k: got[k] for k in MAIN} == main


def test_the_wide_digests_of_main_are_fixed_by_hand():
    """A fixing taken by hand from main: the 200,000 seeds of `wide` are not run in the suite, so HELD_WIDE is held
    against main's digests as written. `python tests/_every_value_of_a_seed.py wide` computes them from the code."""
    assert {k: HELD_WIDE[k] for k in MAIN_WIDE} == MAIN_WIDE


@pytest.mark.parametrize("pins", judge.PINS)
def test_the_prefs_of_a_set_are_the_ones_of_before_the_gpu_pref_but_for_its_name(pins, monkeypatch):
    """The three prefs `zoom.stealth.webgl.renderer`, `.vendor` and `.int_params` became ONE, `zoom.stealth.webgl.persona`. With the one put back as the
    three, and the generic-family table and font manifest of before put back, without the prefs added since, the prefs of every seed of the gate are the bytes of before: no seed gives a page another GPU,
    and no other pref moved."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real = judge.with_the_ladder_of_before(judge._prefs)

    def as_before(profile, platform):
        return judge.with_the_fonts_of_before(judge.prefs_of_before(judge.without_the_windows_build_prefs(
            judge.prefs_before_the_finale(real(profile, platform)))))

    monkeypatch.setattr(judge, "_prefs", as_before)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_GPU_PREF[pins])
    assert {surface: got[surface] for surface in held} == held


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_prefs_of_one_build_the_prefs_are_the_ones_of_before(pins, monkeypatch):
    """F374 and its class add prefs with one value for every seed: without them the prefs of every seed of the gate are the bytes of before,
    so no seed became another machine."""
    _with_the_coverage_ladder(monkeypatch)
    real = judge._prefs
    monkeypatch.setattr(judge, "_prefs", lambda profile, platform: judge.without_the_one_build_prefs(real(profile, platform)))
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_ONE_BUILD_PREFS[pins])
    assert {surface: got[surface] for surface in held} == held


#: The fields of the machine's disk, which the profile did not have before.
DISK_FIELDS = ("hardware.disk_size_gb", "hardware.disk_reserved_mib", "hardware.disk_capacity_kib")

@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_prefs_of_the_windows_build_the_prefs_are_the_ones_of_before(pins, monkeypatch):
    """F127, F128 and F176 add prefs with one value for every seed: without them the prefs of every seed of the gate are the bytes of before, so
    no seed became another machine. The two codec prefs are put back as of before F136 too (`judge.av1_of_before`): its
    commit (6ee54375) took the digests of `HELD` again and not these."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real = judge.with_the_ladder_of_before(judge._prefs)

    def as_before(profile, platform):
        return judge.without_the_windows_build_prefs(judge.av1_of_before(judge.prefs_before_the_finale(real(profile, platform))))

    monkeypatch.setattr(judge, "_prefs", as_before)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_WINDOWS_BUILD_PREFS[pins])
    assert {surface: got[surface] for surface in held} == held


#: The `profile` digests of the sets with a pin as they were on main of the 77 before the persona file (K5, 96865cb5): the profile held ONE flag
#: `hardware.accessibility_overrides`, and the file of the persona has it as four fields.
BEFORE_THE_FOUR_FIELDS = {
    "gpu.renderer": "bafe3becd5d969ad4f2377d0595e6ec9e9a5f50709327d5ef3932113d25f1ef7",
    "screen": "9e3cc4c127b0b9b116aa706055334922d485da827d47324f9b106a0b5535799d",
    "gpu.device": "ec1dff03540e652d5e82a2e1a49ecd857e8d0f1f9b1ae7b7a0dbedf997dfdae4",
    "screen.taskbar_px": "dd88eedc0726860132e6f8ca66fd30ed5eac2f687106681d04079fd84ced036d",
    "codec": "8a7ee50ec9dc690c9e6bb82ad5682dc8993abd76e89a76964367c6154ab0b8a6",
    "hardware.concurrency": "d94cb2c7c21402961e0c8c4a5450c3de73275081c07eb98356bba886436781f1",
    "font": "6c8b86958e2436f62c73971ae1bd502bbd6ba735d30f062c756ceac8a095200b",
}
FOUR_FIELDS = ("hardware.reduced_motion", "hardware.reduced_transparency", "hardware.inverted_colors", "hardware.accessibility_theme")


@pytest.mark.parametrize("pins", list(BEFORE_THE_FOUR_FIELDS))
def test_the_profile_of_a_set_with_a_pin_is_the_one_of_before_the_four_accessibility_fields_but_for_their_names(pins, monkeypatch):
    """The `profile` surface of a set with a pin is every field of the profile of each seed. With the four accessibility fields folded back into the
    one flag they were (all four are the same value for every seed of the gate, which this asserts), the digest is the one of K5: only those
    keys moved, no seed has another value of any other field. The generic-family table and the font manifest of before are put back the same way."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real = judge.values

    def as_before(seed, pins="no pin"):
        out = real(seed, pins)
        profile = dict(out["profile"])
        flags = {profile.pop(name) for name in FOUR_FIELDS}
        assert len(flags) == 1, (seed, flags)
        profile["hardware.accessibility_overrides"] = flags.pop()
        profile["hardware.generics"] = judge.GENERICS
        profile["font.manifest"] = judge.MANIFEST_BEFORE
        for name in DISK_FIELDS:
            del profile[name]
        profile["desktop.srgb_output"] = True  # the field went with the pref it wrote; every seed had True
        profile["audio.output_latency_ms"] = judge.LATENCY_BEFORE_ITS_DRAW
        del profile["audio.start_delay_min_ms"], profile["audio.start_delay_max_ms"]
        return dict(out, profile=profile)

    monkeypatch.setattr(judge, "values", as_before)
    assert judge.digests(judge.SEEDS, pins)["profile"] == BEFORE_THE_FOUR_FIELDS[pins]


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_last_changes_of_the_78_every_digest_is_the_one_of_before(pins, monkeypatch):
    """With the changes `prefs_before_the_finale` names taken back, every surface of every set has the digest `HELD`
    had before them: they are the whole difference, and each is one value for every seed or a formula of the panel and
    the scale."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real_prefs, real_values = judge.with_the_ladder_of_before(judge._prefs), judge.values

    def prefs(profile, platform):
        return judge.prefs_before_the_finale(real_prefs(profile, platform))

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        if "font.manifest" in out:
            out["font.manifest"] = judge.manifest_before_the_finale(out["font.manifest"])
        if "profile" in out:
            profile = dict(out["profile"])
            profile["font.manifest"] = judge.manifest_before_the_finale(profile["font.manifest"])
            out["profile"] = profile
        return out

    monkeypatch.setattr(judge, "_prefs", prefs)
    monkeypatch.setattr(judge, "values", values)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system({**_held_before_the_platform_authenticator(pins), **BEFORE_THE_NOISE_OF_ANY_SEED[pins],
                                 **BEFORE_THE_FINALE[pins]})
    assert got == held


@pytest.mark.parametrize("pins", judge.PINS)
def test_with_the_noise_seed_of_eight_put_back_every_digest_is_the_one_of_before(pins, monkeypatch):
    """The render-noise seed is the whole difference: with the one of eight each seed had put back, every surface of every
    set has the digest `HELD` had before. The prefs and the profile of then had the manifest without the localized names."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real_prefs, real_values = judge.with_the_ladder_of_before(judge._prefs), judge.values

    def prefs(profile, platform):
        return judge.prefs_with_the_manifest_of_before_the_localized_names(
            judge.without_the_one_build_prefs(real_prefs(profile, platform)))

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        if "profile" in out:
            profile = dict(out["profile"])
            profile["font.manifest"] = judge.manifest_before_the_localized_names(profile["font.manifest"])
            out["profile"] = profile
        return out

    monkeypatch.setattr(judge, "_prefs", prefs)
    monkeypatch.setattr(judge, "values", values)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(
        {**_held_before_the_platform_authenticator(pins), **BEFORE_THE_NOISE_OF_ANY_SEED[pins]})


@pytest.mark.parametrize("pins", judge.PINS)
def test_with_the_coverage_ladder_put_back_every_digest_is_the_one_of_before(pins, monkeypatch):
    """The pref and the profile field of the coverage ladder are the whole difference: with them put back, every surface
    of every set has the digest `HELD` had before. No other value of any seed moved."""
    _with_the_coverage_ladder(monkeypatch)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(_held_before_the_ladder_went(pins))


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_platform_authenticator_every_digest_is_the_one_of_before(pins, monkeypatch):
    """The fields and the prefs of F447 are the whole difference: without them, every surface of every set has the
    digest `HELD` had before. No other value of any seed moved."""
    _with_the_coverage_ladder(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(_held_before_the_platform_authenticator(pins))


@pytest.mark.parametrize("pins", judge.PINS)
def test_every_value_of_a_seed_is_held(pins):
    """Known-bad: a draw added to the network's stream or taken out of it, a row of a table re-weighted, a seed masked
    to 32 bits in one more place, an int that becomes a bool."""
    got, held = judge.digests(judge.SEEDS, pins), judge.on_this_system(HELD[pins])
    moved = sorted(surface for surface in got.keys() | held.keys() if got.get(surface) != held.get(surface))
    assert not moved, (
        "%s: the %s of at least one of %d seeds changed, so a seed in use comes back as another machine.\n"
        "`python tests/_every_value_of_a_seed.py against <checkout of main>` says which values.\ngot %r"
        % (pins, " and the ".join(moved), len(judge.SEEDS), got))


def test_a_change_of_one_row_of_a_table_moves_that_field_alone_on_the_seeds_of_that_row(monkeypatch):
    """One row of the thread table, a processor family's, loses its 8. The seeds that had that family and 8 threads
    get another count, and nothing else of theirs moves but the prefs that carry it; no other seed moves at all."""
    from invisible_core._fpforge import generate as generator

    family, seeds = "gen9-coffeelake-gt2", range(300)
    before = {seed: judge.values(seed) for seed in seeds}
    table = generator.TABLES["threads"]
    row = next(key for key in table.options if key == (judge.json.dumps(family),))
    without = replace(table, options={**table.options, row: tuple(o for o in table.options[row] if o.value != 8)})
    monkeypatch.setattr(generator, "TABLES", {**generator.TABLES, "threads": without})
    after = {seed: judge.values(seed) for seed in seeds}
    moved = {seed for seed in seeds if after[seed] != before[seed]}
    assert moved == {seed for seed in seeds
                     if (before[seed]["hardware.cpu_family"], before[seed]["hardware.concurrency"]) == (family, 8)} != set()
    for seed in moved:
        assert after[seed]["hardware.concurrency"] != 8
        assert {surface for surface in before[seed] if before[seed][surface] != after[seed][surface]} == {
            "hardware.concurrency", "prefs", "prefs on Linux"}


def test_the_judge_sees_one_value_of_one_seed_change_its_type(monkeypatch):
    """A digest that a real change does not move holds nothing, and this is the smallest change there is: 1 where
    there was true, for Python the same value, on one seed of three."""
    before, generate = judge.digests([0, 1, 2]), judge.generate_profile

    def altered(seed, pin):
        profile = generate(seed, pin=pin)
        return replace(profile, dark_theme=int(profile.dark_theme)) if seed == 1 else profile

    monkeypatch.setattr(judge, "generate_profile", altered)
    after = judge.digests([0, 1, 2])
    assert [surface for surface in before if before[surface] != after[surface]] == ["dark_theme"]


def test_every_surface_that_is_not_a_constant_tells_seeds_apart():
    """A surface that is the same for two sets of seeds would be held by a constant; the constants are declared, and
    so is a field derived from constants alone."""
    constants = set()
    for f in judge.REGISTRY.fields:  # parents first
        if f.declared.kind == "constant" or (f.declared.kind == "derived"
                                              and all(p in constants for p in f.declared.parents)):
            constants.add(f.key)
    one, other = judge.digests(range(0, 20)), judge.digests(range(20, 40))
    assert not [surface for surface in HELD["no pin"] if surface not in constants and one[surface] == other[surface]]
