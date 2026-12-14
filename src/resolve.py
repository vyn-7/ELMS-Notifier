"""Choose the announcement channel and ping role from a Discord guild.

The rules are intentionally boring so the bot behaves the same way on every
restart: an explicit ``/set-channel`` choice wins, then ``DISCORD_CHANNEL_ID``,
then a channel whose name contains "assignment", then the usual "general"
channel, then the first usable channel.
"""

from __future__ import annotations

from typing import Callable, Iterable, Protocol, TypeVar


class NamedChannel(Protocol):
    id: int
    name: str
    position: int


class NamedRole(Protocol):
    id: int
    name: str
    position: int


ChannelT = TypeVar("ChannelT", bound=NamedChannel)
RoleT = TypeVar("RoleT", bound=NamedRole)


def _assignment_score(name: str) -> int | None:
    lowered = name.strip().lower()
    if lowered == "assignments":
        return 0
    if lowered == "assignment":
        return 1
    if "assignments" in lowered:
        return 2
    if "assignment" in lowered:
        return 3
    return None


def _general_score(name: str) -> int | None:
    lowered = name.strip().lower()
    if lowered == "general":
        return 0
    if "general" in lowered:
        return 1
    return None


def pick_channel(
    channels: Iterable[ChannelT],
    *,
    saved_id: str | int | None = None,
    env_id: str | int | None = None,
    is_writable: Callable[[ChannelT], bool] | None = None,
) -> tuple[ChannelT | None, str]:
    """Return ``(channel, source)`` using the documented fallback order."""

    candidates = [channel for channel in channels if is_writable is None or is_writable(channel)]
    if not candidates:
        return None, "none"

    by_id = {str(channel.id): channel for channel in candidates}
    if saved_id is not None and str(saved_id) in by_id:
        return by_id[str(saved_id)], "saved"
    if env_id is not None and str(env_id) in by_id:
        return by_id[str(env_id)], "env"

    named = [
        (score, channel.position, channel)
        for channel in candidates
        if (score := _assignment_score(channel.name)) is not None
    ]
    if named:
        return min(named, key=lambda row: (row[0], row[1]))[2], "assignments"

    general = [
        (score, channel.position, channel)
        for channel in candidates
        if (score := _general_score(channel.name)) is not None
    ]
    if general:
        return min(general, key=lambda row: (row[0], row[1]))[2], "general"

    return min(candidates, key=lambda channel: channel.position), "first"


def _is_default_role(role: object) -> bool:
    is_default = getattr(role, "is_default", None)
    return bool(is_default()) if callable(is_default) else False


def pick_role(
    roles: Iterable[RoleT],
    *,
    saved_id: str | int | None = None,
) -> tuple[RoleT | None, str]:
    """Return ``(role, source)``; ``None`` means use ``@everyone``."""

    candidates = [role for role in roles if not _is_default_role(role)]
    by_id = {str(role.id): role for role in candidates}
    if saved_id is not None and str(saved_id) in by_id:
        return by_id[str(saved_id)], "saved"

    named = [
        (score, role.position, role)
        for role in candidates
        if (score := _assignment_score(role.name)) is not None
    ]
    if named:
        return min(named, key=lambda row: (row[0], row[1]))[2], "assignments"

    return None, "everyone"
