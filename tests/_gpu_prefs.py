"""The GPU a page reads, out of the prefs of a session: ONE pref (`zoom.stealth.webgl.persona`, `_webgl_personas.WEBGL_PERSONA_PREF`) holds the renderer, the
vendor and the integer parameters, and a test that asks one of them asks it here."""
from __future__ import annotations

from typing import Any, Dict, Mapping

from invisible_core._webgl_personas import WEBGL_PERSONA_PREF, parse_webgl_persona


def gpu_of(prefs: Mapping[str, Any]) -> Dict[str, str]:
    """``{renderer, vendor, int_params}`` of the prefs of a session."""
    return parse_webgl_persona(prefs[WEBGL_PERSONA_PREF])
