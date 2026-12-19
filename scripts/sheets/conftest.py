"""Collection rule of the sheet tools' tests.

These tests read their data from an opened bundle: the folder named by SHEET_TOOLS_BUNDLE. The bundle is stored encrypted
(data/bundle.tar.gpg) and only the `sheets.yml` round opens it, because that round has the key. Anywhere else (the default
suite, a developer's checkout, a pull request from a fork) the variable is not set, and the test files of this folder are left
out of the collection instead of failing at import.
"""
import os

collect_ignore_glob = [] if os.environ.get("SHEET_TOOLS_BUNDLE") else ["test_*.py"]
