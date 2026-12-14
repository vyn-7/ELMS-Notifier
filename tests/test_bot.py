from __future__ import annotations

import asyncio

from src import bot, config


def test_bot_registers_the_documented_commands(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "settings.json")
    instance = bot.build_bot()
    names = {command.name for command in instance.tree.get_commands()}
    assert names == {"settings", "set-channel", "set-ping", "test", "check", "status"}


def test_bot_clears_global_commands_once(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "settings.json")
    instance = bot.build_bot()
    instance._connection.application_id = 123456
    calls: list[tuple[int, list[dict]]] = []

    async def fake_upsert(application_id, payload):
        calls.append((application_id, payload))

    monkeypatch.setattr(instance.http, "bulk_upsert_global_commands", fake_upsert)
    asyncio.run(instance._clear_global_commands())
    asyncio.run(instance._clear_global_commands())
    assert calls == [(123456, [])]


def test_check_result_labels() -> None:
    assert bot._describe_result(0) == "completed"
    assert bot._describe_result(2) == "session expired"
    assert bot._describe_result(99).startswith("exit code")
