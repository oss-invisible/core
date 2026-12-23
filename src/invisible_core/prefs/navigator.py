"""The navigator identity: Firefox on Windows, whatever the host (core-14)."""
from __future__ import annotations

from .._fpforge.declare import fixed
from ..constants import APPVERSION_OVERRIDE, OSCPU_OVERRIDE, PLATFORM_OVERRIDE, USER_AGENT

_SOURCE = "data/retail navigator identity, through constants"

# No general.buildID.override: the binary's own build id follows the binary.
NODES = (
    fixed("general.useragent.override", USER_AGENT, source=_SOURCE),
    fixed("general.platform.override", PLATFORM_OVERRIDE, source=_SOURCE),
    fixed("general.oscpu.override", OSCPU_OVERRIDE, source=_SOURCE),
    fixed("general.appversion.override", APPVERSION_OVERRIDE, source=_SOURCE),
)
