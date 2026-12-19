"""Local configuration of the sheet tools.

Everything that belongs to one workspace (where its documents live, which rule titles its documents use, the words its sheets are
written in, who its committers are) is read from one JSON file that is never published. The tools hold no such value themselves.

The file is the one named by the environment variable ``SHEET_TOOLS_CONFIG``; without it, ``local.json`` beside this module.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

ENV = "SHEET_TOOLS_CONFIG"
DEFAULT_NAME = "local.json"


class ConfigError(RuntimeError):
    """The local configuration is missing, unreadable, or lacks a value a tool asked for."""


def config_path() -> Path:
    given = os.environ.get(ENV)
    return Path(given) if given else Path(__file__).resolve().parent / DEFAULT_NAME


def load() -> Dict[str, Any]:
    """The whole configuration. A missing or malformed file is an error that names the file and the variable."""
    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError("no local configuration at %s: write it, or point %s at one" % (path, ENV)) from None
    except ValueError as exc:
        raise ConfigError("%s is not JSON: %s" % (path, exc)) from None
    if not isinstance(data, dict):
        raise ConfigError("%s must hold a JSON object" % path)
    return data


def section(tool: str) -> Dict[str, Any]:
    """The values of one tool: the shared top-level sections ``paths``, ``repos`` and ``identities``, then the tool's own object
    under ``tools.<tool>`` (its tables and its words). A tool that asks for a section the file lacks gets an error, never a default."""
    data = load()
    tools = data.get("tools", {})
    if tool not in tools:
        raise ConfigError("%s has no section tools.%s" % (config_path(), tool))
    merged = {key: data.get(key, {}) for key in ("paths", "repos", "identities")}
    merged.update(tools[tool])
    return merged
