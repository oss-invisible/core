"""The license of the package is declared in one way everywhere: the PolyForm Noncommercial License 1.0.0 with the additional permission for
commercial use, in one file (`LICENSE`), and Apache-2.0 for the files taken from Playwright (`LICENSE-APACHE`).

`pyproject.toml` names the two in its license expression and ships the two files; `LICENSE` carries the licensor's Required Notice lines
(the PolyForm terms oblige whoever passes the software on to pass those lines on) and the section that says how a commercial use is licensed;
no other license file is in the repository, and no file of the package declares another license for itself.
"""
import re
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _project():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def test_the_license_expression_names_the_two_licenses_and_ships_their_files():
    project = _project()
    assert project["license"] == "LicenseRef-PolyForm-Noncommercial-1.0.0 AND Apache-2.0"
    assert project["license-files"] == ["LICENSE", "LICENSE-APACHE"]
    assert all((ROOT / name).is_file() for name in project["license-files"])


def test_the_license_file_is_the_polyform_text_with_the_notice_and_the_commercial_permission():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    notices = [line for line in text.splitlines() if line.startswith("Required Notice:")]
    assert len(notices) == 2 and notices[0].startswith("Required Notice: Copyright (c) "), notices
    assert "# PolyForm Noncommercial License 1.0.0" in text and "<https://polyformproject.org/licenses/noncommercial/1.0.0>" in text
    section = text.split("## Additional permission: commercial use", 1)
    assert len(section) == 2, "the section that licenses a commercial use is not in LICENSE"
    assert "within 30 days" in section[1] and "free license" in section[1] and "case by case" in section[1]


def test_the_apache_file_is_present_and_no_other_license_file_is():
    assert (ROOT / "LICENSE-APACHE").is_file(), "LICENSE-APACHE is not in the repository"
    assert not (ROOT / "LICENSE-MIT").exists(), "LICENSE-MIT is in the repository"


def test_no_file_of_the_package_declares_the_mit_license_for_itself():
    declaring = re.compile(r"MIT License|MIT licen[sc]e|MIT package|License-Expression.*MIT|License :: OSI Approved :: MIT", re.IGNORECASE)
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8").split(chr(0))
    skip = {"PUBLISHED.json", "tests/test_the_license_is_declared.py"}
    found = []
    for name in filter(None, tracked):
        path = ROOT / name
        if name in skip or not path.is_file() or path.suffix in {".png", ".ico", ".gz", ".zip", ".woff", ".woff2"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        found += [f"{name}:{n}" for n, line in enumerate(text.splitlines(), 1) if declaring.search(line)]
    assert not found, found
