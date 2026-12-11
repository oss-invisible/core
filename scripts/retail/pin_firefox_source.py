"""Pin files of the Firefox source, exactly as at a release tag, under captures/firefox-<version>-source/.

    python scripts/retail/pin_firefox_source.py <git repo of the source> <tag> <path> [<path> ...]

Each file is read with `git show <tag>:<path>` (never from a working tree, which may carry patches) and stored
gzip -9n (no name, no time) as captures/firefox-<version>-source/<path>.gz, with <path>.meta.json beside it:
the tag, the commit the tag names, the path, the git blob sha1 (sha1 of "blob <size>\\0" + bytes: what git itself
names the file by), the sha256 of the content and its size. The generators read these files with `read_pinned`
and refuse a file whose content is not what its metadata says.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

REPO = Path(__file__).resolve().parents[2]
CAPTURES = REPO / "captures"


def blob_sha1(content: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def source_dir(version: str) -> Path:
    return CAPTURES / f"firefox-{version}-source"


def read_pinned(version: str, path: str) -> bytes:
    """The content of a pinned file; refused when it is not what its metadata names."""
    base = source_dir(version) / path
    gz, meta_file = base.with_name(base.name + ".gz"), base.with_name(base.name + ".meta.json")
    content = gzip.decompress(gz.read_bytes())
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    if meta["path"] != path or meta["size"] != len(content):
        raise SystemExit(f"{path}: its pinned content is not the size or path its metadata names")
    if hashlib.sha256(content).hexdigest() != meta["sha256"] or blob_sha1(content) != meta["git_blob_sha1"]:
        raise SystemExit(f"{path}: its pinned content is not the sha256 or the git blob its metadata names")
    return content


def _git(repo: str, *args: str) -> bytes:
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True).stdout


def pin(repo: str, tag: str, path: str, version: str) -> Dict[str, Any]:
    content = _git(repo, "show", f"{tag}:{path}")
    commit = _git(repo, "rev-parse", f"{tag}^{{commit}}").decode().strip()
    blob = _git(repo, "rev-parse", f"{tag}:{path}").decode().strip()
    if blob_sha1(content) != blob:
        raise SystemExit(f"{path}: git names the blob {blob} and the bytes read are another")
    base = source_dir(version) / path
    base.parent.mkdir(parents=True, exist_ok=True)
    # gzip -9n: level 9, no file name, modification time 0
    base.with_name(base.name + ".gz").write_bytes(gzip.compress(content, 9, mtime=0))
    meta = {"format": "pinned-source/1", "tag": tag, "commit": commit, "path": path, "git_blob_sha1": blob,
            "sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}
    base.with_name(base.name + ".meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    return meta


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 3:
        print(__doc__)
        return 2
    repo, tag, paths = args[0], args[1], args[2:]
    version = tag.removeprefix("FIREFOX_").removesuffix("_RELEASE").replace("_", ".")
    for path in paths:
        meta = pin(repo, tag, path, version)
        print(f"pinned {path} ({meta['size']} bytes, sha256 {meta['sha256'][:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
