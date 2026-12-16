"""Every value a seed gives is held, so that the generator can be rebuilt under the seeds in use.

A seed is one machine: a profile directory, a cookie jar or a seed somebody wrote down has to come back as that machine,
value by value and type by type. These digests hold what the core makes of 2,000 seeds, with no pin and with a pin of
every kind. What a surface is, and why its values are the same on every host, is in `_every_value_of_a_seed.py`. Taken
on 74.88.0.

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
        "profile": "0af4dc0bfd2497ff19a214a02698190d0f78ef43c18747867c293eefd82dc462",
        "raw dict": "6436771b7b6e0392d727b1ae26fc48316704d621513bf7f77e6ed007cad89f57",
        "prefs": "61cbeae2f35276392ac6d69181824dab9d1d887d67b5a3746b51dfc5fecd6588",
        "prefs on Linux": "6dbac7dbc1632be4b1ba8de8006001397ad1f35f91d064f8f9ba5773f766aeb7",
        "cookies": "bb64be76fb20cc657d4ce0ff0775f1b259b64c9acabebba94d6efc9eabd3afaa",
        "hand": "194d35e12d8b40b823eb2845f5b326983468c64f3b604edd0b43a23ff1eeb098",
        "webrtc": "58c8a5fba5b27546ed61dbc0cec6dfbd4146a5e8c98a91d5912975714ccb9680",
        "geoposition": "fbcd2cbbd38fb89a93f32d4e5b4d88ce7648c302512e1443c5d3af21e43973f5",
    },
    "gpu.renderer": {
        "profile": "7f2ec97a5209a8d994cb4032aacd669abfa73e521831bdf333835050cad906d0",
        "raw dict": "14ab99f9b8b2c78b0d83e1872c4d61c386ce496d53a213149d3f5680c3c347cd",
        "prefs": "d26c4ce27fc3f423d0466514e3298a9e444861ee2bca7628d112210544d48dba",
    },
    "gpu.class_tier": {
        "profile": "808b2734773fa55bcf19ec39f510720325c55031c54080f38d89675abb2c9d34",
        "raw dict": "65c89fc3c94a9c0237cef3b567cacebb9a65a573c0275ce8fa791cfccdd18176",
        "prefs": "31ba4d62a6990727ed85a6d68ce236286df21a39cbe98b649841c056f3f3b21f",
    },
    "screen size": {
        "profile": "a9ec588fe9442bc19fb42aaedce69b077fd4db97c8db6868d9a96bda74c96f1a",
        "raw dict": "0fe523d55a25f9436820d494647b4d36b540f0f6eadbb1ba9f483b6b66ddc9e6",
        "prefs": "43b514390429d1a0cf0e57969b4c8084e259519b60ff8e91e58938f5ffe383be",
    },
    "screen.taskbar_px": {
        "profile": "352b3cdea8318b5d8a347e4d37517f5c089c93049f5b30531007aef846ff301d",
        "raw dict": "511171813a016b004e039618aee3aebb96d188a41ad5704d254fdb33c547f28f",
        "prefs": "11b834a5eedfcc7772a7bff8e857855663659246614b3ff787f07477b9ae0c19",
    },
    "codec": {
        "profile": "a8e4bcdd8c8e3318ff17f705f530c8e40873052d9dc8142802bd4aff8731aa94",
        "raw dict": "ad71068853e9223e9692d9305426d86a9197bd87baa9bf97377a7ab4b9f3a537",
        "prefs": "d1e5382ca50f1530fb44fa09eff36184319d9b25516842df723cd63e90350169",
    },
    "hardware.concurrency": {
        "profile": "f7db7744d3f385f7174f5505324de75edf9933b4a81d5b6a942b90f3e72ce71e",
        "raw dict": "76c39fd440d1bfd62c03e6695f0c0c910223a2a9d8d20e3422eac691528e5485",
        "prefs": "bf83eb274d059beb00dcb1ec5dea5070f2988a8b5e8f9114ef33cbb8ac43602a",
    },
    "font": {
        "profile": "b9db279d15646e00735a5c07d12effecb3169c1fdbbdcdea350c5c0f812e243b",
        "raw dict": "3d31408b8d6e1c4c83e0e7f34924b28c3b04d84e748662af3d5f443ea3077cf4",
        "prefs": "a69ce37f81ab7ef5787c3daf7f7996acd11b99810baea7ff7d059e0731544a1f",
    },
}

#: The same with no pin over 200,000 seeds. The suite does not take it: `python tests/_every_value_of_a_seed.py wide`.
HELD_WIDE = {
    "profile": "1171423227e8f528fd784ec77c221420fc2ceb6de7b2d39b2f37eb8f093c5638",
    "raw dict": "3f4a8905cd9bf66409b5dc3b4da4aff46a2f743634b08225210c41a75ad34391",
    "prefs": "a6916ceb88e821b12be47718104b5a0cbce2f5fdfe11e5dc3a1b58f0832729e3",
    "prefs on Linux": "338bb1e623321e4af08ca1c668eac7bf324b332925005df26ea0f00963223cd7",
    "cookies": "39b3bf7f848b1a56ff56ff44f8ea92873189c2a8475c87abd20b7e5da00cfdc1",
    "hand": "f07a51d176730f6c30b1330acf8c968dee272ed21684e1260e2e0abfbb046ab5",
    "webrtc": "11407390e0bc655c14a1d2b5dbbfe2cd3523a255d11a44ca666835dfbc686087",
    "geoposition": "5e7fd7aefd67ffabb2ec859053743b960cb2af7f063b1e8b77048cc62d657c61",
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
