"""Every value a seed gives is held, so that the generator can be rebuilt under the seeds in use.

A seed is one machine: a profile directory, a cookie jar or a seed somebody wrote down has to come back as that machine,
value by value and type by type. These digests hold what the core makes of 2,000 seeds, with no pin and with a pin of
every kind. What a surface is, and why its values are the same on every host, is in `_every_value_of_a_seed.py`. Taken
on 74.88.0, over the seeds #419 accepts.

A red here means that a seed became another machine, and `python tests/_every_value_of_a_seed.py against <checkout of
main>` says how many seeds, and in what. A rebuild of the generator leaves every digest as it is. A release that moves
seeds on purpose takes them again in the same commit, and says how many seeds move and why.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

import _every_value_of_a_seed as judge

pytestmark = pytest.mark.unit

#: {pin set: {surface: sha256}} over the 2,000 seeds of `judge.SEEDS`.
HELD = {
    "no pin": {
        "profile": "98843b8d00d9c08dc63a06140345e5f350d420114daa2b24aa1efa82c81f480a",
        "raw dict": "e9a90023b164c1959c3176f0e623ebe9ddf7fa45fc01cea9f68ad30e7a36f86f",
        "prefs": "09579b1667f12c0a05e0e9265f888d15993388329664f323e4f7d32d450fc3b5",
        "prefs on Linux": "851e654afcab68eac1939a5df37566dfbbe2e41152a728acd1673b7355e447c0",
        "cookies": "a4c8e7ffd9af3871763878138c5dcaf2b26303c4e3b05d608eceaa04668bdc68",
        "hand": "0f416de3b39572a39ba0ea12471d5eefbb57663e075c6ffb65eca40d0232a932",
        "webrtc": "1fdd077a89fd3a1732767222f5752859129b4612f8308271aac1c10a81082bf2",
        "geoposition": "da7efae024ade282fa8b5d5275cbad87f15636a91d66ef6037f8bd1f17ff1cdf",
    },
    "gpu.renderer": {
        "profile": "1750cc2d5c01e42273cbeb0443cdf0d77388f634a008832043ad1bc7de48a18d",
        "raw dict": "9b4cdc381f9e03019b97c30290675b647997ddae63ea75fba66d4a70e62c2991",
        "prefs": "0000fcb796adc775c0a3ff41c6b4231637c18e3ab1aba135b8a362827d60b616",
    },
    "gpu.class_tier": {
        "profile": "7f8dc95df102943673020668ddd0821ecc64a769705bbec1debf40fa323f577f",
        "raw dict": "ab70ebeb0a242334fbbc24e9b3a7e801ec864302b57618b71f29440cf623ace8",
        "prefs": "aadc58036d66d26d8228eaa03a858943eddcb4fa05cfc5d4e67cee3cd88b9f81",
    },
    "screen size": {
        "profile": "569f145e2207fcfb275f940a82dd8345518ab427a4ff82492a345ca5bea39014",
        "raw dict": "c06131f6e4a15d2d2be2df24f6a3d619d6bda862191cd5828c3e0d1e2a3a99c0",
        "prefs": "e4afa87da1cef94ffabc82196f1bcdf96b2c3bf60847768f08f31aa32b88a851",
    },
    "screen.taskbar_px": {
        "profile": "5cb67427b9794ecaa587011e289829f4fafd2e128c282c5aa2a82ed3d7c1e95d",
        "raw dict": "915d2e6b30c1255ea77f7b08a4e450c00123ea1d5eed3a9781a44854beb674ea",
        "prefs": "cd874a71eec99ac457535c19262260658e7fa53ad54705f3d6ff952112b55abd",
    },
    "codec": {
        "profile": "28c2cccf152e8218644fb2af6576cae09e13b6356953e5d0d58ea9219eed01fd",
        "raw dict": "ca2ad8865a6e8f30565b1de733a1361e8475d37aef22a3be7d0f8b5b5b935186",
        "prefs": "d660f7f181f181c34e0ec11e17f100c30014b33ebe9d6421c621f54b249d0319",
    },
    "hardware.concurrency": {
        "profile": "00745f69c4d1cd1ed96c1de35de5f4315559661a964696aeab57a7d882726865",
        "raw dict": "d77c9a543dd54f132492f5aa3636cd10bec5fa7cb95dc6b6481d06cebe4d7553",
        "prefs": "3d9693d11fef720ca92ec50af2545774dc3d5812738336be802fb79cbc26ffb0",
    },
    "font": {
        "profile": "9d600257ded8676031e1f0077dba5fef0613f15e2ce43a043880e34705e6c94a",
        "raw dict": "214fdc10ba72c6ab338a414fbe2db5c2eecbe06a6d37afc80615ea7e0706b5b8",
        "prefs": "46b620ba048ee62247e8b34de5bfb86f97f5e804879dd2ac2c691358535a950b",
    },
}

#: The same with no pin over 200,000 seeds. The suite does not take it: `python tests/_every_value_of_a_seed.py wide`.
HELD_WIDE = {
    "profile": "c2c781e054bd824ebdefbf3d3c0cc50b24dcadbef73743a41f2ea2614c463273",
    "raw dict": "7ecba813d8be4fdb3c546b950ffba604b0577fb2c9f477d5202fe9aa67e8479b",
    "prefs": "b3c50878d0fea8055a9ac05d961024ca2fa887cf0a6aa861721650246bbb1eee",
    "prefs on Linux": "571e54770ad9f697f595e0bb92ee9a009d3ba1ca861d98f22f0cc19469e4eff3",
    "cookies": "fac03d00398a2fdb42fdd85c1cb6656e0a527b6b0d27c1790e6abd2207c0fee2",
    "hand": "72c6e85565fcbdaf9ab20a7959577536aa3b4d4818100db7c74d0dbe7885582e",
    "webrtc": "13858a423280cd938bb8e1fe7499382ed861854666c9e705d4cc9a9b8a061c46",
    "geoposition": "86818f0986ad085ce982335b2e5132c67bde0ea93796acfad9cf3fc2a003e402",
}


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
    """A digest that a real change does not move holds nothing, and this is the smallest change there is: true where
    there was 1, for Python the same value, on one seed of three."""
    before, generate = judge.digests([0, 1, 2]), judge.generate_profile

    def altered(seed, pin):
        profile = generate(seed, pin=pin)
        return replace(profile, dark_theme=int(profile.dark_theme)) if seed == 1 else profile

    monkeypatch.setattr(judge, "generate_profile", altered)
    after = judge.digests([0, 1, 2])
    assert [surface for surface in before if before[surface] != after[surface]] == ["profile"]


def test_every_surface_tells_two_seeds_apart():
    """A surface that is the same for two seeds would be held by a constant."""
    one, other = judge.digests([1]), judge.digests([2])
    assert not [surface for surface in HELD["no pin"] if one[surface] == other[surface]]
