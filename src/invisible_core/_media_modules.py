"""The media modules a new profile starts with: OpenH264 and Widevine, which the browser archive ships in `media-modules/`.

A retail a user has had for a while holds them in its profile. Firefox looks for them there alone (`GMPProvider.sys.mjs`: the folder
`<profile>/<id>/<version>`), so a new profile answers the H.264 codecs and the EME access of a first page without them until its own
download has ended. This copies them in and gives the prefs that say they are installed, as after an installation
(`GMPInstallManager.sys.mjs`), for the one writer of the profile (`launch.write_user_js`), which writes them into `prefs.js`.

`media-modules/modules.json` says the abi, the date the catalogue was read for these versions, and each module's version and sha512.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .seal import read_engine_identity, resource_root

FOLDER = "media-modules"
INDEX = "modules.json"
#: The EME module: Firefox hides it when `media.eme.enabled` is off (`GMPUtils.isPluginHidden`).
EME_MODULE = "gmp-widevinecdm"


def _turned_off(name: str, prefs: Mapping[str, Any]) -> bool:
    """Whether the caller's prefs are ones under which Firefox does not install this module (`GMPInstallManager.sys.mjs`)."""
    off = ["media.gmp-provider.enabled", "media.%s.enabled" % name, "media.%s.visible" % name]
    if name == EME_MODULE:
        off.append("media.eme.enabled")
    return any(prefs.get(pref) is False for pref in off)


def place_media_modules(profile_dir: Path, *, engine: "Optional[str]", prefs: Mapping[str, Any]) -> Dict[str, Any]:
    """Copies the modules of `engine` into a profile no browser has written yet (no `prefs.js`) and answers the prefs that declare them;
    nothing, and no copy, for a used profile, for an engine without `media-modules/` or without an engine to look beside.

    The prefs are answered after the last file: a copy that stops half way raises and leaves none, and Firefox reads no folder that no pref
    names."""
    if engine is None or (profile_dir / "prefs.js").exists():
        return {}
    root = resource_root(engine) / FOLDER
    if not (root / INDEX).is_file():
        return {}
    index = json.loads((root / INDEX).read_text(encoding="utf-8"))
    modules = {name: of for name, of in index["modules"].items() if not _turned_off(name, prefs)}
    if not modules:
        return {}
    date = int(datetime.strptime(index["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    declared: Dict[str, Any] = {
        # The last check is the day the catalogue served these versions: Firefox asks it again at its first idle, as a retail reopened after
        # some days, and downloads nothing while the versions are these.
        "media.gmp-manager.lastCheck": date,
        "media.gmp-manager.buildID": read_engine_identity(engine).platform_build_id,
        # Without it the service clears the module folders at start (`GMPServiceParent.cpp`, `ClearStorage`).
        "media.gmp.storage.version.observed": 1,
    }
    for name, of in modules.items():
        source = root / name / of["version"]
        target = profile_dir / name / of["version"]
        target.mkdir(parents=True, exist_ok=True)
        for file in sorted(source.iterdir()):
            shutil.copyfile(file, target / file.name)
            (target / file.name).chmod(0o700)   # the mode `GMPExtractor` gives what it extracts
        declared.update({
            "media.%s.version" % name: of["version"],
            "media.%s.hashValue" % name: of["sha512"],
            "media.%s.abi" % name: index["abi"],
            "media.%s.lastUpdate" % name: date,
        })
    return declared
