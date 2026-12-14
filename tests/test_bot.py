from __future__ import annotations

from src import bot, config


def test_bot_registers_the_documented_commands(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "settings.json")
    instance = bot.build_bot()
    names = {command.name for command in instance.tree.get_commands()}
    assert names == {"settings", "set-channel", "set-ping", "test", "check", "status"}


def test_check_result_labels() -> None:
    assert bot._describe_result(0) == "completed"
    assert bot._describe_result(2) == "session expired"
    assert bot._describe_result(99).startswith("exit code")
