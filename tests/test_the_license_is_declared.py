"""The license of the package is declared in one way everywhere: the PolyForm Noncommercial License 1.0.0 with the additional permission for
commercial use, the MIT License for what was released under it, Apache-2.0 for the files taken from Playwright.

`pyproject.toml` names the three in its license expression and ships the three files; `LICENSE` carries the licensor's Required Notice lines
(the PolyForm terms oblige whoever passes the software on to pass those lines on) and the section that says how a commercial use is licensed;
`LICENSE-MIT` says up to which release the MIT License applies.
"""
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _project():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def test_the_license_expression_names_the_three_licenses_and_ships_their_files():
    project = _project()
    assert project["license"] == "LicenseRef-PolyForm-Noncommercial-1.0.0 AND MIT AND Apache-2.0"
    assert project["license-files"] == ["LICENSE", "LICENSE-MIT", "LICENSE-APACHE"]
    assert all((ROOT / name).is_file() for name in project["license-files"])


def test_the_license_file_is_the_polyform_text_with_the_notice_and_the_commercial_permission():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    notices = [line for line in text.splitlines() if line.startswith("Required Notice:")]
    assert len(notices) == 2 and notices[0].startswith("Required Notice: Copyright (c) "), notices
    assert "# PolyForm Noncommercial License 1.0.0" in text and "<https://polyformproject.org/licenses/noncommercial/1.0.0>" in text
    section = text.split("## Additional permission: commercial use", 1)
    assert len(section) == 2, "the section that licenses a commercial use is not in LICENSE"
    assert "within 30 days" in section[1] and "free license" in section[1] and "case by case" in section[1]


def test_the_mit_file_says_up_to_which_release_it_applies():
    assert (ROOT / "LICENSE-MIT").is_file(), "LICENSE-MIT is not in the repository"
    text = (ROOT / "LICENSE-MIT").read_text(encoding="utf-8")
    assert re.search(r"up to and including \d+\.\d+\.\d+ were released under the MIT License", text) and "MIT License\n\nCopyright (c)" in text
