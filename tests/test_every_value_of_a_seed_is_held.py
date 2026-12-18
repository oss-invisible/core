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
        "prefs": "f28b437d1e6e97b40083991b67c94bc85ed06b681c78946b5bf786496d8215ea",
        "seed": "add9cf75d598115ecd2ff06d8653b9d33397dceec7e60401fc894067679747b6",
        "gpu.vendor": "9f16e7664ce9799ede3a22ad5faf2f24914974eb90176f4701caf4039c24323d",
        "gpu.renderer": "413147f3c7fa990cc2ad3e9fb433a3a2b48e713387750cab575e1af079f563ef",
        "gpu.class_tier": "151dcac34aee5440cb699b9c381a03c95ccc4d493028da37e9546e1258621b90",
        "gpu.device": "554872c42072149a9cab90a73e3965f4c646a4a1edc1ee49be2cd206fe30ad78",
        "screen.width": "6b9629193a4b09d5d360b7ec90c8f6ef7566d6a65ede0146b46cbbf0c9c76f73",
        "screen.height": "a8f59e067a9ffac1857a88844d145a7600012c4f4739c61a35be246d541ae7ed",
        "screen.dpr": "ed47281c715928a3aed648dff7403d024b1af052d4ea7b307572865ace67901d",
        "screen.avail_width": "6b9629193a4b09d5d360b7ec90c8f6ef7566d6a65ede0146b46cbbf0c9c76f73",
        "screen.tier": "b67ff584b512a3c8976a944699c65bc3db453acccaf13f20b757110fac8982ca",
        "screen.refresh_hz": "112289dc0cd2a47b79f67a37146b45eba93c0ebf023d3e0ca1a2be8bbb346a59",
        "screen.color_depth": "1cf27c04afdb71ebe40d45d404455fc0d1f55e79d2abc4f8bc2a5d1a3dfa67d9",
        "screen.taskbar_px": "2f41011fec5c74d1a5e0c619c53889b852da54478f1f6b19a51454a3b07b2dbb",
        "screen.avail_height": "c1e0f47e8680ecc9e3cb36ff9f477c274f8d76d71a6b92eb942a6accce8e939d",
        "hardware.concurrency": "eb30ac1238999408cd351f72c1b1c28d1c5fb3a75331c39048ba5baa2f7fbb14",
        "hardware.storage_quota_mb": "e9a077dc3c5ad7619a566691e37250e6c1b44fe0b7013799b2870731ec2c096c",
        "hardware.max_touch_points": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "hardware.voices": "e4254b85b91934a487db572876a3b63d3b7c855b5911f5a81d418b0e4b2f27c4",
        "hardware.fake_media_devices": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "hardware.media_enumeration_ms": "66ac82398aaed77b31bcbd08a5fb08f820e2299f2e9efcd536bc7a5cb5a0e945",
        "hardware.storage_enabled": "bf7cd952acbb1c37f7f46417d78d7c3fa4b0abae1443d8effc263f9b8e049788",
        "hardware.accessibility_overrides": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "hardware.generics": "0e7008cc3afd2df227a2fa2336cf1adff8fa03d90f8033f3e7e7c659b5969688",
        "audio.sample_rate": "e98e87d010965d9cf55f8f7276b61cf9fd72c35f3e348d25a3426dcc52f9bbad",
        "audio.output_latency_ms": "2f15ad70b4d66bf1d2b23c3336033f26ff13e60af40d05dd5b82c12f04601156",
        "audio.max_channel_count": "21f9ccffe40a01f066a6721abfdd91b932ff668ea678745bc6c6695d129c693f",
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
        "browsing_history": "f79c11fa606b0a4e094356492b8802469cdff55e6615f136ff22d3aeb42827cd",
        "prefs on Linux": "512ba7e539d0dedf7cb541cafe112fc805a822befa3b025c58e578b68c708884",
        "cookies": "d41e5fc489427d206019db37e593f03d750cb64108ffed9b2ac9f053487e2d14",
        "hand": "0f416de3b39572a39ba0ea12471d5eefbb57663e075c6ffb65eca40d0232a932",
        "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
        "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
    },
    "gpu.renderer": {
        "prefs": "0839eae7b1f970684356a7f2e906e54846a125ff8b21828ab4520ec0a9693e15",
        "profile": "6db75b880ecaadee54851bfb6277f24bc47de171ac79b15dac559fcb1d54c601",
    },
    "screen": {
        "prefs": "76bf79d0d6f8ce3b79e2afa91b32aabff7b863e5d94aeb2bd7b11ed540adc318",
        "profile": "e99de3341c3a237696d39cb0954c366d407f924316ef61bfe13e9db8ad59a48d",
    },
    "audio.sample_rate": {
        "prefs": "d7a6d2a5f20fa2fd06c681dd9c71d8bdf70534154816c51269ff7e302d94fb58",
        "profile": "e57cd1cfd663b0763eba4c1827411368b5bdb71f88b3ab65b6138a58d13afba6",
    },
    "screen.taskbar_px": {
        "prefs": "d18f8e54a8320b7f5dfca689c190c8340a283ddd32f4b3d8647e25cbe2f154e8",
        "profile": "9a71fcab74f253bd7505613791dcba4d8eab3c51d3ed4d475284c0eb515f7a68",
    },
    "codec": {
        "prefs": "8b1ff8288349a67bd75871c3b54a3f93fb5c45aef038d37d445adabf799282a1",
        "profile": "76fdc2078cc359de6eef19219c5e74c52636649bb13b953281a19f036c1029f8",
    },
    "hardware.concurrency": {
        "prefs": "043df850ec937ea08886c189e4ae0088a333cc1dc27018dee4e30b089fa97f59",
        "profile": "48b8b24ad873fcb1a70e3ecd28cb549dfff0692d14ac3bebeb3089696bb0ba48",
    },
    "font": {
        "prefs": "471165f7d5eea1dd1c6c22d711a093bf2b50ccd240f7a712df86aa6d8a6e95e7",
        "profile": "3f5e7f213b2734c609008526cdc90714449be4d1c05b4f1263e9f6043cf9f083",
    },
}

#: The same with no pin over 200,000 seeds. The suite does not take it: `python tests/_every_value_of_a_seed.py wide`.
HELD_WIDE = {
    "prefs": "02a7e1a8bb6aaba3644a43ea516dbeee72fdef991bcdf79d68ab60f72f8c5696",
    "seed": "932fbcd6d0a0af014bc7dd23eb060ab7841a102fcd7405a222480c2e811ffa41",
    "gpu.vendor": "b56fcb3b96bf0e9d84028e362a033c2eaa33000e1aaf334a2b7cee054cea36ba",
    "gpu.renderer": "ebce370ac6131a553cb3a22874dfafc7e5c5a3fc0bb6211782dd1e8f28cf8e37",
    "gpu.class_tier": "ffc13fbcec009fcf272b801bbd675ef7736d31f8968a995e4cd83fdfdcbf6461",
    "gpu.device": "48e381dd3d9bffcb114c9134cb2dba8ef595007965a57262f951fac320710465",
    "screen.width": "9513776e99fea678d7b36794866401ffc316b9751df0f9eb41038ee0c32f0443",
    "screen.height": "903142cbbb6ea91a33c27290708f401888b47952c4ef9b73fb0929dd70ddd943",
    "screen.dpr": "e1cd23c714c9f943f46b4995d6411f873af76a51fddf3ca8958dfcd2fe9180d4",
    "screen.avail_width": "9513776e99fea678d7b36794866401ffc316b9751df0f9eb41038ee0c32f0443",
    "screen.tier": "4656e652be983b6a3181c14a68d998112980c8340f0231a54578892bd482fe52",
    "screen.refresh_hz": "5ed962c37d022eb866a5103891aa9e27e0f12465fc301a0aa5afde6917dcaaa5",
    "screen.color_depth": "f05407f535aec80a1a9cde30c6399be843830647333932c287bb06e4b5ee9589",
    "screen.taskbar_px": "847d954b6c04780e3050ef33329c1aac4838da18fad3c8bc26b45a8732b031b0",
    "screen.avail_height": "82ae6e6ad2ff84c965804dafeb5006d9c37606a606e928745489bf7d6d18158d",
    "hardware.concurrency": "2ca5d81540deffc6d3c1ad43506267c5a091bbe4714c7ed75ee1957786900933",
    "hardware.storage_quota_mb": "f7e8c6d3d09cd718451b12c4be01cd3d8515cff8ece83413ee94bc0606ddffc6",
    "hardware.max_touch_points": "722a88d14d9413d03d77107de9d32c5f18014998f338b727c1e5caf5e616629e",
    "hardware.voices": "58c4b1c3d68ce69a28adc3417a603c63bdaac582cd85c69fa315b932328f22c8",
    "hardware.fake_media_devices": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "hardware.media_enumeration_ms": "aa37652f063c1b70051c42331750b9edb872c631d7678755c8d3606ee17db029",
    "hardware.storage_enabled": "8a6789c43ee94031d287942b35f7d97d325713d1cfb07bc19baa1fb09134f508",
    "hardware.accessibility_overrides": "665b299fa15399bcfd6e702e45b737f064bdadc46726b87e19a686c95948b6d8",
    "hardware.generics": "06edf70efc65ec334998e9b5027fb9f59d8dbbe51816e70bb31fae6f9864e04d",
    "audio.sample_rate": "8556cc75dab3cfe3caeccd5953a16b5772268dd814a494cca4a2eaf002a5a484",
    "audio.output_latency_ms": "4b28238ced4b2d04019e66bf18c5a90bb25c06b1562f543e31b3f5da15781a5c",
    "audio.max_channel_count": "e43afb06461c5ec45d3f6d02e5e25fd5658f8d88aebb192382f15c5c06c16826",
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
    "browsing_history": "ca41ffc829ead4feb3ef606770e030cfb7cd833608642ae927d5802f0c53b44a",
    "prefs on Linux": "56a5dcac95f2aa2eea87d05be7680fed7a2dbca6be71d7a6b95ec45dd69a9657",
    "cookies": "019f62453fa874b26c9fe480e456202809463a53ec90e8e420422ddeed47aa24",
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
