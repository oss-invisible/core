"""The zone names are read in parts, one machine each: every case is in exactly one part, and ci.yml runs every part."""
import importlib.util
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "retail" / "zone_names_on_windows.py"
JOB = "zone-names-are-the-ones-of-windows"


def _script():
    spec = importlib.util.spec_from_file_location("zone_names_on_windows", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _job():
    return yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"][JOB]


def problems(job, cases, share) -> list[str]:
    """Why some case would not be read by the job, or []."""
    parts = ((job.get("strategy") or {}).get("matrix") or {}).get("part") or []
    calls = [m for s in job.get("steps") or [] for m in re.findall(r'--part "\$\{\{ matrix.part \}\}/(\d+)"', str(s.get("run", "")))]
    if len(calls) != 1:
        return ["the job does not hand its part to the script once"]
    of = int(calls[0])
    read = sorted(index for part in parts if 1 <= part <= of for index, _ in share(f"{part}/{of}"))
    if read != list(range(len(cases))):
        return [f"the parts {parts} of {of} read the cases {read}, not each of the {len(cases)} once"]
    return []


def test_the_parts_of_ci_read_every_case_once():
    script = _script()
    assert problems(_job(), script.CASES, script.share) == []
    for of in (1, 2, 3, 5, len(script.CASES)):
        assert sorted(i for part in range(1, of + 1) for i, _ in script.share(f"{part}/{of}")) == list(range(len(script.CASES)))


def test_a_part_that_is_not_run_or_a_wrong_count_is_red():
    script = _script()
    job = _job()
    job["strategy"]["matrix"]["part"] = [1, 2, 3]
    assert any("not each of the" in p for p in problems(job, script.CASES, script.share))
    job = _job()
    step = next(s for s in job["steps"] if "--part" in str(s.get("run", "")))
    step["run"] = step["run"].replace('/4"', '/5"')
    assert any("not each of the" in p for p in problems(job, script.CASES, script.share))
    with pytest.raises(SystemExit):
        script.share("5/4")
