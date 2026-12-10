"""The license of the package is declared in one way everywhere: the PolyForm Noncommercial License 1.0.0 with the additional permission for
commercial use, in one file (`LICENSE`), and Apache-2.0 for the files taken from Playwright (`LICENSE-APACHE`).

`pyproject.toml` names the two in its license expression and ships the two files; `LICENSE` carries the licensor's Required Notice lines
(the PolyForm terms oblige whoever passes the software on to pass those lines on) and the section that says how a commercial use is licensed;
the license files at the root of the repository are those two and no others, and the classifiers carry no `License ::` entry.
"""
import re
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


def test_the_license_files_at_the_root_are_exactly_the_two_that_the_package_ships():
    names = set()
    for pattern in ("LICEN[CS]E*", "COPYING*", "NOTICE*"):
        names |= {path.name for path in ROOT.glob(pattern) if path.is_file()}
    assert names == {"LICENSE", "LICENSE-APACHE"} == set(_project()["license-files"]), sorted(names)


def test_the_expression_is_the_declaration_and_is_made_of_the_two_identifiers():
    project = _project()
    identifiers = re.split(r"\s+AND\s+", project["license"])
    assert sorted(identifiers) == ["Apache-2.0", "LicenseRef-PolyForm-Noncommercial-1.0.0"], identifiers
    # PEP 639: the License-Expression field is the declaration, so no `License ::` classifier sits beside it.
    assert [c for c in project["classifiers"] if c.startswith("License ::")] == []
