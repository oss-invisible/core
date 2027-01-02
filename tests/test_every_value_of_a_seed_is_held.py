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

The prefs moved for HEVC, "no" on every seed where it was decoded: the same value for every one of the seeds. Only
`prefs` and `prefs on Linux` moved, and `BEFORE_THE_HEVC_NO` holds the digests of before.

The last changes of the 78 moved `prefs` for every set, and `prefs on Linux` and `font.manifest` with no pin, and
`profile` with a pin: the two bars of the restored window (b417843f), the touch points under Firefox's pref
(adecef47), no readback noise (b22e410f), the other family names at birth (40b96da5, 17de0bc8), Candara Light at 300
(c6a4230a) and the seven optical-size aliases out (0d81955d). `BEFORE_THE_FINALE` holds the digests of before.

The prefs moved once more for the prefs that only the Linux build of Firefox sets (F374 and its class): a drag beyond its block, the
host's mime.types files, the keepalive probes and the HTTP/3 send segments take the value of the Windows build, the same for every seed,
so all of them move and none becomes another machine. Only `prefs` and `prefs on Linux` moved, and `BEFORE_THE_ONE_BUILD_PREFS` holds
the digests of before.

The disk moved once more: its sizes follow the capacity of the C: drive (data/machine/disk_sizes.json) and not the total
drive space of a PC, so 1209 of the 2,000 seeds have a disk of another size: `hardware.disk_size_gb` and
`.disk_capacity_kib`, and the volume in `prefs`, `prefs on Linux` and `profile`. The quota a page reads without the
persistent permission is the cap of 10 GiB on every size, as before. `BEFORE_THE_C_DRIVE` holds the digests of before,
and a test finds every one again with the old table. `HELD_WIDE` is taken again from the wide judge of CI, where only those
four surfaces moved (the two of the disk, `prefs` and `prefs on Linux`).

The hand of EVERY seed moved for the reach and its corrections (`_motion`, "a movement is a reach and its corrections"),
for its constants fitted to people again, for the report period of the mouse (one point every 8 ms) and for the input
latency, which is now the delivery alone: the paths are as wide as people's, the noise remembers itself, and a path is drawn
in at the borders of the page. Only the surface `hand` moved, in its `style`, its `latency`, its `plans` (approach, aimless,
idle, scroll and the latency of the events) and the pointer's `sample_ms`: the typist's persona, the rest of the pointer's
persona, the click, the pause before the press and the typing of a seed are the ones it had.

The prefs moved once more for `zoom.stealth.input.report_period_ms`, the report period of the mouse the core declares to
the engine: the same value for every seed, so `prefs` and `prefs on Linux` move for all of them and none becomes another
machine. The tests that find the digests of before run without it (the `before_the_report_period` fixture,
`judge.without_the_report_period`), and the wide judge of the old prefs takes it out too.

The coverage ladder went with the engine that read it: the text rasterizer computes the edge of a glyph from the declared
gamma and contrast, so the core declares no table, and the pref `zoom.stealth.text.coverage_ladder` and the field
`font.alpha_ladder` are gone, both functions of two constants. With no pin only `prefs` and `prefs on Linux` moved (the field
is a surface that does not exist any more), with a pin `prefs` and `profile`; `BEFORE_THE_LADDER_WENT` holds the digests of
before, and the older bridges put the two back first.

The prefs moved once more for the profile already in use (F508): the two prefs that keep the bars of a second launch from
the page, `judge.PROFILE_IN_USE_PREFS`, each with the same value for every seed, so `prefs` and `prefs on Linux` move for
all of them and none becomes another machine. The tests that find the digests of before run without them, with the report
period (`judge.as_before_the_prefs_added_last`), and the wide judge of the old prefs takes them out too.

The opening of the silent output moved for F554: every opening with no stream open or the card asleep takes a card's
time, 100 to 173 ms, where only the first stream of a process waited, 137 to 552 ms. The same two values for every seed,
so all of them move and none becomes another machine: `audio.start_delay_min_ms` and `_max_ms`, `prefs` and `prefs on
Linux`, and `profile` with a pin. `BEFORE_THE_STREAM_WAIT` holds the digests of before. In `HELD_WIDE` the two fields are
written here, and `prefs` and `prefs on Linux` are taken from the wide judge of CI.

Then the core declared one rollout of Firefox more, `judge.UPLOAD_STREAMING_PREF` (`dom.fetch.streaming_upload`): the
engine no longer holds the first page for Nimbus, which is what set it, and the first page of a retail Firefox reads it
true. One value for every seed, so `prefs` and `prefs on Linux` move for all of them and none becomes another machine.
The tests that find the digests of before run without it (`judge.as_before_the_prefs_added_last`), and the wide judge of
the old prefs takes it out too. In `HELD_WIDE` the two surfaces are taken from the wide judge of CI.

Then the core declared one pref less, `judge.FORCE_DETACH_PREF`: the guard of the engine that read it, which made the
DevTools debugger return before it attached to a page, is gone, and the debugger attaches as in Firefox. It was true on
every seed, so `prefs` and `prefs on Linux` move for all of them and none becomes another machine. The tests that find the
digests of before put it back (`judge.as_before_the_prefs_added_last`), and so does the wide judge of the old prefs. In
`HELD_WIDE` the two surfaces are taken from the wide judge of CI.

A red here means that a seed became another machine, and `python tests/_every_value_of_a_seed.py against <checkout of
main>` says how many seeds, and in what. A change that moves seeds on purpose takes the digests again in the same
commit, and says how many seeds move and why.
"""
from __future__ import annotations

import sys
from dataclasses import replace
from unittest import mock

import pytest

import _every_value_of_a_seed as judge
from invisible_core import data as core_data, translate_profile_to_prefs
from invisible_core.constants import FIREFOX_UPSTREAM_VERSION

pytestmark = pytest.mark.unit

#: {pin set: {surface: sha256}} over the 2,000 seeds of `judge.SEEDS`.
HELD = {
    "no pin": {
        "prefs": "66ffe544c951e3976899140df39e4c7870283b997d53f33e1e7dba09b427e954",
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
        "hardware.disk_size_gb": "d7d301c350688a856dd1c99aa299f4c21d044ae61c1ebd20a84da40e8a4c8e2f",
        "hardware.disk_reserved_mib": "6b820d7622ba554d017e95955dc5784822dcc71959a63ff8eeb92676161cdde1",
        "hardware.disk_capacity_kib": "485adb4f2a8c4393ef4b31c2dfeaf594ef972d0b2b1164fda7bb9579af7db198",
        "hardware.max_touch_points": "f4ec1b8fdbd2dbbb9cb6cf721c09aa26f39bc3e9888462f8654e07b49d71fbbd",
        "hardware.platform_authenticator": "fb61b299386858e70ee85f80c18095663f1fe11ea0632f01fc449e05d9288511",
        "hardware.uvpaa_first_ms": "58bea3e9871eb41edc194885e1864bc1c98d3d9adc455dd1327be0372b340a6d",
        "hardware.uvpaa_ms": "76502066bc1b14a582e951f8e995c61b12edb9f0075778ed4c5579e7ab865138",
        "hardware.speech_available_first_ms": "91d3bb7a1ed7206f161139b262706a9caa77aaee5d2a966d64f0163630ed54e7",
        "hardware.speech_available_ms": "39f96752a9f7309791d0ae3d4255b56d46d62b74f21e3ead78ca77f785150bf3",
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
        "audio.start_delay_min_ms": "cc9ad5bb37739267b91537021d92beb3e154af050cc37871830b0b5b2d098df0",
        "audio.start_delay_max_ms": "ed16ac6a8933370950638b233c1701f701f31d3624fe4a72f47be2e7cff8ea02",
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
        "font.manifest": "faa5c115b008dfb32853a050a2b2611202af0709c7e6ad204af5c86ce3a92495",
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
        "windows_version": "a2124c9c6ae0960449fe61e8ef12db748c5c18b2f2d026a74f0982c1660f2889",
        "dark_theme": "493ba390e4f8121884bd7e11177237cd0d0fa6e3f3dfba6d6ee461fc0477c6d4",
        "branding": "0204f823d5e9e2ffbafe8b33862797b79a59b1ebd7b91348817aaf6e89d75942",
        "browsing_history": "c24054d1806101ac2153c9552c8eac0842b344fe8fa611546d0478e43cd1a68f",
        "prefs on Linux": "e9bc2487673456d40b0b3ab5b659ea9c5fbd31d2ba48c30a41625c757f80bc31",
        "cookies": "6f92d2f91ce7ae4e86499fed148743acbe41dfb36b79c899a589ec5d93ae8292",
        "hand": {"linux": "571a4bc356c3b466ffc512a4b91943f5850efab92eaa6639a1b116a6d93db8b3",
                 "win32": "5063391d938f3404aac672ac4e0d896651f8d9406a6a055df0669c3007bc174a"},
        "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
        "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
    },
    "gpu.renderer": {
        "prefs": "ba13d2ab66cc29e84afcbcdbf9b291e014c11fc69be417620380f7ab98937a93",
        "profile": "d9dd34c9ea7707319e0570c287bc449945b496311ff0a39451d04da0f8d28495",
    },
    "screen": {
        "prefs": "4f545183cbdd19f40d1856943830ad76d018c2a7514bb301e875946c3283f06f",
        "profile": "d0ba442be57d665d35b9a70b4962b29e2baab7f6b49b94e948c589e6ff6b33d7",
    },
    "gpu.device": {
        "prefs": "fb4c5c6ee08e858122c031b64c3793083f019dfd3bc59fa5c41b182c5a7c8a58",
        "profile": "54ea674520a10e6eb38b34cffce620037c97dd054360f8f734d4626d8a19159a",
    },
    "screen.taskbar_px": {
        "prefs": "9b17632dca0b67a4f7b2670c15920efdc4e7d0db8069bf3c7dc765490b7d2837",
        "profile": "69545fd11d91d32065a7e707189ed7e72e6e7d34ec103d705c80f2c6053c6be3",
    },
    "codec": {
        "prefs": "01a1bf408d6ac1f4fd8eb300f0a43c151ac0631983d1b9a6d36bd6214dbd5fc7",
        "profile": "1f3abad3714c7ee710a22d8b940671a0020c0f1c9e4b825909a6e5a518380652",
    },
    "hardware.concurrency": {
        "prefs": "e6eb378b6c9b02dabe9b87fd98d30c724b883c08b852caff0a76960d1f9cbaa2",
        "profile": "101f7e1f0d5934f3a88bb73de54371f17ba1534167f65ba222c7c19b05f8eb5d",
    },
    "font": {
        "prefs": "3808c60b3bc8b466c02b6893e02d6486c66fc0d880b09a9ea7e4d32759b562e9",
        "profile": "53c85d018cb3b8888c84fde410ab085200f62051e362537772f4362c3b00ab06",
    },
}

#: The same with no pin over 200,000 seeds, one digest per surface made of the digests of its intervals of 10,000 seeds
#: (`_every_value_of_a_seed.py`). The suite does not take it: `python tests/_every_value_of_a_seed.py wide`, or the pieces
#: of CI. These, the ones below and `MAIN_WIDE` were one sha256 over all the seeds: they were written again from one
#: computation of the sha256 of every seed that gave, for each surface, both the digest held before and the one held now.
#: The "hand" of the union of the 78 moves for two wanted changes: the wheel turns notches as a mouse does (8e94abb3)
#: and the press pair of a double click of the 77 line (125d4b0f).
#: The reach and its corrections move the "hand" again, and `prefs` carry the report period of the mouse: a value of
#: "hand" is of the system it was taken on, the Linux one comes from the jobs of CI. The chance of a planned stop then
#: took its two constants from the people of SapiMouse, and the "hand" moved with them. A movement then has its
#: last report at the end of its duration (F487), and the constants follow it. Then every report carries the error a
#: hand has, of an amount the seed draws (F502), and the "hand" moved with it. How unlike a hand's corrections are in
#: length is now each seed's (4ffa97f2) and the "hand" moved again: its Windows values were taken with that change, the
#: Linux ones from the jobs of CI. The Windows values of the "hand" moved once more when its quantiles stopped reading the
#: `erf` of the C library, which differs between libraries, and read the correctly rounded one (`_floats.erf`); the Linux
#: values are the ones that one had already given. `prefs` and `prefs on Linux` were taken again with the two prefs of a
#: profile already in use (F508), which the digests over 2,000 seeds had and these did not: `wide-as-before` takes the two
#: out and finds the digests of before. Then the planned stop past the end went, where a reach lands was drawn with
#: how far to its side and by its length, and a hand came to rest after its reach: the "hand" moved, Windows values
#: taken with that change, Linux ones from the jobs of CI. Under the shortest travel of the landing what shakes a path
#: then shrank with the travel: the "hand" moved for the movements under 80 px, taken the same way.
HELD_WIDE = {
    "prefs": "0f7ea23c26c7a48dc8d299074ad1559a00e668b8842437ba99ad37b10408e383",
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
    "hardware.disk_capacity_kib": "3b5dd5348f48d0e281c61870964297bc07d652c3b7af1e755924e5e8de3d5438",
    "hardware.disk_reserved_mib": "9cf96c7ea962e580e4573b3040517afd1ec517dd3d96e3b38d058f85f1f87745",
    "hardware.disk_size_gb": "7c75c755f313d94c35c7b8fc8dca72e3f01219cd14897801a562b8f9ba3d5afd",
    "hardware.max_touch_points": "b6538a393ef74feb290bda8eb5154c628f0763b295ad6bd33d60206313744dc6",
    "hardware.platform_authenticator": "0e6b75304c65eb875ff062278ecc85b64072c396862c1d954d22e0ec63a7ef54",
    "hardware.uvpaa_first_ms": "b389497b101d2592be340149d791b2875771f3b340d6546abf3aef4bf6f104b3",
    "hardware.uvpaa_ms": "7dfcfbf5974ca705e0a184ebc9a5e625f3e2e323bbc2ed69dee197ad341856ec",
    "hardware.speech_available_first_ms": "b778896f8ac05abeb9d14c923c8ccb5aba0431aa786bb1ce17afdfcae1fd9bb7",
    "hardware.speech_available_ms": "7bb96a2c98028c71ba776f55728696626e8fc3d58c58ad21122b6876e414eff7",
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
    "audio.start_delay_min_ms": "b47b661a6d43657b45235f22b545e5377913fbe63c2c16f47ff8988965f490f9",
    "audio.start_delay_max_ms": "acf346a56729767a07b1f65e34420fecf9dd5782083b91dfeaaec9ff9632b404",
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
    "font.manifest": "464748ed091cea876f58f9bf6ccc16d4ed7fccee5ab5c6f8fecde38494ca3267",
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
    "windows_version": "be298656267a2920313a29812e50b50fb448338b8cde1a73f03ac4d652048078",
    "dark_theme": "c2b8ae28fb1c68670fb1543792c7d892cd69394dc3c1264d376bb3b48e561644",
    "branding": "8e8f7cb22bb74fd2cdc47679dacd81a91ed905819b6601f6e78f578d4d107175",
    "browsing_history": "fcac8b9794bd62a87bfcfc76a1220d4c8b0823fb336228f5e4b2f2c92a7083f5",
    "prefs on Linux": "83fe7a149bd527d1b5512b8025ab7a0457f77b5f9fd3ece31817075d815c4635",
    "cookies": "a63e742318a8a1fe784e1849f637eb326209d9532b0ee1a6c31f87376a17ba65",
    "hand": {"linux": "3bfb59526e8d31b66e5cdfaa5dbd77e7cbbc8926d7d32aaa415ce1c0f9a3b150",
             "win32": "eaf4b6e9be1ee80c60d9bdbac5f2d6cdc4f031298c43b7e0e6c6d6c922b38127"},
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
    "no pin": {"prefs": "9d7b9354a12580fb63052be017924e26fe54d859039520128a2bd20ce9f1fbcd", "prefs on Linux": "351ccfda168270da827148d74401ab12917e75e1cd52c16ee8b14c11723f94d4"},
    "gpu.renderer": {"prefs": "049e3fcd6a1583afe36fb2446aed9d26e54985d60baf37e447fc008085f8b490"},
    "screen": {"prefs": "8d087f9b494cb33a99982c066baf1093dfb0415c15d7467d4c2b1614348832bb"},
    "gpu.device": {"prefs": "1ade81dbb3ff262ee9648a1daa59ee154073bfdabe61c446b7029bbd472df4d7"},
    "screen.taskbar_px": {"prefs": "a53fd9ec28424b91b5ceccf08703108c856e6c8b50f38301742ce8adf8e2ff7f"},
    "codec": {"prefs": "1a08253cae8fa1fdd48b98994785d6b309d02b0d6c754c6f9251571ae9755ea4"},
    "hardware.concurrency": {"prefs": "e89e350e2caa1658239be2814cbe964ff9cfff57cccfc0dc37d535adf6fe75a9"},
    "font": {"prefs": "f41c59396c7d4568da9cb4f53094833599ed25db759fe3c0b0feb541f83b1453"},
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
#: hand's were taken again for F331, and for the wheel's notches of 8e94abb3 (the Linux value from the jobs of CI on 6e60a902),
#: and for the reach and its corrections and the constants of the planned stop (a value per system, each taken on that system),
#: and for how unlike a hand's corrections are in length, now the seed's; the Windows ones once more when the `erf` of the
#: quantiles stopped being the one of the C library; and for the landing of the reach, the rest after it and what shakes
#: a short movement; and for the stream of the keys nobody timed (`typing-chord`, F607), a plan more in the hand.
MAIN = {
    "hand": {"linux": "571a4bc356c3b466ffc512a4b91943f5850efab92eaa6639a1b116a6d93db8b3",
             "win32": "5063391d938f3404aac672ac4e0d896651f8d9406a6a055df0669c3007bc174a"},
    "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
    "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
}
MAIN_WIDE = {
    "hand": {"linux": "3bfb59526e8d31b66e5cdfaa5dbd77e7cbbc8926d7d32aaa415ce1c0f9a3b150",
             "win32": "eaf4b6e9be1ee80c60d9bdbac5f2d6cdc4f031298c43b7e0e6c6d6c922b38127"},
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


#: The surfaces of `HELD` that F357 moved (the families of the variable fonts are those of their named instances, one face for each weight and
#: width, and the optical sizes are no longer aliases), as `HELD` had them before, for every set. `judge.manifest_before_the_optical_names` puts
#: the manifest back, the same for every seed, and a test below finds every digest of then: no other value of any seed moved. `HELD_WIDE` is taken
#: again with them: `prefs`, `prefs on Linux` and `font.manifest`.
BEFORE_THE_OPTICAL_NAMES = {
    "no pin": {
        "prefs": "2d619d1b4a3d71ce97bf221cb4f240fc534ef13414a97d369a7a7ee7c3b06e82",
        "font.manifest": "e9bcb8c67a6de4a1dcd2a3e951e8a6053ec6ff8139a37de1208d271f03d07959",
        "prefs on Linux": "2a255428d06f67dc03abb02b36be0ddf03524516456171bb664b1296049cb9d4",
    },
    "gpu.renderer": {
        "prefs": "f88b4fa6246ebccce9b6f618bbf39ef3558c683c05af7edb2375cbc7830724cd",
        "profile": "805236a3ac7c4d8e6373d439f26a96a8589188190f3591ef9d9ad8a5ad3c4a72",
    },
    "screen": {
        "prefs": "d8fda701dc56f54baa05f2370128f6c3a23511b47da8b1cb06aacdab941f92b6",
        "profile": "1353d8f4180dc0cae48b10dcd73be3b2d8ab3acb245fc275cc6019dd695f9e76",
    },
    "gpu.device": {
        "prefs": "062ae68f19f9c4929f6dea7aca38a458b7f48d65b1e0f607841ecfb90c2e1c56",
        "profile": "a2f99617a0f63aa1601a4b0a37e77315e1335b79318b89de2f7c82b264d93ad5",
    },
    "screen.taskbar_px": {
        "prefs": "044e17be92eadca594f65173f9198326100266ba2d7d09ed0d969e2b217206c5",
        "profile": "9f22cb42d025c07ec1fb5228a58b19deaafb82821ba5758a2175e60bd203773f",
    },
    "codec": {
        "prefs": "d80e0496031df1f905adafd94996b92d72fda51ad317ff836aebf2d7a8d1f3ca",
        "profile": "d20e6b5ebe386618a254754f79b54a8423095b8665c7db9a5099aa2a2125e812",
    },
    "hardware.concurrency": {
        "prefs": "09fc1d8e0d00ba37a38e6aad05a1d50e484f5c0c1258528e825bc149dbce144a",
        "profile": "6b77d76d881970aa0f73b774d59a007a546f4abbca7680986c56112df616c357",
    },
    "font": {
        "prefs": "f255352445327bf03b7a1d8078bdcfc141dcd81e01ddaa1d18dd78d2c2f0efb4",
        "profile": "52e81be9662d43d8f984b6d6f290d116f235bdca956eff58363585f1bba2194c",
    },
}


#: The `prefs` surfaces of `HELD` as they were before HEVC was "no" on every seed: `judge.hevc_of_before` puts it back and
#: the test below finds every digest of then, so no other value of any seed moved. `HELD_WIDE` is taken again with them:
#: `prefs` and `prefs on Linux`.
BEFORE_THE_HEVC_NO = {
    "no pin": {"prefs": "ad37bdaac33d3bfc7ba52883e93eec60d9ed2ac51b05478dd4c51a0c7fbd3637", "prefs on Linux": "bdaa5d79f5297dca98e501f7ebd5cd0e9bbc63edfc3ecf2de5aac8f192b867a7"},
    "gpu.renderer": {"prefs": "d92248cdbf0a0b02857e8935ddcdd5ec7b57bdf6db5a01897e34a1ff78ee34a0"},
    "screen": {"prefs": "e5f48ab9642d5af459b298705cc68aa510df6bc8cdc508c46a41833eb1832853"},
    "gpu.device": {"prefs": "a81300e70d8295ecefd0c86727dde8bc01c3e57a071c25aa1fbe70c10577a1b1"},
    "screen.taskbar_px": {"prefs": "f9acd9eeec3c879bc7bebe0eaa8eca0379a0ba173ec8bff5721b3c5691321f21"},
    "codec": {"prefs": "1a0d89531647ad37faef5fc21ec611df5d78f40050b67952ff1a23e2c15c131b"},
    "hardware.concurrency": {"prefs": "0dbc6c54f742f7ceb2e442e592479aa7db4ae5474d8fb66b25d751bf16e609e5"},
    "font": {"prefs": "5cf33c38ee22d7a75a6f2674fdf366aa6915e108bd9f45ee16ec7e6b503709d5"},
}


#: F447 (the 80): `isUserVerifyingPlatformAuthenticatorAvailable` answers the declared machine, after the time it
#: declares. The profile has three fields more and the prefs three prefs more; `HELD` was taken again for the surfaces
#: below and this holds what they were.
PLATFORM_AUTHENTICATOR_FIELDS = ("hardware.platform_authenticator", "hardware.uvpaa_first_ms", "hardware.uvpaa_ms")
PLATFORM_AUTHENTICATOR_PREFS = judge.PLATFORM_AUTHENTICATOR_PREFS
BEFORE_THE_PLATFORM_AUTHENTICATOR = {
    "no pin": {"prefs": "dc9e71eef173a2ba94a5700f7d33018d5c1c74f965443f23007de7ed6554ceb1", "prefs on Linux": "c18134063c38cb1595e3397daac9c35e8f397419414d7ca5a7fd53e619667b1d"},
    "gpu.renderer": {"prefs": "57fcaef87b772aba03a9882a481be2df9e81670216c0a639b7de010a06e50ab7", "profile": "3bf4573176cfc6746302ec3413209bfe10199f7f37fae7cc077bd3afedd7411a"},
    "screen": {"prefs": "9e1a51a193733bdce43f8396f025871047da72a066eea7494f1778a8d81b14e8", "profile": "1ca46417b42490472f1d4565debbe40ee691b11003499e99f4b323f82fa7b17e"},
    "gpu.device": {"prefs": "db8e99440a9d24cb867a704e7c2c79142c1082e587b25347936fb1e8fab3e33d", "profile": "8411f124cb65072e02dbcee33928172e307a4730931094e4e79ab181e5a6a9b8"},
    "screen.taskbar_px": {"prefs": "0252b964f822f3315a59471a312c2d978be4219cc7e262d6a37bef4a02ac7aa3", "profile": "4160242973f2757e32e8e11f0166ca43ba6a837c1f070834849b2702154bd4e8"},
    "codec": {"prefs": "dc2316ac31f1b37153bf6b10b1fb779dafaa427fb3da8d02b1916a2690ab13ca", "profile": "9358788aa218de869d4a55a8b7b23202378cc084bdd6c63df3e2373896b96b46"},
    "hardware.concurrency": {"prefs": "52dea187588e1fb941a12a74b3215febea8f8f36e215894b7859dcd5a4e5c2b7", "profile": "9e4eddb1ac4c3707eee29531c89eca0bcaa6b6db9d0fceb5f5a50b0cc2cf33aa"},
    "font": {"prefs": "2f29d55b2fceed1d836a04d6f2ddbb8b6620c66c65cd30b326c93638bf34b475", "profile": "7c1d6fadb7a57353ee38e8741f71c5d0e25223dbcd99509bad7570f34426b6ae"},
}


#: What `HELD` had while the core declared a coverage ladder: the pref `zoom.stealth.text.coverage_ladder` (the table of the
#: declared ClearType key on Linux, each byte its own value on Windows) and the profile field `font.alpha_ladder`. Only the
#: surfaces below moved when both went; a test puts them back and finds these again. Like every other digest of
#: before, they are taken without the report period of the mouse.
BEFORE_THE_LADDER_WENT = {
    "no pin": {
        "prefs": "b2c31f9d858701ec58a6a9b470310373464b4c7a1ae51021dc049cf3540c2cd1",
        "font.alpha_ladder": "b0aa9c50410c68f050ca27c28b9a58da073d251ae4e59e874b65221915570e06",
        "prefs on Linux": "dcbe3aa56aaf08e9f521ecccf96c0b25b9f4276dc124451c7f687a523b2baa43",
    },
    "gpu.renderer": {
        "prefs": "bb19e1b7ec6784e90f3d91acd80f5f268d3e3763f08b4673b4f7f295306042c2",
        "profile": "5362c2dd4fb5cf5dd43d60f92af234a7686713801f1e6158d530e229025ee7f0",
    },
    "screen": {
        "prefs": "95bb0d3a5d3a12d5731cfc6e1bf74302ee8eeaf8c01cf1edf342ce25b490c937",
        "profile": "b8f6ed4f6d82c71790abb17a4a12f02ff06b1e4a1186fce74e7ef4631e2c4454",
    },
    "gpu.device": {
        "prefs": "6c305e3f3fa50a09c355d7cedb40ddf285ccaa631295795945483cc5c8d1e413",
        "profile": "03fe3758acbf0ebb51fee0172dd3c303a88470e045ac333a3834b3864aa35b70",
    },
    "screen.taskbar_px": {
        "prefs": "9c8f4e9f1114a88be69911c384e842d2bf51842279471961f4ca96a502b28e2f",
        "profile": "6ac622eeef0a680e43d1afcd1353500edd1fa9b815491b51e7fa500cdb20daf8",
    },
    "codec": {
        "prefs": "b3df18e6ae0a9e00d6635f4d59279006933768a6c4c03e3ec7f9ef284bb9fbb4",
        "profile": "7cbdb626e5e3e576539ce5a151abde7f700793fde91544df16355fab77a319d4",
    },
    "hardware.concurrency": {
        "prefs": "f1e1f82fa1afa5ff548bb9fd38b31eac6872f009356fe9baf5a3e53beac4a3b8",
        "profile": "b1e88ce3e94c6ab18eb24efc1fb36993ec04cc64e2d45f546bdef4eb1d1d949d",
    },
    "font": {
        "prefs": "1577e64961ee0e0c212df9ef9495e9005d64a228ee9f9129455aa2e2b6d2a2a5",
        "profile": "1261ef295f18885c898d21c3fcc28aff3a401a602d1d5a768c4cf1d557b8367d",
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


#: F554 (the 80): every opening of the silent output with no stream open or the card asleep takes a card's time, so the
#: two ends of that time went from 137 and 552 ms to 100 and 173: the same for every seed, two fields and two prefs.
#: `HELD` was taken again for the surfaces below and this holds what they were. The digests of before, here and above,
#: are of the judge with the two ends of before (`stream_wait_of_before`).
BEFORE_THE_STREAM_WAIT = {
    "no pin": {"audio.start_delay_max_ms": "2cb7d92677dd20a4210efc759d345e4811b4671b7de3f49e0b44150921dc3f24", "audio.start_delay_min_ms": "3c2d7c4352a91194282eb1e4acee807d76cb171db4315c84814a282ea3fadc96", "prefs": "4c734232d0ee0bc061a04e2aa22abb6662914ab1012a6d164ab9703f38fbdd04", "prefs on Linux": "592ad40ba97bded49acf3ebcccb65cc48ab989a6ed95a4948a602b4e89313fbb"},
    "gpu.renderer": {"prefs": "2c8ab0064f52fed9bb29bf7cbbe83bfb281b9f6d324edd41e567d4edb4a8e586", "profile": "40a4a415e9c83b83b3d9a09bafc3a7f39a52f62af48209b17ab2dd2e803f7a1c"},
    "screen": {"prefs": "9c0e7dba5d11912641f6ee0bcfa9153a33b1614fb15f3b9d5850800be1aa379e", "profile": "e25a5733ca58c9dd588d5db4d04377c2cf80d90d6b72b7a406d093f9e93a61f3"},
    "gpu.device": {"prefs": "10768881244641b7eef9828ea3b1118777a8f156462cb79b4da604e92d76be14", "profile": "017deb00552899ec4d1fe58bc2410601e407140ffd93261476d35b7787dfbbf2"},
    "screen.taskbar_px": {"prefs": "2911ef246b09cc26f168c699a233cd433e548d07a4233686c8682cda70d836df", "profile": "3bdad7ead6f16a36fee2fb2bbf6105c5a5fc3188e0a5338dd0dac5a80ce01a2b"},
    "codec": {"prefs": "11a3e430d917ea8a5db5b1722c2c279e3dce29566a348a8cc29609a6a74b11e3", "profile": "b97397a00fbf6b0bb57481a54255228130d3eae7da4e8de7b1081dd6abe25430"},
    "hardware.concurrency": {"prefs": "b8cffab650114779b37f8fee4b99c5aef2ebd635825a204cdd920e03a7dfcf82", "profile": "7c58b57dfbaaf566cda68d60f768456e236f74f79c7276a03be37fe115df1cd7"},
    "font": {"prefs": "c8cd1db66369857c6090584a7eb6741971d848cbf16d3c0b65bc0b7a588144f5", "profile": "8b77d5ba7075610f4810c7f7c0feea9a7689cbc937ab400a98712a0ab23373cc"},
}


#: The Windows versions were captured again on the versions of the engine, Firefox 162
#: (scripts/tables/sources/windows-version.json): the share of each version changed with its source, so
#: `windows_version` and the `profile` of a set with a pin moved and `HELD` was taken again for them; this holds what
#: they were. The digests of before, here and above, are of the judge with the table of before (`windows_versions_of_159`).
BEFORE_THE_WINDOWS_DATA_162 = {
    "no pin": {"windows_version": "cb03ecb334ae9d46220b51a2ef7daf8911a6075b8dd25845b52087c9316a9626"},
    "gpu.renderer": {"profile": "7d18b4397ca023049740d4942fdd3ac3c0095f9cd4567345f25447f9abfef008"},
    "screen": {"profile": "fec3ca279bcf187896c9b7f21a04909bce78ebaa38fd959efc166a82b2ffb209"},
    "gpu.device": {"profile": "10cdcf3543de41b517fa2dca13996d0f3117b04b90b892886342868d73d6d702"},
    "screen.taskbar_px": {"profile": "a6b293580409fa3908f52a750dcc11f3b96a708625b1e410718e188ccc187dc7"},
    "codec": {"profile": "5360c4507a3411b8504d2e59a41d927b4c0ca2730954fbacab272abe10522957"},
    "hardware.concurrency": {"profile": "8a7b7975245424f9b3a52551910e491b7e2a4e45037c62757260c06fa6edfff8"},
    "font": {"profile": "df13a909cd69bd67be9ddeb592234365f5cc4e36e88e4ca47ceb18e31287188b"},
}


def _held_before_the_ladder_went(pins):
    return {**HELD[pins], **BEFORE_THE_STREAM_WAIT[pins], **BEFORE_THE_WINDOWS_DATA_162[pins], **BEFORE_THE_LADDER_WENT[pins]}


#: The reading of Firefox 162.0.2 (the 80): the build has compression dictionaries on by itself, so the core declares
#: that rollout no more; the release has one graphics feature more, on in the row of every card; and the notice of the
#: updated privacy terms is declared as seen (the time of the acceptance, and the first acceptance). Each is one value
#: for every seed: only the prefs moved, `HELD` was taken again for them and this holds what they were. The digests of
#: before, here and above, are of the judge without this data.
BEFORE_THE_ENGINE_162 = {
    "no pin": {"prefs": "8e2369fae1685a63ec257f0a43355ae5a1b50d20c77dc34dfa97d853636e4c29", "prefs on Linux": "597538526d63dcfc0644840ad26c656fee493793cd6ee04bd91fbe24ef06bb8b"},
    "gpu.renderer": {"prefs": "d94c8db4ad7704099cbcb64db172a1ed563ef1f533c14e3a53dca8120a43950e"},
    "screen": {"prefs": "86d7acc09e30b6e6f5fec1bc9afa5a89df96d7b8afd25eefa26a7cc890b3d97e"},
    "gpu.device": {"prefs": "0575fcbb8956f7fe2e8d8554e3cd303fe6fc3979e2e5a49a7a617316abffb782"},
    "screen.taskbar_px": {"prefs": "7e2955256623224693b2556e321397105e7075598d8d5115a3cbfe7234ec06a4"},
    "codec": {"prefs": "46fb12ba3d13e0383b119532c660d18124e54b12215bf1f1f3f42853902d9dd8"},
    "hardware.concurrency": {"prefs": "ebda4f60e285b0f791f656f8b36aa4adc15c8af2e1864a6c0b2192ea9f3c70f2"},
    "font": {"prefs": "3403bf2e39ec46b7cb98f7f97da4d0da8e4d214d8210c9310c865e8517be3e99"},
}


def _without_the_data_of_engine_162(monkeypatch):
    """The judge without what reading Firefox 162.0.2 changed in the prefs (`judge.without_the_data_of_engine_162`)."""
    real = judge._prefs
    monkeypatch.setattr(judge, "_prefs", lambda profile, platform: judge.without_the_data_of_engine_162(real(profile, platform)))


def _without(monkeypatch, field_names, pref_names):
    """The judge without these fields and these prefs."""
    real_prefs, real_values = judge._prefs, judge.values

    def prefs(profile, platform):
        return {k: v for k, v in real_prefs(profile, platform).items() if k not in pref_names}

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        for name in field_names:
            out.pop(name, None)
        if "profile" in out:
            profile = dict(out["profile"])
            for name in field_names:
                del profile[name]
            out["profile"] = profile
        return out

    monkeypatch.setattr(judge, "_prefs", prefs)
    monkeypatch.setattr(judge, "values", values)


#: F459 (the 80): the time `SpeechRecognition.available()` takes when the engine answers it. The profile has two fields
#: more and the prefs two prefs more; `HELD` was taken again for the surfaces below and this holds what they were.
SPEECH_TIME_FIELDS = ("hardware.speech_available_first_ms", "hardware.speech_available_ms")
SPEECH_TIME_PREFS = judge.SPEECH_TIME_PREFS
BEFORE_THE_SPEECH_TIMES = {
    "no pin": {"prefs": "33b430a5dc35f4ce6c8049aab85d6b0b90813f94c666e5df687b446a73e8facd", "prefs on Linux": "9ffa7ea14ef90d2f4857ea5dac1ef8f81d0f0492948443fa18e3926823d04d7a"},
    "gpu.renderer": {"prefs": "0722e70d3e36f300618381ee8e2641597c1f5aa8a57b77933b0e511ab9922af6", "profile": "4308f15120140e409b35fecab095438ac7b2e2e5aa743edc218b3cc4d1ad9be2"},
    "screen": {"prefs": "d09bd1af3f4e9ce8757688701660af5bdedd28fe904493137a21b06535a12be5", "profile": "07b69bc435b32ae7ab4833c88693d6913757c5e05352d4936a5d9db6b06d24bc"},
    "gpu.device": {"prefs": "883d4136938a379113b7b88b630b05e29bc09e8e93197632d15617eadfa71272", "profile": "95201c258fb883c0dd11f4a7b3595246e8281708ba489ddec748c36d768e28b5"},
    "screen.taskbar_px": {"prefs": "2886e3c546fe13ce9aa4d582831eefeb39309a30e77b4d2ea4e1e72b87c2ab4a", "profile": "2aaffa9519b87f55d3ae5001015a8f2c518a0e14b04dc0a1105989461eed7d89"},
    "codec": {"prefs": "d7a123195519716bb94e30c39f28da9112b76fe23092d5f8d7776368b08969fe", "profile": "2ee3c74d80b9601aa0bf334f0cb3a5a2d0af73ec4bdd65b8c597179cd24aff29"},
    "hardware.concurrency": {"prefs": "b409f2a49fddc157ebc1a0c52d6fa5b1b819ca985e31c68f346ef39fdefe0212", "profile": "d6eb8d9c42fce5be83274c4e0e365c6daef020acfaf7dc1dcbab5b45d15987ce"},
    "font": {"prefs": "614730818199dc8a4b19284c479ccd2abfdf1604fc59e2672b86b8d767cca3fe", "profile": "8bfe275f8c8101563a75606c47b69d651a7a0c15dd74c111a37cbe32c5efa9a7"},
}


def _without_the_speech_times(monkeypatch):
    """The judge without the fields and the prefs of F459."""
    _without(monkeypatch, SPEECH_TIME_FIELDS, SPEECH_TIME_PREFS)


def _held_before_the_speech_times(pins):
    held = {k: v for k, v in {**_held_before_the_ladder_went(pins), **BEFORE_THE_C_DRIVE[pins]}.items() if k not in SPEECH_TIME_FIELDS}
    return {**held, **BEFORE_THE_SPEECH_TIMES[pins]}


def _without_the_platform_authenticator(monkeypatch):
    """The judge without the fields and the prefs of F447 and of what came after it."""
    _without_the_speech_times(monkeypatch)
    _without(monkeypatch, PLATFORM_AUTHENTICATOR_FIELDS, PLATFORM_AUTHENTICATOR_PREFS)


def _held_before_the_platform_authenticator(pins):
    held = {k: v for k, v in _held_before_the_speech_times(pins).items() if k not in PLATFORM_AUTHENTICATOR_FIELDS}
    return {**held, **BEFORE_THE_PLATFORM_AUTHENTICATOR[pins]}


#: The digests of the surfaces the disk moved, as they were when the sizes were those of the total drive space of a PC.
BEFORE_THE_C_DRIVE = {
    "no pin": {
        "hardware.disk_capacity_kib": "472e869e46b2b345105b259c3fedbcf79ab911d2e720a1540c11ffdeaca17452",
        "hardware.disk_size_gb": "f6a7f54cc793a6fe5755edbbedf806de7c8fab7c934beed58401bafeac18c9c2",
        "prefs": "2157af9643e5099072c04f49e2baed0f1e161e9f0c05202f5aaeff060f08db75",
        "prefs on Linux": "d542ccc7c63adabb795bf60b7cc2165b27ffcdf1da0a97e16c7ad314e8147ea3",
    },
    "gpu.renderer": {
        "prefs": "398ba07df510a64682d8d0002e1a65283004367764cac36df6cef6b49ce736c3",
        "profile": "e1b79ba9f59666b01311619e81fe46b6d767978ce10f13d76c694a899b558f4d",
    },
    "screen": {
        "prefs": "83eafd9ebe908916bff6325f37b801a88f262b44208953845e568801624a058b",
        "profile": "e4d5474b131c94d21896c58576995ff5fa7273b12a65fdd24c6dcc22a9f7feab",
    },
    "gpu.device": {
        "prefs": "18b524076e53ae9ffbf7f90680b3248c4ad98df34be0f885c51771a656148dea",
        "profile": "b2ee927b6d3a224ffcafd9712f5a7b37e6a755926735e1d9068eae35130d913d",
    },
    "screen.taskbar_px": {
        "prefs": "a2e71ff73ed0d704a4bcb0dfd90aaef8f706fdb7bd692ff79d74e6763c941a36",
        "profile": "fc36b2bfe07942aa231dec4675e09e59eeae365cfc32240b09b7f7d6ae39d0d7",
    },
    "codec": {
        "prefs": "3709f571cb2ef3bb0f6f47ca26e52040fd75a098bd3d5f9c725ebe4257112d8f",
        "profile": "7a1aa9ac7ea2813bf937d6388ee21f01a1b2624a7840528cf95873ec0d9f36bf",
    },
    "hardware.concurrency": {
        "prefs": "d2b53f07e80e25fe29775c49d43bce1253a23d121c2a484455fdbfff1f54c18a",
        "profile": "8b7cfaa00a10612845e8fa06244d23778bedde8b93c08e20a6beaeab66614cc5",
    },
    "font": {
        "prefs": "cea006017dbc6dd0f8426f1269a53d9c6ab04338701a167d3c132968ab66b11e",
        "profile": "f7388d48fd79bca93849b9bff750bd98afa1d1fe0d0e9183f964123438caa1ba",
    },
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


#: The fields of the machine's disk, which the profile did not have before.
DISK_FIELDS = ("hardware.disk_size_gb", "hardware.disk_reserved_mib", "hardware.disk_capacity_kib")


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


def test_the_user_agent_carries_the_version_of_the_seal():
    """The digests leave that one text out (`judge.HELD_FIREFOX`), so it is held here: a page of each system reads the
    Firefox of the seal, its first two numbers, in both places."""
    version = ".".join(FIREFOX_UPSTREAM_VERSION.split(".")[:2])
    text = core_data.document("navigator", core_data.RETAIL)["user_agent_template"]
    profile = judge.generate_profile(7)
    for platform in ("win32", "linux"):
        with mock.patch.object(sys, "platform", platform):
            prefs = translate_profile_to_prefs(profile, locale=judge.LOCALE, timezone=judge.ZONE)
        assert prefs["general.useragent.override"] == text.format(version=version)
        assert judge._prefs(profile, platform)["general.useragent.override"] == text.format(version=judge.HELD_FIREFOX)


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
