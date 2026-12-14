from __future__ import annotations

from dataclasses import dataclass

from src import resolve


@dataclass(frozen=True)
class FakeChannel:
    id: int
    name: str
    position: int


@dataclass(frozen=True)
class FakeRole:
    id: int
    name: str
    position: int


CHANNELS = [
    FakeChannel(1, "general", 0),
    FakeChannel(2, "assignments", 2),
    FakeChannel(3, "random", 1),
    FakeChannel(4, "class-assignments-2026", 3),
]


def test_saved_channel_wins() -> None:
    channel, source = resolve.pick_channel(CHANNELS, saved_id="1")
    assert channel is CHANNELS[0]
    assert source == "saved"


def test_assignment_channel_beats_general() -> None:
    channel, source = resolve.pick_channel(CHANNELS)
    assert channel.id == 2
    assert source == "assignments"


def test_general_channel_is_the_second_choice() -> None:
    channel, source = resolve.pick_channel([CHANNELS[0], CHANNELS[2]])
    assert channel.id == 1
    assert source == "general"


def test_env_channel_is_used_when_names_do_not_match() -> None:
    channel, source = resolve.pick_channel([CHANNELS[2]], env_id="3")
    assert channel.id == 3
    assert source == "env"


def test_env_channel_beats_automatic_assignment_detection() -> None:
    channel, source = resolve.pick_channel(CHANNELS, env_id="1")
    assert channel.id == 1
    assert source == "env"


def test_first_writable_channel_is_the_last_resort() -> None:
    channel, source = resolve.pick_channel(
        [FakeChannel(5, "random", 1), FakeChannel(6, "off-topic", 0)]
    )
    assert channel.id == 6
    assert source == "first"


def test_unwritable_saved_channel_falls_back() -> None:
    channel, source = resolve.pick_channel(
        CHANNELS,
        saved_id="2",
        is_writable=lambda candidate: candidate.id != 2,
    )
    assert channel.id == 4
    assert source == "assignments"


def test_no_writable_channel_returns_none() -> None:
    channel, source = resolve.pick_channel(CHANNELS, is_writable=lambda candidate: False)
    assert channel is None
    assert source == "none"


def test_assignment_role_is_preferred() -> None:
    roles = [
        FakeRole(1, "@everyone", 0),
        FakeRole(2, "Students", 1),
        FakeRole(3, "Assignments", 2),
    ]
    role, source = resolve.pick_role(roles)
    assert role.id == 3
    assert source == "assignments"


def test_saved_role_wins() -> None:
    roles = [FakeRole(2, "Students", 1), FakeRole(3, "Assignments", 2)]
    role, source = resolve.pick_role(roles, saved_id="2")
    assert role.id == 2
    assert source == "saved"


def test_no_assignment_role_means_everyone() -> None:
    roles = [FakeRole(1, "@everyone", 0), FakeRole(2, "Students", 1)]
    role, source = resolve.pick_role(roles)
    assert role is None
    assert source == "everyone"
