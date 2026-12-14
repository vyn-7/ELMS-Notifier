from __future__ import annotations

import json

import pytest

from src import settings


def test_missing_settings_file_uses_automatic_defaults(tmp_path) -> None:
    doc = settings.load_settings(tmp_path / "settings.json")
    assert doc["channel_id"] is None
    assert doc["ping"] == {"mode": "auto", "id": None}


def test_settings_round_trip_and_private_permissions(tmp_path) -> None:
    path = tmp_path / "settings.json"
    doc = settings.new_settings()
    settings.set_channel(doc, 123456789)
    settings.set_ping(doc, "role", 987654321)
    settings.save_settings(path, doc)

    loaded = settings.load_settings(path)
    assert loaded["channel_id"] == "123456789"
    assert loaded["ping"] == {"mode": "role", "id": "987654321"}
    assert loaded["updated_at"] is not None
    assert path.stat().st_mode & 0o777 == 0o600


def test_ping_modes_clear_stale_targets(tmp_path) -> None:
    doc = settings.new_settings()
    settings.set_ping(doc, "user", 42)
    assert doc["ping"] == {"mode": "user", "id": "42"}
    settings.set_ping(doc, "auto")
    assert doc["ping"] == {"mode": "auto", "id": None}
    settings.set_ping(doc, "everyone")
    assert doc["ping"] == {"mode": "everyone", "id": None}


def test_role_and_user_modes_need_a_target() -> None:
    doc = settings.new_settings()
    with pytest.raises(ValueError):
        settings.set_ping(doc, "role")
    with pytest.raises(ValueError):
        settings.set_ping(doc, "user")


def test_unknown_ping_mode_is_rejected() -> None:
    with pytest.raises(ValueError):
        settings.set_ping(settings.new_settings(), "whisper")


def test_invalid_settings_file_raises(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(settings.SettingsError):
        settings.load_settings(path)


def test_unsupported_version_raises(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"version": 99, "ping": {"mode": "auto"}}), encoding="utf-8")
    with pytest.raises(settings.SettingsError):
        settings.load_settings(path)


def test_invalid_ping_mode_raises(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"version": 1, "channel_id": None, "ping": {"mode": "loud", "id": None}}),
        encoding="utf-8",
    )
    with pytest.raises(settings.SettingsError):
        settings.load_settings(path)


def test_ping_target_must_be_a_numeric_id(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"version": 1, "channel_id": None, "ping": {"mode": "role", "id": "abc"}}),
        encoding="utf-8",
    )
    with pytest.raises(settings.SettingsError):
        settings.load_settings(path)
