"""A fresh seed is handed out only for a machine that has no wrong value, and a seed in use is never touched.

The tables give some values no real machine has: a codec off, which no Firefox 159 has, an odd thread count, or a Core
Ultra's count beside an older integrated GPU. On the tables of 74.88.0 43 seeds of 100 have at least one. Correcting a
table moves the machine of every seed that had the wrong value, and somebody has that machine, with its cookies. So the
correction is in the choice: `resolve_session_seed` with no seed draws again until the machine is right.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from invisible_core import generate_profile, resolve_session_seed, session_seed
from invisible_core._webgl_personas import select_persona

pytestmark = pytest.mark.unit

INTEL = "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)"


def _wrong(profile):
    """The rule typed again, in words a page would use: the module's own is what is being tested."""
    codec, threads = profile.codec, profile.hardware.concurrency
    out = [name for name in ("av1_enabled", "webm_encoder_enabled", "mediasource_webm", "mediasource_mp4")
           if not getattr(codec, name)]
    if threads % 2 or (profile.gpu.renderer == INTEL and threads in (10, 14, 18, 22)):
        out.append("%d threads with %s" % (threads, profile.gpu.renderer[7:40]))
    return out


# ── the seed nobody chose ──────────────────────────────────────────────────

def test_the_machine_of_a_fresh_seed_has_no_wrong_value():
    """Known-bad: `secrets.randbits(31)` as it comes, with a wrong value on more than 4 machines of 10."""
    seeds = [resolve_session_seed() for _ in range(200)]
    wrong = {seed: _wrong(generate_profile(seed)) for seed in seeds if _wrong(generate_profile(seed))}
    assert not wrong, "%d of %d fresh seeds, e.g. %s" % (len(wrong), len(seeds), dict(list(wrong.items())[:3]))
    assert all(0 <= seed < 2**31 for seed in seeds) and len(set(seeds)) == len(seeds)


def test_the_machine_is_looked_at_with_the_callers_pins_on_it(monkeypatch):
    """Seed 237 is right by itself, an NVIDIA with 22 threads, and wrong once the caller pins an older integrated Intel.
    Known-bad: choosing without the pins, which hands it out."""
    for pin, chosen in ((None, 237), ({"gpu.renderer": INTEL}, 3)):
        draws = iter([237, 3])
        monkeypatch.setattr(session_seed.secrets, "randbits", lambda bits: next(draws))
        assert resolve_session_seed(pin=pin) == chosen


def test_a_value_the_caller_pins_is_never_wrong():
    pin = {"hardware.concurrency": 3, "codec.mediasource_mp4": False}
    profile = generate_profile(resolve_session_seed(pin=pin), pin=pin)
    assert (profile.hardware.concurrency, profile.codec.mediasource_mp4, profile.codec.av1_enabled) == (3, False, True)


def test_a_gpu_that_is_wrong_more_often_keeps_its_share(monkeypatch):
    """The GPU shares are the persona pool's, not a by-product of the choice. Here 19 of 20 NVIDIA machines are wrong
    and no other is. Known-bad: drawing again with any GPU, which leaves NVIDIA 4% of the sessions instead of 48%."""
    monkeypatch.setattr(session_seed, "generate_profile", lambda seed, pin=None: SimpleNamespace(
        seed=seed, gpu=SimpleNamespace(renderer=select_persona(seed)["renderer"])))
    monkeypatch.setattr(session_seed, "wrong_values",
                        lambda p: ["any"] if "NVIDIA" in p.gpu.renderer and p.seed % 20 else [])
    nvidia = sum("NVIDIA" in select_persona(session_seed.new_seed())["renderer"] for _ in range(200))
    assert 60 <= nvidia <= 135, nvidia


def test_tables_with_no_right_machine_are_an_error_and_not_a_hang(monkeypatch):
    monkeypatch.setattr(session_seed, "generate_profile",
                        lambda seed, pin=None: SimpleNamespace(gpu=SimpleNamespace(renderer="a GPU")))
    monkeypatch.setattr(session_seed, "wrong_values", lambda profile: ["codec.av1_enabled"])
    with pytest.raises(RuntimeError, match="a GPU"):
        session_seed.new_seed()


# ── the seed somebody has ──────────────────────────────────────────────────

@pytest.mark.parametrize("seed", [59, 92, 107, 184])
def test_a_seed_in_use_is_never_replaced_and_its_owner_can_repair_it(seed):
    """Each of these has a wrong value and stays the machine it is. `wrong_values` names the pins that repair it, and
    those pins move nothing else."""
    assert resolve_session_seed(seed) == seed
    before = generate_profile(seed)
    keys = session_seed.wrong_values(before)
    assert keys and len(keys) == len(_wrong(before)), keys
    after = generate_profile(seed, pin={key: 8 if key == "hardware.concurrency" else True for key in keys})
    assert session_seed.wrong_values(after) == []
    assert (after.gpu, after.screen, after.audio, after.dark_theme, after.browsing_history) == \
           (before.gpu, before.screen, before.audio, before.dark_theme, before.browsing_history)
