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

The output latency of the audio device is drawn from the seed (22, 32 or 42 ms, where it was 20 for every seed), and the profile declares the two
bounds of the start delay (`audio.start_delay_min_ms`, `_max_ms`, the same for every seed). The surfaces that moved for it are `prefs`, `prefs on
Linux`, `audio.output_latency_ms`, the two new fields and the `profile` of the sets with a pin; the tests of before put the latency back at 20 and
take the two bounds out, and find the digests of before.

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
        "prefs": "199d036c9b06713fdd241cb683e234345362c219e75e7ce9e0329f32d4033f03",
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
        "audio.output_latency_ms": "bb4600c3ee9a60101068923089da284438ef4ac9383165b6be950af807a2e68f",
        "audio.start_delay_min_ms": "3c2d7c4352a91194282eb1e4acee807d76cb171db4315c84814a282ea3fadc96",
        "audio.start_delay_max_ms": "2cb7d92677dd20a4210efc759d345e4811b4671b7de3f49e0b44150921dc3f24",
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
        "prefs on Linux": "597b7201fbc13306facfd62610bf39f4db97b4009dd2cc3a9d4bc469d2783df9",
        "cookies": "6f92d2f91ce7ae4e86499fed148743acbe41dfb36b79c899a589ec5d93ae8292",
        "hand": {"linux": "76f5f15817c0c47f5036064af81764eec52619118c09a419f614c76c83323f99",
                 "win32": "c08dcd084f1412e20a33249e34e87af07a31dd99603dc64a3fcd94436de9deaf"},
        "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
        "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
    },
    "gpu.renderer": {
        "prefs": "a862bd14033f9a7b994b53dddf282ff74154429dc415eba5167655eaa827117c",
        "profile": "46fd5221e0fda6eb4fad7e6cfa2a54d457abf1b9c7d37635c9b14f39a381560a",
    },
    "screen": {
        "prefs": "311a33106d28829b4cb36220a94ca0ecc11891b69f023ebd3710985620e3cf88",
        "profile": "2cfc70b25404ffad54defbc2fa2339dc5e8bdecf5cb3be8203a31a658a8eca41",
    },
    "gpu.device": {
        "prefs": "dd860be2a85ee58f28b9c4ea5829fb586b71595cfb4915857fa3438e05086c2c",
        "profile": "770318437e711dfe186a04c5d4d0f4caf4687d540f78215f849cb23b0cbbf66d",
    },
    "screen.taskbar_px": {
        "prefs": "e3b04ee6d4f1edda35e63f403280141220344d59fd8cc750ed7646beefc8230d",
        "profile": "b92d794f0674f758d8327036d0b95288173eb332e5ec523aed996d36e93a1afd",
    },
    "codec": {
        "prefs": "05e1b738e580ddbfe692d918aa4e75b4438b09a86b6cdbe13ad4a6d14538dbdc",
        "profile": "5051311952d5dfd3f87647fe140d8ae00dc951a211d0f0205053c084571a4d7b",
    },
    "hardware.concurrency": {
        "prefs": "076a209b74955f121b098517c084026566e3ef9dcab0153412c6127eca427549",
        "profile": "de8d7dc85d4f3b73247fc13c5699d777b5650f000eda756fbc58978b9591fc94",
    },
    "font": {
        "prefs": "ff0be06005c4910ee819c2783dd119a233b70dbe48887d23f3e1e0dbe5be2cf2",
        "profile": "78b014a1c9ee93417966d0d05bd728dc4d569776b252e35ae1dc80ac16e4be7b",
    },
}

#: The same with no pin over 200,000 seeds. The suite does not take it: `python tests/_every_value_of_a_seed.py wide`.
HELD_WIDE = {
    "prefs": "2938206bdbb24e3615bf6ed1f53a5a9f9bb02d91328cca3e99c8d581e39d0b9d",
    "seed": "932fbcd6d0a0af014bc7dd23eb060ab7841a102fcd7405a222480c2e811ffa41",
    "gpu.persona": "c39331e2a93f57d10eddb914fd45f25f9d67f0d0256f42da33144a46e302375e",
    "gpu.vendor": "b56fcb3b96bf0e9d84028e362a033c2eaa33000e1aaf334a2b7cee054cea36ba",
    "gpu.renderer": "ebce370ac6131a553cb3a22874dfafc7e5c5a3fc0bb6211782dd1e8f28cf8e37",
    "gpu.device": "48e381dd3d9bffcb114c9134cb2dba8ef595007965a57262f951fac320710465",
    "screen.panel": "ceb8ec6b40b29de1fdeae1a46b034a78de3fde932525ba30be1391c7b2810408",
    "screen.width": "e14c3e02ffd57a4fb680682e7e2beb455ff5b4868b85f839236c94741774bb3d",
    "screen.height": "a5b9ea1153ec4b495d0919f03b32a4a88b5a7fc62988f9cc9efdddd802cd5f9a",
    "screen.dpr": "6a0bb74c8bcbf0af8c2bf3440abd368b655f228b2694ae189058f002eebfb912",
    "screen.avail_width": "e14c3e02ffd57a4fb680682e7e2beb455ff5b4868b85f839236c94741774bb3d",
    "screen.tier": "96af8e357e5fc21cbd6b406c294621fc082027391c4382c884ed12761a6dc958",
    "screen.refresh_hz": "5ed962c37d022eb866a5103891aa9e27e0f12465fc301a0aa5afde6917dcaaa5",
    "screen.color_depth": "f05407f535aec80a1a9cde30c6399be843830647333932c287bb06e4b5ee9589",
    "screen.taskbar_px": "847d954b6c04780e3050ef33329c1aac4838da18fad3c8bc26b45a8732b031b0",
    "screen.avail_height": "a90266458628a317ffc0d2f636db35691efda468edf921a5b5ae3546f052ef16",
    "hardware.cpu_family": "2741c120ff8b6cb15bcb52e99575fdd6995347159101fc335fe5bfc64c70ba50",
    "hardware.concurrency": "ed71f51a16da714f6b43c6ed48465f25cc131b1e5a716a16f371e3921a6c0efa",
    "hardware.storage_quota_mb": "f7e8c6d3d09cd718451b12c4be01cd3d8515cff8ece83413ee94bc0606ddffc6",
    "hardware.max_touch_points": "722a88d14d9413d03d77107de9d32c5f18014998f338b727c1e5caf5e616629e",
    "hardware.voices": "58c4b1c3d68ce69a28adc3417a603c63bdaac582cd85c69fa315b932328f22c8",
    "hardware.fake_media_devices": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "hardware.media_enumeration_ms": "aa37652f063c1b70051c42331750b9edb872c631d7678755c8d3606ee17db029",
    "hardware.storage_enabled": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "hardware.reduced_motion": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "hardware.reduced_transparency": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "hardware.inverted_colors": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "hardware.accessibility_theme": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "hardware.generics": "06edf70efc65ec334998e9b5027fb9f59d8dbbe51816e70bb31fae6f9864e04d",
    "audio.sample_rate": "db37c23576b613da674332f9dd7d6ee02698bb0352c011c2771cad5d8888725d",
    "audio.output_latency_ms": "51deb7a2e8b954e5c933aa1699a2b32e4dc34f74216fa0a466edd4d7b9701c8c",
    "audio.max_channel_count": "4abd52b63f2dfd4c3b9507da49d5d63dfb54f1f5315f699a2bdcf13c8ea5a291",
    "codec.av1_enabled": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "codec.webm_encoder_enabled": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "codec.mediasource_webm": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "codec.mediasource_mp4": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "webgl.msaa_samples": "9b7f95e5c7d89f76611761f8f4f563cf06cefeee2a82149ffc90366922766596",
    "webgl.render_noise_seed": "7333c3ed699f04fedb028f5a093effe7b9b17f535b481f342ee392503393f98b",
    "font.ui_family": "8db34b6699e435c48c63fa4008c76e09ec7a1902eb626926bff77a1a3d35a748",
    "font.ui_size": "0150fd53ed94bd7cf476dbd78dd90cf5b5a431826a0be7a0d8fb3dac77d80de7",
    "font.dialog_family": "ce9ab6df3d47d4950546f80053567722f3e422bca50107d0299941c7702aaf30",
    "font.monospace_size": "86a782947fe1ac782b13c198ea3ccf000a82ce0554a86919d0e0aad644228976",
    "font.manifest": "4cf954dd190ec6dd3059df341995001bb6456bc3a077db827fbec923ea5b4aeb",
    "font.cleartype_gamma": "4e4dcf33be32e5710c554aea901f1d965c7e71b168638967b9a3407070d69ab0",
    "font.cleartype_contrast": "c8ba170f9337f6287abe031418c9520a37f4be04db0284c6b44b92f240909aa8",
    "font.alpha_ladder": "94d082b9e224322bdfb5e737582d9d5f675f1a8ed65af57629213add5117e894",
    "font.cleartype_level": "c8ba170f9337f6287abe031418c9520a37f4be04db0284c6b44b92f240909aa8",
    "font.cleartype_pixel_structure": "c194efca74fdc4d1ede1d325665b0715c3be17c3c46375cc905e56a9010d909c",
    "font.cleartype_rendering_mode": "722a88d14d9413d03d77107de9d32c5f18014998f338b727c1e5caf5e616629e",
    "font.freetype_gamma": "52fdc36183538cea8cf88d473e5f71c512627048d9284bd33e8af0f27c397a18",
    "font.freetype_contrast": "c8ba170f9337f6287abe031418c9520a37f4be04db0284c6b44b92f240909aa8",
    "font.system_text_quality": "482ac9cce1d29d15911c40916279c97c1683992cb9c728adbb63e6e9186539ee",
    "desktop.text_scale": "c8ba170f9337f6287abe031418c9520a37f4be04db0284c6b44b92f240909aa8",
    "desktop.overlay_scrollbars": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "desktop.scrollbar_style": "482ac9cce1d29d15911c40916279c97c1683992cb9c728adbb63e6e9186539ee",
    "desktop.scrollbar_size": "f281ecf7a88b33ae68443b6785ec563b59feaf6463ff41a1d587cb2fd191be77",
    "desktop.drag_threshold": "7a7119ce121549362b1f300919ebe24fdaf47c7ed84eac9c5d925548d97ac2bb",
    "desktop.scroll_to_click": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "desktop.document_colors": "722a88d14d9413d03d77107de9d32c5f18014998f338b727c1e5caf5e616629e",
    "desktop.select_styling": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "desktop.word_select_eats_space": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "desktop.srgb_output": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "desktop.os_client_certs": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "desktop.theme_accent": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "desktop.hour_cycle": "722a88d14d9413d03d77107de9d32c5f18014998f338b727c1e5caf5e616629e",
    "desktop.select_on_focus": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "desktop.palette": "e5dc0ffec2fa3146fca76cd719bf8462f0c2c2d65ce3a9ec6f6d04f2ed05a7b4",
    "windows_version": "9bf5a892eac5e9c99544f94e594ffef2ec1446dc45745c1ace38672265914dc6",
    "dark_theme": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "branding": "dcadc1e4390b538f473946443bf9fdb27203af68f873891d78ae63307bbdd366",
    "browsing_history": "b69f2a85e20da202d354cf93a96cb08404a2c21bff01c298e12948cb9873f80f",
    "prefs on Linux": "52a9cd58c7d767e2df36bc4ec5c88e0a31a874a944fea9f6468c667609d75161",
    "cookies": "dd3b4c07927d7fd1353a6da70008eacb9f6bfb667b37874d38ad20a4e73938dc",
    "hand": {"linux": "b78eac70f35f3fb4836d67af4a4d104ae7ef4fbd970b6f70c107ab2011c2f6af",
             "win32": "5331238900e761b1accf883809d191c3d4c344bad9e48140ac0dcbeb5e21a0b6"},
    "webrtc": "13858a423280cd938bb8e1fe7499382ed861854666c9e705d4cc9a9b8a061c46",
    "geoposition": "86818f0986ad085ce982335b2e5132c67bde0ea93796acfad9cf3fc2a003e402",
}



#: The same two surfaces over the 200,000 seeds of `HELD_WIDE`, as the wide judge of CI gave them before the GPU pref (main of the 77, `1495820^`):
#: `python tests/_every_value_of_a_seed.py wide-as-before`, a step of the wide judge, puts the three back and finds them again.
BEFORE_THE_GPU_PREF_WIDE = {
    "prefs": "3069f50e110623f76f54f1fade4b9c611694c6498f4eafacd45e1b54fd6d1717",
    "prefs on Linux": "e58c1eafa855c6098b78021c3482f4e02e3584856587789ff06cc30002e2d77d",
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


#: The digests of main for what #419 does not touch: the hand, the WebRTC network and the position, over the 2,000
#: seeds of the gate and the 200,000 of `wide`, taken on main's code (7e81d82), the hand's on Linux and on Windows.
MAIN = {
    "hand": {"linux": "76f5f15817c0c47f5036064af81764eec52619118c09a419f614c76c83323f99",
             "win32": "c08dcd084f1412e20a33249e34e87af07a31dd99603dc64a3fcd94436de9deaf"},
    "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
    "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
}
MAIN_WIDE = {
    "hand": {"linux": "b78eac70f35f3fb4836d67af4a4d104ae7ef4fbd970b6f70c107ab2011c2f6af",
             "win32": "5331238900e761b1accf883809d191c3d4c344bad9e48140ac0dcbeb5e21a0b6"},
    "webrtc": "13858a423280cd938bb8e1fe7499382ed861854666c9e705d4cc9a9b8a061c46",
    "geoposition": "86818f0986ad085ce982335b2e5132c67bde0ea93796acfad9cf3fc2a003e402",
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
    three, the prefs of every seed of the gate are the bytes of before: no seed gives a page another GPU, and no other pref moved."""
    real = judge._prefs

    def as_before(profile, platform):
        return judge.gpu_pref_as_three(real(profile, platform))

    monkeypatch.setattr(judge, "_prefs", as_before)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_GPU_PREF[pins])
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
        profile["audio.output_latency_ms"] = judge.LATENCY_BEFORE_ITS_DRAW
        del profile["audio.start_delay_min_ms"], profile["audio.start_delay_max_ms"]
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
