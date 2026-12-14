"""Persistent Discord settings: announcement channel and ping target.

The file is small, private, and cached alongside ``state.json`` between
GitHub Actions runs. Slash commands are the only writers.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import TIMEZONE

SETTINGS_VERSION = 1
PING_MODES = ("auto", "everyone", "role", "user", "none")


class SettingsError(RuntimeError):
    """Raised when the settings file exists but cannot be trusted."""


def new_settings() -> dict[str, Any]:
    return {
        "version": SETTINGS_VERSION,
        "channel_id": None,
        "ping": {"mode": "auto", "id": None},
        "updated_at": None,
    }


def load_settings(path: Path) -> dict[str, Any]:
    """Load settings, or return defaults when the file is absent."""

    if not path.exists():
        return new_settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SettingsError("settings file is unreadable") from exc
    if not isinstance(data, dict):
        raise SettingsError("settings file is not a JSON object")
    if data.get("version") != SETTINGS_VERSION:
        raise SettingsError("unsupported settings version")

    channel_id = data.get("channel_id")
    if channel_id is not None and not isinstance(channel_id, str):
        raise SettingsError("channel_id must be a string or null")

    ping = data.get("ping")
    if not isinstance(ping, dict):
        raise SettingsError("ping must be an object")
    mode = ping.get("mode")
    if mode not in PING_MODES:
        raise SettingsError("ping mode is invalid")
    target_id = ping.get("id")
    if target_id is not None and not isinstance(target_id, str):
        raise SettingsError("ping id must be a string or null")
    if target_id and mode in {"role", "user"} and not target_id.isdigit():
        raise SettingsError("ping id must be a numeric Discord ID")

    return {
        "version": SETTINGS_VERSION,
        "channel_id": channel_id or None,
        "ping": {"mode": mode, "id": target_id or None},
        "updated_at": data.get("updated_at"),
    }


def save_settings(path: Path, doc: dict[str, Any]) -> None:
    """Atomically write settings with owner-only permissions."""

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def set_channel(doc: dict[str, Any], channel_id: int | str | None) -> None:
    doc["channel_id"] = str(channel_id) if channel_id is not None else None
    doc["updated_at"] = datetime.now(TIMEZONE).isoformat()


def set_ping(doc: dict[str, Any], mode: str, target_id: int | str | None = None) -> None:
    if mode not in PING_MODES:
        raise ValueError(f"unknown ping mode: {mode}")
    if mode in {"role", "user"} and target_id is None:
        raise ValueError(f"ping mode {mode} needs a target id")
    doc["ping"] = {
        "mode": mode,
        "id": str(target_id) if target_id is not None and mode in {"role", "user"} else None,
    }
    doc["updated_at"] = datetime.now(TIMEZONE).isoformat()
