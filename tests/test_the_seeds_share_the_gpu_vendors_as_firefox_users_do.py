"""The share of each GPU vendor across seeds is the share it has among Firefox users.

The expected figures are Firefox Public Data Report, hardware, week of 2026-12-07
(https://analysis-output.telemetry.mozilla.org/public-data-report/hardware/hwsurvey-weekly.json,
sha256 b43ef7b4d1974da961416bfbca976e653720a5a56bc295e710971e863f90c6a6). What the report gives to other vendors is no
Windows persona, so the seeds share the sum of these three. Only the public call is used: this states what a seed
gives, not how it is drawn.
"""
from __future__ import annotations

import pytest

from invisible_core import generate_profile

pytestmark = pytest.mark.unit

_REPORT_SHARE = {"NVIDIA": 0.1287, "AMD": 0.1418, "Intel": 0.6371}


def test_the_seeds_share_the_gpu_vendors_as_firefox_users_do():
    """Known-bad: until #419 NVIDIA came out of 48 seeds in 100."""
    seeds = 4000
    seen = dict.fromkeys(_REPORT_SHARE, 0)
    for seed in range(seeds):
        renderer = generate_profile(seed).gpu.renderer
        # "ANGLE (NVIDIA, NVIDIA GeForce ...)": the vendor is the first item of the bracket.
        vendor = renderer.split("(", 1)[1].split(",", 1)[0]
        assert vendor in seen, renderer
        seen[vendor] += 1
    total = sum(_REPORT_SHARE.values())
    got = {vendor: round(n / seeds, 3) for vendor, n in seen.items()}
    want = {vendor: round(share / total, 3) for vendor, share in _REPORT_SHARE.items()}
    # 0.025 is over three standard deviations of the largest share at this many seeds.
    assert all(abs(got[v] - want[v]) < 0.025 for v in want), f"seeds {got}, report {want}"
