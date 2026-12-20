"""Every value a seed gives is held, so that a change of the generator moves only what it says it moves.

A seed is one machine: a profile directory, a cookie jar or a seed somebody wrote down has to come back as that machine,
value by value and type by type. These digests hold what the core makes of 2,000 seeds, with no pin and with a pin of
every kind, one digest per declared field with no pin. What a surface is, and why its values but the hand's are the
same on every host, is in `_every_value_of_a_seed.py`. The machine, the prefs and the cookies were taken on the generator of #419,
which moved every seed once; the hand, the WebRTC network and the position are main's, which #419 does not touch. The
hand is read whole, and the last bit of its floats is the libm's, so its digests are one for each system the CI runs.
The field `windows_version` (#419) came in later and moved only the `profile` surface of the sets with a pin, which
holds every field of the registry: `BEFORE_THE_FIELD` holds their digests from before it, and a test takes the field out of
the profile and finds them again. The field `screen.avail_height` was then corrected (the height less the taskbar at the
scale, as the engine is given it, and not less the CSS pixels of the taskbar): it moves the seeds with a scale other than 1,
the surface `screen.avail_height` and the `profile` of the sets with a pin; the test puts the old value back as well.

A red here means that a seed became another machine, and `python tests/_every_value_of_a_seed.py against <checkout of
main>` says how many seeds, and in what. A change that moves seeds on purpose takes the digests again in the same
commit, and says how many seeds move and why.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import pytest

import _every_value_of_a_seed as judge

pytestmark = pytest.mark.unit

#: {pin set: {surface: sha256}} over the 2,000 seeds of `judge.SEEDS`.
HELD = {
    "no pin": {
        "prefs": "12d04ed36b9f4d6e5b8f0f16d4a9f0d78231148b0a0e895de1da59c19f93eb48",
        "seed": "add9cf75d598115ecd2ff06d8653b9d33397dceec7e60401fc894067679747b6",
        "gpu.persona": "86b80d35af6cf04aec611df1714eca0389e52359efbdd79b0ac01c680397c8ea",
        "gpu.vendor": "9f16e7664ce9799ede3a22ad5faf2f24914974eb90176f4701caf4039c24323d",
        "gpu.renderer": "413147f3c7fa990cc2ad3e9fb433a3a2b48e713387750cab575e1af079f563ef",
        "gpu.class_tier": "151dcac34aee5440cb699b9c381a03c95ccc4d493028da37e9546e1258621b90",
        "gpu.device": "554872c42072149a9cab90a73e3965f4c646a4a1edc1ee49be2cd206fe30ad78",
        "screen.panel": "8954d05f5db489b0b6d6ac8bed92760b81455725304baccac42a897046b79aa5",
        "screen.width": "6b9629193a4b09d5d360b7ec90c8f6ef7566d6a65ede0146b46cbbf0c9c76f73",
        "screen.height": "a8f59e067a9ffac1857a88844d145a7600012c4f4739c61a35be246d541ae7ed",
        "screen.dpr": "ed47281c715928a3aed648dff7403d024b1af052d4ea7b307572865ace67901d",
        "screen.avail_width": "6b9629193a4b09d5d360b7ec90c8f6ef7566d6a65ede0146b46cbbf0c9c76f73",
        "screen.tier": "b67ff584b512a3c8976a944699c65bc3db453acccaf13f20b757110fac8982ca",
        "screen.refresh_hz": "112289dc0cd2a47b79f67a37146b45eba93c0ebf023d3e0ca1a2be8bbb346a59",
        "screen.color_depth": "1cf27c04afdb71ebe40d45d404455fc0d1f55e79d2abc4f8bc2a5d1a3dfa67d9",
        "screen.taskbar_px": "2f41011fec5c74d1a5e0c619c53889b852da54478f1f6b19a51454a3b07b2dbb",
        "screen.avail_height": "81ee3774c020396a1e1ff2b52e96b99162e4f31560c7a4ae62316411d0c3d89b",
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
        "browsing_history": "f79c11fa606b0a4e094356492b8802469cdff55e6615f136ff22d3aeb42827cd",
        "prefs on Linux": "ac6477ffc5b5a8f8618a656308c837e35dd0f155fa700c55a8013cc314a08240",
        "cookies": "d41e5fc489427d206019db37e593f03d750cb64108ffed9b2ac9f053487e2d14",
        "hand": {"linux": "76f5f15817c0c47f5036064af81764eec52619118c09a419f614c76c83323f99",
                 "win32": "c08dcd084f1412e20a33249e34e87af07a31dd99603dc64a3fcd94436de9deaf"},
        "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
        "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
    },
    "gpu.renderer": {
        "prefs": "2f67a9bebf7bc4c96a1b001628dadbaf76d1f2ee5ae710f049c1276834cdfb0f",
        "profile": "8c571d0fc1a22e3ec3827868c790e46276ba511137c4e961b127934745a62c3c",
    },
    "screen": {
        "prefs": "6ab1887606123c902a8253d6cd72141130967ae8fe1dfc801fbebc73d43e3559",
        "profile": "f4859bff5b41f97f84999346945e2c44c3efaaf7ac24d325bfd8954d83ac0a85",
    },
    "gpu.device": {
        "prefs": "93b06b44994383a4d0d49bc227b96ede50a124f90bb59f24b9e0e9c1589cbbe8",
        "profile": "50333a7b8b271a95fb797d319b060064e8936682fe286f11b73cbcb67748b394",
    },
    "screen.taskbar_px": {
        "prefs": "701477534481a5c4bcfee8acadb067d39eb06a7264a3b78a45b581a1be4146f8",
        "profile": "b62366779f0c97387da1cb513952d6cef7e084e242c02d45628d82939e17a446",
    },
    "codec": {
        "prefs": "b444283c9b85ef9324bd52430b54273aec5b9d4756fb6e8f5802d25ddf9e8834",
        "profile": "384d5cc2f2cd04741e6106a9b2fdaef81ddaf0d0ef3591656f60e713149860d8",
    },
    "hardware.concurrency": {
        "prefs": "be894c30c2d6fccbd810053a501ccfa8ecf60be746744617125538f473301bcb",
        "profile": "7a1b020d1f2b911c659bd88761b7fa9d111f8c0f4117384c037e83f07a3dc832",
    },
    "font": {
        "prefs": "b1be97d0898781854a6fd9c1a17182a4e3c1033f30a312c3b9e7947cad5addeb",
        "profile": "c82930a927e0828958d371f3e4820d8369d4e6c06d056046afa75f0f73180bea",
    },
}

#: The same with no pin over 200,000 seeds. The suite does not take it: `python tests/_every_value_of_a_seed.py wide`.
HELD_WIDE = {
    "prefs": "0b863383df7dab01966cb94c941036a0cc7f3d7b44d25a8da194b03941702e8d",
    "seed": "932fbcd6d0a0af014bc7dd23eb060ab7841a102fcd7405a222480c2e811ffa41",
    "gpu.persona": "c39331e2a93f57d10eddb914fd45f25f9d67f0d0256f42da33144a46e302375e",
    "gpu.vendor": "b56fcb3b96bf0e9d84028e362a033c2eaa33000e1aaf334a2b7cee054cea36ba",
    "gpu.renderer": "ebce370ac6131a553cb3a22874dfafc7e5c5a3fc0bb6211782dd1e8f28cf8e37",
    "gpu.class_tier": "ffc13fbcec009fcf272b801bbd675ef7736d31f8968a995e4cd83fdfdcbf6461",
    "gpu.device": "48e381dd3d9bffcb114c9134cb2dba8ef595007965a57262f951fac320710465",
    "screen.panel": "8f0bdb21b9cd340b96285b936bb7572b1c6a105a82e7dce2d2540575a6271325",
    "screen.width": "9513776e99fea678d7b36794866401ffc316b9751df0f9eb41038ee0c32f0443",
    "screen.height": "903142cbbb6ea91a33c27290708f401888b47952c4ef9b73fb0929dd70ddd943",
    "screen.dpr": "e1cd23c714c9f943f46b4995d6411f873af76a51fddf3ca8958dfcd2fe9180d4",
    "screen.avail_width": "9513776e99fea678d7b36794866401ffc316b9751df0f9eb41038ee0c32f0443",
    "screen.tier": "4656e652be983b6a3181c14a68d998112980c8340f0231a54578892bd482fe52",
    "screen.refresh_hz": "5ed962c37d022eb866a5103891aa9e27e0f12465fc301a0aa5afde6917dcaaa5",
    "screen.color_depth": "f05407f535aec80a1a9cde30c6399be843830647333932c287bb06e4b5ee9589",
    "screen.taskbar_px": "847d954b6c04780e3050ef33329c1aac4838da18fad3c8bc26b45a8732b031b0",
    "screen.avail_height": "800f6b8ae21c442227af3a8742f93ee9505b237413bbb732f6801701123c8279",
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
    "browsing_history": "ca41ffc829ead4feb3ef606770e030cfb7cd833608642ae927d5802f0c53b44a",
    "prefs on Linux": "d1dc9555ea9b882c29c9dc298e0a2b6342482122543778c474b9c5a376ecbad9",
    "cookies": "019f62453fa874b26c9fe480e456202809463a53ec90e8e420422ddeed47aa24",
    "hand": {"linux": "b78eac70f35f3fb4836d67af4a4d104ae7ef4fbd970b6f70c107ab2011c2f6af",
             "win32": "5331238900e761b1accf883809d191c3d4c344bad9e48140ac0dcbeb5e21a0b6"},
    "webrtc": "13858a423280cd938bb8e1fe7499382ed861854666c9e705d4cc9a9b8a061c46",
    "geoposition": "86818f0986ad085ce982335b2e5132c67bde0ea93796acfad9cf3fc2a003e402",
}



#: The `prefs` digests of each set as they were before the GPU a page reads became ONE pref (`zoom.stealth.webgl.persona`, in place of `.renderer`,
#: `.vendor` and `.int_params`): the same prefs but for that name, which a test below puts back to find them again.
BEFORE_THE_GPU_PREF = {
    "no pin": {"prefs": "0c1b5e776de82ff6e63bae27e562755e8ee30adfbd4cecf0e18aada0008cb1b7", "prefs on Linux": "8ef47f841f9c7696c47aa04f67de867821de04dea0f44dae1c2c6b74e61df8f0"},
    "gpu.renderer": {"prefs": "ff51e9523fcd79b67118de0ed32f9f09bd257da50d68cdc5a8c1eb755bf3f503"},
    "screen": {"prefs": "f7bf13c3db7837e9ee128ecdff7aa8c6349321bce4733fe326f09d51c167cc9c"},
    "gpu.device": {"prefs": "46997ebcd1ebea4d80b5ffdfd65005c09ced8c7d624c8b850180d67ad93489a6"},
    "screen.taskbar_px": {"prefs": "d93c5fae26c0b99817576020ebbb5c1c8307512473c7fb2461c4cf1dee2a14dd"},
    "codec": {"prefs": "717e00adbe09e4b0ab3ed21f0e0fd3620aa01bf06fe62896b6ee5dfc9936186c"},
    "hardware.concurrency": {"prefs": "0f7e4878f3857314e5724ba40aeaa591ef5bf29d34b73820681d555ec09293e5"},
    "font": {"prefs": "824bd109e23ff6d067114bda99f6760ef771a44812a43b4693440b6f3da258a1"},
}


#: The four fields that replaced the one flag `hardware.accessibility_overrides`: constants, False for every seed.
THE_FOUR_FACTS = ("hardware.reduced_motion", "hardware.reduced_transparency", "hardware.inverted_colors", "hardware.accessibility_theme")

#: The `profile` digest of each set with a pin as it was before the field `windows_version` (#419), the digests of 3e675b2.
BEFORE_THE_FIELD = {
    "gpu.renderer": "03ea93628cdb68197ab9d424a7206fd0d1b378aa5f43e4b1ee49fa9875dff551",
    "screen": "083dc323c72f1bfee6d27cfad14721f02984392d5a7003d0336f78fed3b43a52",
    "gpu.device": "6d0b8f89305d78c7ad0c6f2a2a455a86072efbadc153d218d5b5290f004d9415",
    "screen.taskbar_px": "9e5296957aa28fa013b7961f09f943c9b366e1c1bec3e927e8b1347a0f4115b9",
    "codec": "9bf13bef6307d0b6285a337d72334c413928877bf0750e10465285f1b849fee5",
    "hardware.concurrency": "c395f1f18ff3b367030d7b81fe455b59cc769ff5ef1a21d45c61538f759caab8",
    "font": "763a15ec1b7e223e46cd11a0e7b60d9b4e1a67ab1359c7491e023328d775783f",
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


@pytest.mark.parametrize("pins", [pins for pins in judge.PINS if pins != "no pin"])
def test_the_profile_of_a_set_with_a_pin_moved_only_by_the_field_windows_version_the_work_area_and_the_four_accessibility_facts(pins):
    """The profile digest of each set, computed from the code without the key `windows_version` and with the field
    `screen.avail_height` as it was (the height less the taskbar in CSS pixels, a value that was wrong at a scale other
    than 1: the engine is given the height less the taskbar at the scale, `prefs.py`), is the one it had before the
    field `windows_version` existed, and with the four fields `hardware.reduced_motion`, `reduced_transparency`, `inverted_colors` and
    `accessibility_theme` put back as the one flag `hardware.accessibility_overrides` they replace (on when any of them is). So the digests
    of before move for these three facts and for no other."""
    shas = []
    for seed in judge.SEEDS:
        profile = dict(judge.values(seed, pins)["profile"])
        del profile["windows_version"]
        profile["screen.avail_height"] = profile["screen.height"] - profile["screen.taskbar_px"]
        # and the one flag of the four accessibility facts, which the profile held before they were fields of their own
        profile["hardware.accessibility_overrides"] = any(profile.pop(key) for key in THE_FOUR_FACTS)
        shas.append(hashlib.sha256(json.dumps(profile, sort_keys=True).encode("ascii")).digest())
    assert hashlib.sha256(b"".join(shas)).hexdigest() == BEFORE_THE_FIELD[pins]


@pytest.mark.parametrize("pins", judge.PINS)
def test_the_prefs_of_a_set_are_the_ones_of_before_the_gpu_pref_but_for_its_name(pins, monkeypatch):
    """The three prefs `zoom.stealth.webgl.renderer`, `.vendor` and `.int_params` became ONE, `zoom.stealth.webgl.persona`. With the one put back as the
    three, the prefs of every seed of the gate are the bytes of before: no seed gives a page another GPU, and no other pref moved."""
    from invisible_core._webgl_personas import PERSONA_RECORD_KEYS, WEBGL_PERSONA_PREF, parse_webgl_persona
    real = judge._prefs

    def as_before(profile, platform):
        prefs = dict(real(profile, platform))
        gpu = parse_webgl_persona(prefs.pop(WEBGL_PERSONA_PREF))
        prefs.update(zip(PERSONA_RECORD_KEYS, (gpu["renderer"], gpu["vendor"], gpu["int_params"])))
        return prefs

    monkeypatch.setattr(judge, "_prefs", as_before)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_GPU_PREF[pins])
    assert {surface: got[surface] for surface in held} == held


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
