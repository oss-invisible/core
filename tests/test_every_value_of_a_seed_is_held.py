"""Every value a seed gives is held, so that a change of the generator moves only what it says it moves.

A seed is one machine: a profile directory, a cookie jar or a seed somebody wrote down has to come back as that machine,
value by value and type by type. These digests hold what the core makes of 2,000 seeds, with no pin and with a pin of
every kind, one digest per declared field with no pin. What a surface is, and why its values are the same on every
host, is in `_every_value_of_a_seed.py`. The machine, the prefs and the cookies were taken on the generator of #419,
which moved every seed once; the hand, the WebRTC network and the position are main's, which #419 does not touch.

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
        "prefs": "3f5dce8850726625dad5ec2524b7fc837d1c35c0270d3817c46963f2e8df11d5",
        "seed": "add9cf75d598115ecd2ff06d8653b9d33397dceec7e60401fc894067679747b6",
        "gpu.vendor": "2c21035e2d554b4f574deec1b89d01a0be0e3ebbfe22d66af25c70d29b193045",
        "gpu.renderer": "a5c459085c3cb8e611a8ccbfb88f9c4b0ed50b0531bd9580f61d024e9506493a",
        "gpu.class_tier": "8c935732552b03efb57d77cfbcf747e4346c184edd24b7259cc4a639cf7a0a8b",
        "gpu.device": "8a5117a8e290335d91afbf6845a2da06c85a58bda649e1a3894799ae45c4b57c",
        "screen.width": "b34bbf090510e26681dd6f8867bddfe509c57c4055fa47c0f955d14a0cc8bc61",
        "screen.height": "8cdd5ffcf0f97a501fdb8d7db74970057da802b5c5de30f6bbe77ca2c8017b51",
        "screen.dpr": "58a7d845f5c505fc454e4d66be7e25445a6d648716301986d77c96cfb96a15d5",
        "screen.avail_width": "b34bbf090510e26681dd6f8867bddfe509c57c4055fa47c0f955d14a0cc8bc61",
        "screen.tier": "fb50a7a813355fa7517825bfb428eb28c461877b1d4f6394511fa01a6cf6c6af",
        "screen.refresh_hz": "112289dc0cd2a47b79f67a37146b45eba93c0ebf023d3e0ca1a2be8bbb346a59",
        "screen.color_depth": "1cf27c04afdb71ebe40d45d404455fc0d1f55e79d2abc4f8bc2a5d1a3dfa67d9",
        "screen.taskbar_px": "2f41011fec5c74d1a5e0c619c53889b852da54478f1f6b19a51454a3b07b2dbb",
        "screen.avail_height": "ce83683f70c2ca34bffc98bb1fae35ce1ba5c2ce182511cc4c958a1c13f8ac84",
        "hardware.concurrency": "1e07f108a3374645c47907976b99e7176cd86dccf1974b91de944098e104b8fd",
        "hardware.storage_quota_mb": "e9a077dc3c5ad7619a566691e37250e6c1b44fe0b7013799b2870731ec2c096c",
        "hardware.max_touch_points": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "hardware.voices": "e4254b85b91934a487db572876a3b63d3b7c855b5911f5a81d418b0e4b2f27c4",
        "hardware.fake_media_devices": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "hardware.media_enumeration_ms": "66ac82398aaed77b31bcbd08a5fb08f820e2299f2e9efcd536bc7a5cb5a0e945",
        "hardware.storage_enabled": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "hardware.accessibility_overrides": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.generics": "0e7008cc3afd2df227a2fa2336cf1adff8fa03d90f8033f3e7e7c659b5969688",
        "audio.sample_rate": "4e0e51c2309695d3ae9f2c000117905b5a49e91a59b213f99f5117edd00fb1a9",
        "audio.output_latency_ms": "44dc23816eb368e21f30f01067c7bfb48fb8afba2ae9d0ab0fd98f7afa134590",
        "audio.max_channel_count": "a58a74462d1207166b88f32aac6b7ab4e18cfdf711cf7112c3803d950b4d027f",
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
        "dark_theme": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "branding": "0204f823d5e9e2ffbafe8b33862797b79a59b1ebd7b91348817aaf6e89d75942",
        "browsing_history": "475ffb06e81231328962e6d00601f9afd8f0890763b4fda716808f437a7c5863",
        "prefs on Linux": "115852368923cb476df2da3c23e9e753c0f200ac3e2e3eb7eb8b9a1c9a9bc2a6",
        "cookies": "5f8f77bbed0ac02d5db0c557f4472ae292335302eb4bd754957e4df8e3dca225",
        "hand": "0f416de3b39572a39ba0ea12471d5eefbb57663e075c6ffb65eca40d0232a932",
        "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
        "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
    },
    "gpu.renderer": {
        "prefs": "633a61e0e20614423c4db7ab66563aeb86a67e36c62e255ec4058730b61bd842",
        "profile": "40a5d088ad0d08b983e7b3861df566e9d69512f13761ad3b0de7a4c221a22147",
    },
    "screen": {
        "prefs": "7d5654aac898c3b22802b34f109b4db0be935724a6f60006de1fc6f86d257cb5",
        "profile": "0f3ddaa53acf5f3f346f026671cde57186c81e8e07ef9d47389a3ed028c0ad18",
    },
    "audio.sample_rate": {
        "prefs": "86f21ae5d401a0b1bfe49482189d9fe393312ab2d86e0368e9e73a8fbe645e30",
        "profile": "46c0e24d688418c622507a4334e13c2c4b14d8d4480372328c1416787c543994",
    },
    "screen.taskbar_px": {
        "prefs": "7f6275b4ccb23cde5e3b7dd509aef8e386b2216443c2de1d85440c2021ec00ae",
        "profile": "a80761faabee9085efa6d9c0ed48f2fbe9ae22ae114c5fa64ac0569274a021e5",
    },
    "codec": {
        "prefs": "c0a0c575df278488a003c1ad25a7fe2bed0d58acd07550fadbb4a1a59db9873f",
        "profile": "edd4d193ac718b968cee40577be136ef14e83429bfc1b497a383e73f2649e137",
    },
    "hardware.concurrency": {
        "prefs": "0cf531a5e1dbe30dcfff0aacb039be60d2c45eec9b651c4d006d8c64b3176bff",
        "profile": "cd695b5b974cca3c7812ab0de5cbc8891fa96f0dde0671cbe3f61fd829697b95",
    },
    "font": {
        "prefs": "b58428ec67e07b1a53dec723a662ee7bbda40d3c218ad72deb0eef49ea107efb",
        "profile": "93c745135593a69b8ca2dc61b4d23699918bec47d46306f81bf6d8ec4d60fdce",
    },
}

#: The same with no pin over 200,000 seeds. The suite does not take it: `python tests/_every_value_of_a_seed.py wide`.
HELD_WIDE = {
    "prefs": "3b461df6cc6a7a16ffc0797105c702fa4b9c35ed1f2296d8ee6083ece1b6ff01",
    "seed": "932fbcd6d0a0af014bc7dd23eb060ab7841a102fcd7405a222480c2e811ffa41",
    "gpu.vendor": "54f5af6f4867003dba246d78b479ac11e28667bcd42b6f36acb289057591e529",
    "gpu.renderer": "f160d5278fbd8aef4e02d1d8e66e7c97d49b8c5a4dddae502fb1c37692f2b8e2",
    "gpu.class_tier": "163885f01ac43f04ec8766e87a0db8f0df4e9c8837453c26b11be4e1842f312a",
    "gpu.device": "60f17063cee9cc06f3945709db535b431af5371534d7f1d5491095a7df6059fd",
    "screen.width": "ce996d0228f281f2aa68cfd52ec1c560c2691fc06ab30e53409dfc37e97f741e",
    "screen.height": "d08bf15d65c0b34279e24739a3c099f621bfcf2effe515f9699bc774a2fe9568",
    "screen.dpr": "8fb91fa127017b29fc9928ce80e90add11f9058552d5beae74cb694e03bc89d6",
    "screen.avail_width": "ce996d0228f281f2aa68cfd52ec1c560c2691fc06ab30e53409dfc37e97f741e",
    "screen.tier": "3f3c291bc625389d480278a6ab23c29cd8432a26fe391aecbe6f34e55445cd9d",
    "screen.refresh_hz": "5ed962c37d022eb866a5103891aa9e27e0f12465fc301a0aa5afde6917dcaaa5",
    "screen.color_depth": "f05407f535aec80a1a9cde30c6399be843830647333932c287bb06e4b5ee9589",
    "screen.taskbar_px": "847d954b6c04780e3050ef33329c1aac4838da18fad3c8bc26b45a8732b031b0",
    "screen.avail_height": "d03bb543792066dfa87c08673ef3d54e45d4693b5b12892623170cf1e10fe714",
    "hardware.concurrency": "6f6575137e5a812e91dd916a824c721deb7a0314f20d4f0fe601eff709d1d595",
    "hardware.storage_quota_mb": "f7e8c6d3d09cd718451b12c4be01cd3d8515cff8ece83413ee94bc0606ddffc6",
    "hardware.max_touch_points": "722a88d14d9413d03d77107de9d32c5f18014998f338b727c1e5caf5e616629e",
    "hardware.voices": "58c4b1c3d68ce69a28adc3417a603c63bdaac582cd85c69fa315b932328f22c8",
    "hardware.fake_media_devices": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "hardware.media_enumeration_ms": "aa37652f063c1b70051c42331750b9edb872c631d7678755c8d3606ee17db029",
    "hardware.storage_enabled": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "hardware.accessibility_overrides": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "hardware.generics": "06edf70efc65ec334998e9b5027fb9f59d8dbbe51816e70bb31fae6f9864e04d",
    "audio.sample_rate": "8f65b1a1a939c4e30d206c4b89da4b4a3c0a062b6cc512e980aabb998f819e66",
    "audio.output_latency_ms": "8e5ef869fb8f14ff5c9fa26a3114802f5ac95f50af95147a8a52c9ef9b3d3c0a",
    "audio.max_channel_count": "574901cb3ee745b48f47b4fd49bd36081af7ad079dd2420e4b7288682ee7550d",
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
    "dark_theme": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "branding": "dcadc1e4390b538f473946443bf9fdb27203af68f873891d78ae63307bbdd366",
    "browsing_history": "b55acab18a3bf7746aa69c4b43b7c91a7596668560d3835d6787d4236b60ba83",
    "prefs on Linux": "bb9994839abeb5999bc19c368394324f31c04610cc4b0fe3bf7924d8752b4c17",
    "cookies": "c346a2e0e71f901d603f4e17acef3c858d91d0e425f1595ed6245011d1912a9b",
    "hand": "72c6e85565fcbdaf9ab20a7959577536aa3b4d4818100db7c74d0dbe7885582e",
    "webrtc": "13858a423280cd938bb8e1fe7499382ed861854666c9e705d4cc9a9b8a061c46",
    "geoposition": "86818f0986ad085ce982335b2e5132c67bde0ea93796acfad9cf3fc2a003e402",
}



#: The digests of main for what #419 does not touch: the hand, the WebRTC network and the position, over the 2,000
#: seeds of the gate and the 200,000 of `wide`.
MAIN = {
    "hand": "0f416de3b39572a39ba0ea12471d5eefbb57663e075c6ffb65eca40d0232a932",
    "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
    "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
}
MAIN_WIDE = {
    "hand": "72c6e85565fcbdaf9ab20a7959577536aa3b4d4818100db7c74d0dbe7885582e",
    "webrtc": "13858a423280cd938bb8e1fe7499382ed861854666c9e705d4cc9a9b8a061c46",
    "geoposition": "86818f0986ad085ce982335b2e5132c67bde0ea93796acfad9cf3fc2a003e402",
}


def test_the_hand_the_webrtc_network_and_the_position_are_main_s():
    """What #419 does not touch keeps main's digests, in the gate and in `wide`."""
    assert {k: HELD["no pin"][k] for k in MAIN} == MAIN
    assert {k: HELD_WIDE[k] for k in MAIN_WIDE} == MAIN_WIDE


@pytest.mark.parametrize("pins", judge.PINS)
def test_every_value_of_a_seed_is_held(pins):
    """Known-bad: a draw added to the network's stream or taken out of it, a row of a table re-weighted, a seed masked
    to 32 bits in one more place, an int that becomes a bool."""
    got, held = judge.digests(judge.SEEDS, pins), HELD[pins]
    moved = sorted(surface for surface in got.keys() | held.keys() if got.get(surface) != held.get(surface))
    assert not moved, (
        "%s: the %s of at least one of %d seeds changed, so a seed in use comes back as another machine.\n"
        "`python tests/_every_value_of_a_seed.py against <checkout of main>` says which values.\ngot %r"
        % (pins, " and the ".join(moved), len(judge.SEEDS), got))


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
    for f in judge._REGISTRY.fields:  # parents first
        if f.declared.kind == "constant" or (f.declared.kind == "derived"
                                              and all(p in constants for p in f.declared.parents)):
            constants.add(f.key)
    one, other = judge.digests(range(0, 20)), judge.digests(range(20, 40))
    assert not [surface for surface in HELD["no pin"] if surface not in constants and one[surface] == other[surface]]
