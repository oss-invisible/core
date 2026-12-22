"""Temporary, never merged: each surface of the 200,000 seeds both ways, from ONE computation of the per-seed sha256s."""
import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "src"), str(HERE)]
import _every_value_of_a_seed as judge  # noqa: E402


def both(shas):
    step = 32 * 10_000
    parts = [hashlib.sha256(shas[i:i + step]).digest() for i in range(0, len(shas), step)]
    assert len(shas) == 32 * 200_000 and len(parts) == 20
    return hashlib.sha256(shas).hexdigest(), hashlib.sha256(b"".join(parts)).hexdigest()


def hands(seeds):
    return b"".join(hashlib.sha256(json.dumps(judge._plain(judge._hand(s)), sort_keys=True).encode("ascii")).digest()
                    for s in seeds)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "wide-as-before":
        os.environ[judge.AS_THREE] = "1"
    seeds = judge._seeds(200_000)
    if mode == "hand":
        with ProcessPoolExecutor() as pool:
            out = {"hand": b"".join(pool.map(hands, [seeds[i:i + 500] for i in range(0, len(seeds), 500)]))}
    else:
        out = judge._each(seeds, "no pin", jobs=None)
    for surface, shas in out.items():
        print("REGEN|%s|%s|%s|%s|%s" % (mode, sys.platform, surface, *both(shas)))
