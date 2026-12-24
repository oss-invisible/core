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

The prefs moved once more for the 77, for the seeds whose scale is 1.75, 2.25, 3.5 or 4.5: a page lives the scale 60 / apd
(34, 27, 17, 13 app units per device pixel), so `screen.width / height` are the panel in app units rounded to CSS pixels,
not the panel divided by the scale Windows names (6 of the 2,000 seeds of the gate, all 2880x1800 at 2.25: 1296x810 for
1280x800; retail 159.0 at 175%, r14: 1600x1200 reads 907x680). Only the surfaces `prefs` and `prefs on Linux` moved.

The persona file of the 77 moved two things, and `BEFORE_THE_GPU_PREF` holds the digests from before the first: the GPU a page reads
is ONE pref (`zoom.stealth.webgl.persona`) in place of `.renderer`, `.vendor` and `.int_params` (the surfaces `prefs` and `prefs on
Linux` of every set and of the 200,000 seeds of `HELD_WIDE`, taken again from the wide judge of CI, where only these two surfaces moved; a test puts the three back and finds the digests of before, and the wide judge does the same over the 200,000 seeds with `wide-as-before`, so no seed gives a page another GPU), and the one
flag `hardware.accessibility_overrides` is four fields, `reduced_motion`, `reduced_transparency`, `inverted_colors` and
`accessibility_theme` (the `profile` of the sets with a pin; no pref moved for it).

The prefs moved once more for the prefs of the Windows build (F127, F128, F176): the same value for every one of the seeds, so all of
them move and none becomes another machine. Only the surfaces `prefs` and `prefs on Linux` moved, and a test takes the new names out
and finds the digests of before.

The hand moved once more for F331 (the presses of a double click stay inside the double-click time of Windows): the pair
of a double click whose two draws reached 400 ms is drawn again, 64 of the 2,000 seeds of the gate and 8,223 of the
200,000. Against the core before the change, the whole hand compared seed by seed over the 2,000 moves in that pair only;
over the 200,000 the pair was compared seed by seed, and only the digest of the hand moves.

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
        "prefs": "f9789634910decc989898581cc1a1d377182d59d37f61ad965f3f8b9e5b3e2eb",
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
        "hardware.max_touch_points": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "hardware.voices": "e4254b85b91934a487db572876a3b63d3b7c855b5911f5a81d418b0e4b2f27c4",
        "hardware.fake_media_devices": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "hardware.media_enumeration_ms": "66ac82398aaed77b31bcbd08a5fb08f820e2299f2e9efcd536bc7a5cb5a0e945",
        "hardware.storage_enabled": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "hardware.reduced_motion": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.reduced_transparency": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.inverted_colors": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.accessibility_theme": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.generics": "0e7008cc3afd2df227a2fa2336cf1adff8fa03d90f8033f3e7e7c659b5969688",
        "audio.sample_rate": "fcac6aacbf869e12ce3ed558f9e7bdd83098ffe740fcb255adb23e7bbf50121c",
        "audio.output_latency_ms": "f76f0724e9eb15a77bc94437d6b667b72127fcc024c28e357a8b950147602a99",
        "audio.max_channel_count": "b7d6c9a414c5c4eae188ad5ab59b23cd66c5fb44fe1fa22d7f506f0bfccd04c3",
        "codec.av1_enabled": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "codec.webm_encoder_enabled": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "codec.mediasource_webm": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "codec.mediasource_mp4": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "webgl.msaa_samples": "0efa638f6eeb050510eebf2228e6ccd4eb047937ca0b8b47ffbc7412c4097a66",
        "webgl.render_noise_seed": "ff6f3299a0c464a82ae862e2297a47e20cca3883d8d1bde659b3f9c2c03ef13b",
        "font.ui_family": "ce62921e7a1d5a451b981afb391c687b5a5bbd3dd3211be3b0f835a5a0ffdc9d",
        "font.ui_size": "99579d04b268ab80e69b74b02c8b2a8ef390809d58f016dedadc50b0455f082a",
        "font.dialog_family": "1a54fa23f1ee9324c1ca7283fe27931f8446bfb4658c61a2f0616e9e447f4558",
        "font.monospace_size": "f83326e47e6c2b4641a38044266303925c326cadc6bab50785948c0aa23fe16b",
        "font.manifest": "96ac97452402709789313fb0342cc2565c7911c97cc9af87a5ec552cd535e90b",
        "font.cleartype_gamma": "0252f3a9ad2dd2dbc32328495fd0d533c8093151c053517a24a407c2c869e31a",
        "font.cleartype_contrast": "cc9ad5bb37739267b91537021d92beb3e154af050cc37871830b0b5b2d098df0",
        "font.alpha_ladder": "b0aa9c50410c68f050ca27c28b9a58da073d251ae4e59e874b65221915570e06",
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
        "desktop.srgb_output": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "desktop.os_client_certs": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "desktop.theme_accent": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "desktop.hour_cycle": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "desktop.select_on_focus": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "desktop.palette": "65960b25562fad35f3840dde8285dd30568555d417dc0a08c0f312c599152027",
        "windows_version": "cb03ecb334ae9d46220b51a2ef7daf8911a6075b8dd25845b52087c9316a9626",
        "dark_theme": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "branding": "0204f823d5e9e2ffbafe8b33862797b79a59b1ebd7b91348817aaf6e89d75942",
        "browsing_history": "c24054d1806101ac2153c9552c8eac0842b344fe8fa611546d0478e43cd1a68f",
        "prefs on Linux": "417800ee3d6b94b2b3a1b6918adf311125912c3dae27ced8ea68ad64fdce0130",
        "cookies": "6f92d2f91ce7ae4e86499fed148743acbe41dfb36b79c899a589ec5d93ae8292",
        "hand": {"linux": "f6b636935b205e162aca093cd8d50c81eaaa4e3e39173fa90da7feb4afccb7e5",
                 "win32": "918f5d019624c5c5da63aa22e28ab218bebd54794417274b33c35aa7810f0ae0"},
        "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
        "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
    },
    "gpu.renderer": {
        "prefs": "9d1fbf2ab0fce63241a9999c07c26d081d4112f243d4de2b09e99895db676262",
        "profile": "101264e61e55bd0a19db82cbeac1ebc193a33cc81e0da2c327e288b25464758d",
    },
    "screen": {
        "prefs": "2a746d736a5ee731c9be379b7906fea3688534d7ea372ef31398c741eb35af4f",
        "profile": "61299763ef1f32ec86a78d84c0bf0305240f939b76ba88d1999e7ddf0926cfa2",
    },
    "gpu.device": {
        "prefs": "f7ec3c097b66f3a7d6895e5589359e672be69e08edeb5a0ff781f0a535647d2e",
        "profile": "6c072b34f503c7e573e309551cd7fdc4e6d12121b5aba3b417a95456b129509a",
    },
    "screen.taskbar_px": {
        "prefs": "78394132a69d45671cf45775b8de6735577b3e385f54ecd0c6a2f8ecd6500273",
        "profile": "196e19c3e3118190d00fe43fa659b28deee48a84c18fe58dc153b5415dc61f09",
    },
    "codec": {
        "prefs": "517d526d5aec80457f5ba0e8c08a653099790a82ea5308e3cd4f9024e4ea7fb3",
        "profile": "ef1106d930cac53a147bdc46d83bdf50d2da5ed7042435f7a1937db3ea6d9a96",
    },
    "hardware.concurrency": {
        "prefs": "204166061ce0e959843a2a7cde99d3931511905966c6d19b48c79fcf7fedd0b4",
        "profile": "0891ae402493d56f8383245108fd670b0d15a773b4f9f6e94190a53fa1e36ec7",
    },
    "font": {
        "prefs": "e5e51b8416f97b69a0320d9e6e3da654c955c2e4e0a41db7e236249530d2e4dc",
        "profile": "4b05d1b9644c446ca6735cdca22ed1ce7c0ae3c732336b3ee69ababa83b022d5",
    },
}

#: The same with no pin over 200,000 seeds, one digest per surface made of the digests of its intervals of 10,000 seeds
#: (`_every_value_of_a_seed.py`). The suite does not take it: `python tests/_every_value_of_a_seed.py wide`, or the pieces
#: of CI. These, the ones below and `MAIN_WIDE` were one sha256 over all the seeds: they were written again from one
#: computation of the sha256 of every seed that gave, for each surface, both the digest held before and the one held now.
HELD_WIDE = {
    "prefs": "86b27670647098637a469458fb490a418bb0ad137d5026104b421a54cbd7f6b7",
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
    "hardware.max_touch_points": "b6538a393ef74feb290bda8eb5154c628f0763b295ad6bd33d60206313744dc6",
    "hardware.voices": "51f6f09f9cb26d382a0b19722195f302da3f8b2a83b62da0b462a73557b6df4c",
    "hardware.fake_media_devices": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "hardware.media_enumeration_ms": "ef84bebc4cc59824585380e2adfe5fe91e530a4b42058abe69f5eb126be93493",
    "hardware.storage_enabled": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "hardware.reduced_motion": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "hardware.reduced_transparency": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "hardware.inverted_colors": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "hardware.accessibility_theme": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "hardware.generics": "ae6b4a60232ec94607e26286572b6f3a58aaaa920ae423fecb905d2a7a779f80",
    "audio.sample_rate": "cfc98d2823b90f6f3b21ae27f1772577de8820434223ed1573193d3e9138d4ac",
    "audio.output_latency_ms": "2be1aed2aeaabf386d98b911efddd0c18ee9e6a3988bba2771acc05c8ac6a3c6",
    "audio.max_channel_count": "567906323e5631e85be7c0cdf3e295163bbca8a942334941ab46d4d80581f000",
    "codec.av1_enabled": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "codec.webm_encoder_enabled": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "codec.mediasource_webm": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "codec.mediasource_mp4": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "webgl.msaa_samples": "802855626a1282270f032414bc4fb957ccef55946aac967d1e88bb60332c5790",
    "webgl.render_noise_seed": "8b2d075e7e5aba4c4ea4318073a8f8b36be9b944c8fd53c5a645ea3ecd0579e8",
    "font.ui_family": "e5f5c9a2a37870d11f39379bda7dbdcb8667eac545dac3fdb9bbccaa6802b746",
    "font.ui_size": "e2f64b8f9d0bd49d9f0630de66a409815042e66e7cfca74b2bbe91f94bdb1f26",
    "font.dialog_family": "52c7cd81816382068260e813ea3ce95d2c162243cdeb66c12899c75ce4f58707",
    "font.monospace_size": "b20ea40003e61bafde13e0ae2e741a583f49a7136be94790d4ee94cf4f927cdd",
    "font.manifest": "812db90d43c98d4995d8ee9d11b626c27aeb4a0e6f90fdfac72af7ccdca0ff57",
    "font.cleartype_gamma": "d7d5fd9b031be26598433fa1214f64b34bda813e937146a88966519a8a77d13f",
    "font.cleartype_contrast": "b47b661a6d43657b45235f22b545e5377913fbe63c2c16f47ff8988965f490f9",
    "font.alpha_ladder": "d5825b005b10044f86eff8c7d154059b947162ba432a1be1462349b2f690320e",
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
    "desktop.srgb_output": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "desktop.os_client_certs": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "desktop.theme_accent": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "desktop.hour_cycle": "b6538a393ef74feb290bda8eb5154c628f0763b295ad6bd33d60206313744dc6",
    "desktop.select_on_focus": "7be1dc51acf0c552c245c02a5637ebccf710a0a682b9410bfa0088061be5e789",
    "desktop.palette": "36a319b6f15973a6834bf5a640c7d50fdc1683e8689249b770f78eec67ea3d99",
    "windows_version": "a473dfa8c991bdce416cb94cc765cf567b41c34a38e24e42cfc93e48c56f5226",
    "dark_theme": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "branding": "8e8f7cb22bb74fd2cdc47679dacd81a91ed905819b6601f6e78f578d4d107175",
    "browsing_history": "fcac8b9794bd62a87bfcfc76a1220d4c8b0823fb336228f5e4b2f2c92a7083f5",
    "prefs on Linux": "3adbb30e1be7f58bf63dbcc6b8dd0324417513780db96a9fab59586b8df3afeb",
    "cookies": "a63e742318a8a1fe784e1849f637eb326209d9532b0ee1a6c31f87376a17ba65",
    "hand": {"linux": "cc23444c2bead5b2781a6280fd7a4c725b6a83fb97a0b0c20d3614f8544efe4a",
             "win32": "9b33101ebe15f42dfefce9b4a54dcbabb1516a2958b7eaa73e9cd843af48cabd"},
    "webrtc": "5b67625f0f060f1eca871d959e63dfc6a275e20917b472e924fc03ff2230796b",
    "geoposition": "b49184c43b92a2b312aa57f800a2f67ff846737ba9359f12db135b87f462236c",
}



#: The same two surfaces over the 200,000 seeds of `HELD_WIDE`, as the wide judge of CI gave them before the GPU pref (main of the 77, `1495820^`):
#: `python tests/_every_value_of_a_seed.py wide-as-before`, a step of the wide judge, puts the three back and finds them again.
BEFORE_THE_GPU_PREF_WIDE = {
    "prefs": "e7739c0b9f941f3c3481099b84e3b987d385cbd9a23356549c675a7fae277931",
    "prefs on Linux": "376554af613d70b40c9456b8c56e6021ea10454b69f2f0d5239b3d825e7859b7",
}

#: The `prefs` digests of each set as they were before the GPU a page reads became ONE pref (`zoom.stealth.webgl.persona`, in place of `.renderer`,
#: `.vendor` and `.int_params`): the same prefs but for that name, which a test below puts back to find them again.
BEFORE_THE_GPU_PREF = {
    "no pin": {"prefs": "eafb0ac36d1d9fa3b3ed49b8908aad1b9dbf0e779d19a5abd2cc74760658b704", "prefs on Linux": "23f62bd768d0b13e929932df88e4393e33ac14839aa3a78db9bf731b6be12de3"},
    "gpu.renderer": {"prefs": "30979d976852bd57340e0e70f53972e4e610299b87a105f0e8174d871b7d6d86"},
    "screen": {"prefs": "f7bf13c3db7837e9ee128ecdff7aa8c6349321bce4733fe326f09d51c167cc9c"},
    "gpu.device": {"prefs": "926d18e22afa435aca1fd6e7aadb2e583d9909ba8ce5067c5d8e732788799d91"},
    "screen.taskbar_px": {"prefs": "4d2c557339a1250390eeabbcab37ad562c6dea9af9f00ae700b2adb4ff6b444b"},
    "codec": {"prefs": "d41e1c4abb4c22082c8cc91a32f64ceb986a0aae7d75402f2e81f6c6ffd9329c"},
    "hardware.concurrency": {"prefs": "c59878b821a515dc5e2ef2e098a52a02e837c758e35c57f3bb6099dbce5686d0"},
    "font": {"prefs": "14266631e48d62c1f214c5363401b0723fca4c05b53b9ced7ae4b2a2eec257da"},
}


#: The `prefs` digests of each set as they were before the prefs of the Windows build (`judge.WINDOWS_BUILD_PREFS`: F127, F128, F176).
BEFORE_THE_WINDOWS_BUILD_PREFS = {
    "no pin": {"prefs": "88d302bd8dc75bf0b794ab190d49c8015a56aec5e22bf0499d1882662eb8d156", "prefs on Linux": "fa94d438d6170c652407eb38c310685df86dd68f529a25608fd305a4b280f684"},
    "gpu.renderer": {"prefs": "67a55ab93deabdb9ccf8cb1350c37c946a56451c32a129211fd8b91f115346ab"},
    "screen": {"prefs": "6ab1887606123c902a8253d6cd72141130967ae8fe1dfc801fbebc73d43e3559"},
    "gpu.device": {"prefs": "f9247619f6bd37355563a2764f7fb730c19e6cb89847a212fc09bb214cde1c91"},
    "screen.taskbar_px": {"prefs": "ee1bb26978c08be8ad1073a4dca3c8a1fb1673301f057bc9cb747ba26c387667"},
    "codec": {"prefs": "6eb1cf49c228d8562de988a1e204183473670d50313893a0483faa1390176f4f"},
    "hardware.concurrency": {"prefs": "34a3c32b3b15c80efc0549ab6c33bce49b2969f192189f74d0474268e8f6fee0"},
    "font": {"prefs": "28d54d8bf24e41115eda17ac3b4981844fa2e23d45b829d0f350f3de89c3643b"},
}


#: The digests of main for what #419 does not touch: the hand, the WebRTC network and the position, over the 2,000
#: seeds of the gate and the 200,000 of `wide`, taken on main's code (7e81d82), the hand's on Linux and on Windows; the
#: hand's were taken again for F331.
MAIN = {
    "hand": {"linux": "f6b636935b205e162aca093cd8d50c81eaaa4e3e39173fa90da7feb4afccb7e5",
             "win32": "918f5d019624c5c5da63aa22e28ab218bebd54794417274b33c35aa7810f0ae0"},
    "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
    "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
}
MAIN_WIDE = {
    "hand": {"linux": "cc23444c2bead5b2781a6280fd7a4c725b6a83fb97a0b0c20d3614f8544efe4a",
             "win32": "9b33101ebe15f42dfefce9b4a54dcbabb1516a2958b7eaa73e9cd843af48cabd"},
    "webrtc": "5b67625f0f060f1eca871d959e63dfc6a275e20917b472e924fc03ff2230796b",
    "geoposition": "b49184c43b92a2b312aa57f800a2f67ff846737ba9359f12db135b87f462236c",
}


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
    three, and without the prefs added since, the prefs of every seed of the gate are the bytes of before: no seed gives a page another GPU, and no
    other pref moved."""
    real = judge._prefs

    def as_before(profile, platform):
        return judge.gpu_pref_as_three(judge.without_the_windows_build_prefs(real(profile, platform)))

    monkeypatch.setattr(judge, "_prefs", as_before)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_GPU_PREF[pins])
    assert {surface: got[surface] for surface in held} == held


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_prefs_of_the_windows_build_the_prefs_are_the_ones_of_before(pins, monkeypatch):
    """F127, F128 and F176 add prefs with one value for every seed: without them the prefs of every seed of the gate are the bytes of before, so
    no seed became another machine."""
    real = judge._prefs

    def as_before(profile, platform):
        return judge.without_the_windows_build_prefs(real(profile, platform))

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
    keys moved, no seed has another value of any other field."""
    real = judge.values

    def as_before(seed, pins="no pin"):
        out = real(seed, pins)
        profile = dict(out["profile"])
        flags = {profile.pop(name) for name in FOUR_FIELDS}
        assert len(flags) == 1, (seed, flags)
        profile["hardware.accessibility_overrides"] = flags.pop()
        return dict(out, profile=profile)

    monkeypatch.setattr(judge, "values", as_before)
    assert judge.digests(judge.SEEDS, pins)["profile"] == BEFORE_THE_FOUR_FIELDS[pins]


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
