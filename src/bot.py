"""Long-running Discord gateway bot with slash commands.

GitHub Actions jobs are capped at six hours. This bot is started by the
workflow, stays online for the configured window (the workflow uses 335
minutes), and then exits cleanly. The workflow's final step dispatches the next
run, so the chain covers the whole day with only a short hand-off gap.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import datetime, timedelta
from typing import Optional

import discord
from discord import app_commands

from . import config, discord_notify, resolve, settings
from . import main as notifier
from .config import TIMEZONE
from .models import PingTarget

log = logging.getLogger("elms.bot")

MANAGE_HINT = "Only the server owner or a member with **Manage Server** can use this command."


def _describe_result(code: int) -> str:
    return {
        0: "completed",
        1: "failed (see bot logs)",
        2: "session expired",
    }.get(code, f"exit code {code}")


def _format_dt(value: datetime | None) -> str:
    if value is None:
        return "not yet"
    return f"{discord.utils.format_dt(value, 'F')} ({discord.utils.format_dt(value, 'R')})"


class ElmsBot(discord.Client):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self._settings_notice = ""
        self.settings = self._load_settings()
        self.started_at = datetime.now(TIMEZONE)
        self.last_check: datetime | None = None
        self.next_check: datetime | None = None
        self.last_result = "waiting for the first check"
        self.check_lock = asyncio.Lock()
        self.stop_event = asyncio.Event()
        self._synced_guilds: set[int] = set()
        self._globals_cleared = False

        run_minutes = max(0, config.BOT_RUN_MINUTES)
        self.run_minutes = min(run_minutes, config.BOT_MAX_RUN_MINUTES) if run_minutes else 0
        self.check_minutes = config.BOT_CHECK_MINUTES

    def _load_settings(self) -> dict:
        try:
            doc = settings.load_settings(config.SETTINGS_PATH)
        except settings.SettingsError:
            backup = config.SETTINGS_PATH.with_name(
                f"settings.corrupt-{datetime.now(TIMEZONE).strftime('%Y%m%d-%H%M%S')}.json"
            )
            try:
                shutil.copy2(config.SETTINGS_PATH, backup)
            except OSError:
                pass
            doc = settings.new_settings()
            self._settings_notice = "Settings file was corrupt; restored automatic defaults."
            log.error("%s", self._settings_notice)
        settings.save_settings(config.SETTINGS_PATH, doc)
        return doc

    def primary_guild(self) -> discord.Guild | None:
        if config.DISCORD_GUILD_ID:
            try:
                guild = self.get_guild(int(config.DISCORD_GUILD_ID))
            except ValueError:
                guild = None
            if guild is not None:
                return guild
            log.warning("DISCORD_GUILD_ID is not a server the bot can see; using the first server.")
        return self.guilds[0] if self.guilds else None

    def _writable_channel(self, guild: discord.Guild, channel: discord.abc.GuildChannel) -> bool:
        if not isinstance(channel, discord.abc.Messageable):
            return False
        me = guild.me
        if me is None:
            return False
        permissions = channel.permissions_for(me)
        return (
            permissions.view_channel
            and permissions.send_messages
            and permissions.embed_links
            and permissions.attach_files
        )

    def resolve_channel(
        self, guild: discord.Guild
    ) -> tuple[discord.abc.Messageable | None, str]:
        channels = list(guild.text_channels)
        return resolve.pick_channel(
            channels,
            saved_id=self.settings.get("channel_id"),
            env_id=config.DISCORD_CHANNEL_ID or None,
            is_writable=lambda channel: self._writable_channel(guild, channel),
        )

    def resolve_ping(self, guild: discord.Guild) -> tuple[PingTarget, str]:
        ping = self.settings.get("ping") or {}
        mode = ping.get("mode", "auto")
        target_id = ping.get("id")

        if mode == "none":
            return PingTarget("none", label="No ping"), "saved"
        if mode == "everyone":
            return PingTarget("everyone", label="@everyone"), "saved"
        if mode == "role" and target_id:
            try:
                role_id = int(target_id)
            except (TypeError, ValueError):
                role_id = None
            role = guild.get_role(role_id) if role_id is not None else None
            if role is not None and not role.is_default():
                return PingTarget("role", str(role.id), role.mention), "saved"
            log.warning("Configured ping role no longer exists; falling back to auto.")
        if mode == "user" and target_id:
            return PingTarget("user", str(target_id), f"<@{target_id}>"), "saved"

        role, _ = resolve.pick_role(guild.roles)
        if role is not None:
            return PingTarget("role", str(role.id), role.mention), "assignments"
        return PingTarget("everyone", label="@everyone"), "everyone"

    def channel_source_label(self, source: str) -> str:
        return {
            "saved": "set with /set-channel",
            "assignments": "auto-detected by channel name",
            "general": "general channel fallback",
            "env": "DISCORD_CHANNEL_ID fallback",
            "first": "first writable channel",
        }.get(source, source)

    def ping_source_label(self, source: str) -> str:
        return {
            "saved": "set with /set-ping",
            "assignments": "auto-detected assignment role",
            "everyone": "@everyone fallback",
        }.get(source, source)

    async def setup_hook(self) -> None:
        if self.run_minutes:
            asyncio.create_task(self._timed_stop())
        asyncio.create_task(self._check_loop())

    async def _timed_stop(self) -> None:
        log.info("Staying online for %d minute(s).", self.run_minutes)
        await asyncio.sleep(self.run_minutes * 60)
        log.info("Run window finished; closing the Discord connection.")
        self.stop_event.set()
        await self.close()

    async def on_error(self, event_method: str, /, *args: object, **kwargs: object) -> None:
        # The default handler prints a traceback, which can include request
        # details. Keep public Actions logs to the event name only.
        log.error("Discord event %s failed.", event_method)

    async def on_ready(self) -> None:
        log.info("Connected to Discord.")
        await self.change_presence(
            status=discord.Status.online,
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name="ELMS assignments",
            ),
        )
        await self._sync_commands()
        guild = self.primary_guild()
        if guild is None:
            log.error(
                "The bot is not in any server. Invite it with the bot and "
                "applications.commands scopes, then restart the workflow."
            )
        else:
            channel, channel_source = self.resolve_channel(guild)
            _ping, ping_source = self.resolve_ping(guild)
            log.info(
                "Announcement settings resolved (channel source: %s, ping source: %s).",
                channel_source,
                ping_source,
            )
            if self._settings_notice:
                try:
                    await asyncio.to_thread(
                        discord_notify.send_alert,
                        self._settings_notice,
                        getattr(channel, "id", None),
                    )
                    self._settings_notice = ""
                except Exception as exc:
                    log.error("Could not send settings notice: %s", type(exc).__name__)

    async def _clear_global_commands(self) -> None:
        """Remove application-wide commands left by older builds.

        This bot registers its commands per guild so updates are immediate.
        Global commands from older versions would otherwise stay visible in
        every server the bot joins and cannot be removed by a guild sync.
        """

        if self._globals_cleared or self.application_id is None:
            return
        try:
            await self.http.bulk_upsert_global_commands(self.application_id, [])
        except discord.HTTPException as exc:
            log.error("Could not clear global slash commands (%s).", type(exc).__name__)
            return
        self._globals_cleared = True
        log.info("Global slash commands cleared.")

    async def _sync_commands(self) -> None:
        await self._clear_global_commands()
        guilds = list(self.guilds)
        if config.DISCORD_GUILD_ID:
            try:
                guild = self.get_guild(int(config.DISCORD_GUILD_ID))
            except ValueError:
                guild = None
            if guild is not None:
                guilds = [guild]

        for guild in guilds:
            if guild.id in self._synced_guilds:
                continue
            self.tree.copy_global_to(guild=guild)
            try:
                await self.tree.sync(guild=guild)
            except discord.HTTPException as exc:
                log.error("Could not sync slash commands (%s).", type(exc).__name__)
                continue
            self._synced_guilds.add(guild.id)
            log.info("Slash commands synced.")

    async def on_guild_join(self, guild: discord.Guild) -> None:
        log.info("Joined a server; syncing slash commands.")
        self.tree.copy_global_to(guild=guild)
        try:
            await self.tree.sync(guild=guild)
            self._synced_guilds.add(guild.id)
        except discord.HTTPException as exc:
            log.error("Could not sync slash commands (%s).", type(exc).__name__)

    async def check_now(self) -> str:
        """Run one ELMS pass and return a short human-readable result."""

        guild = self.primary_guild()
        if guild is None:
            self.last_result = "no Discord server"
            return self.last_result
        channel, _ = self.resolve_channel(guild)
        if channel is None:
            self.last_result = "no writable announcement channel"
            return self.last_result
        ping, _ = self.resolve_ping(guild)

        if self.check_lock.locked():
            return "is already running"

        async with self.check_lock:
            self.last_check = datetime.now(TIMEZONE)
            self.last_result = "running"
            log.info("Checking ELMS.")
            try:
                code = await asyncio.to_thread(notifier.run, False, channel.id, ping)
            except Exception as exc:
                log.error("Check crashed: %s.", type(exc).__name__)
                self.last_result = f"crashed ({type(exc).__name__})"
                return self.last_result
            self.last_result = _describe_result(code)
            log.info("Check finished: %s.", self.last_result)
            return self.last_result

    async def _check_loop(self) -> None:
        await self.wait_until_ready()
        await asyncio.sleep(3)
        while not self.is_closed():
            try:
                await self.check_now()
            except Exception as exc:  # keep the loop alive for the whole job
                log.error("Check loop iteration failed: %s.", type(exc).__name__)
                self.last_result = f"crashed ({type(exc).__name__})"
            self.next_check = datetime.now(TIMEZONE) + timedelta(minutes=self.check_minutes)
            log.info("Next ELMS check at %s.", self.next_check.isoformat(timespec="seconds"))
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=self.check_minutes * 60)
                break
            except asyncio.TimeoutError:
                continue


def build_bot() -> ElmsBot:
    bot = ElmsBot()

    async def manage_check(interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise app_commands.CheckFailure("This command only works inside a server.")
        member = interaction.user
        if isinstance(member, discord.Member):
            if interaction.guild.owner_id == member.id:
                return True
            if member.guild_permissions.manage_guild:
                return True
        if await bot.is_owner(member):
            return True
        raise app_commands.CheckFailure(MANAGE_HINT)

    def require_guild(interaction: discord.Interaction) -> discord.Guild:
        if interaction.guild is None:
            raise app_commands.CheckFailure("This command only works inside a server.")
        return interaction.guild

    @bot.tree.command(
        name="settings",
        description="Show the announcement channel, ping target, and bot status.",
    )
    @app_commands.guild_only()
    async def settings_command(interaction: discord.Interaction) -> None:
        guild = require_guild(interaction)
        channel, channel_source = bot.resolve_channel(guild)
        ping, ping_source = bot.resolve_ping(guild)
        embed = discord.Embed(
            title="ELMS Notifier settings",
            color=0x2F80ED,
            timestamp=datetime.now(TIMEZONE),
        )
        embed.add_field(
            name="Announcement channel",
            value=(
                f"{channel.mention}\n-# {bot.channel_source_label(channel_source)}"
                if channel
                else "Not configured"
            ),
            inline=False,
        )
        embed.add_field(
            name="Ping",
            value=f"{ping.label or ping.mention() or 'No ping'}\n-# {bot.ping_source_label(ping_source)}",
            inline=False,
        )
        embed.add_field(
            name="Check interval",
            value=f"Every {bot.check_minutes} minute(s)",
            inline=True,
        )
        embed.add_field(name="Last check", value=_format_dt(bot.last_check), inline=True)
        embed.add_field(name="Next check", value=_format_dt(bot.next_check), inline=True)
        embed.add_field(name="Last result", value=bot.last_result, inline=True)
        embed.add_field(name="Online since", value=_format_dt(bot.started_at), inline=True)
        embed.set_footer(
            text="Set values with /set-channel and /set-ping. The bot works without a saved setting."
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot.tree.command(
        name="set-channel",
        description="Choose the channel where new assignments are announced.",
    )
    @app_commands.describe(channel="The text channel that should receive assignment posts.")
    @app_commands.guild_only()
    @app_commands.check(manage_check)
    async def set_channel_command(
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        guild = require_guild(interaction)
        permissions = channel.permissions_for(guild.me)
        missing = []
        if not permissions.view_channel:
            missing.append("View Channel")
        if not permissions.send_messages:
            missing.append("Send Messages")
        if not permissions.embed_links:
            missing.append("Embed Links")
        if not permissions.attach_files:
            missing.append("Attach Files")
        if missing:
            await interaction.response.send_message(
                f"I cannot post in {channel.mention}. Missing: {', '.join(missing)}.",
                ephemeral=True,
            )
            return

        settings.set_channel(bot.settings, channel.id)
        settings.save_settings(config.SETTINGS_PATH, bot.settings)
        await interaction.response.send_message(
            f"Announcements will now be posted in {channel.mention}.",
            ephemeral=True,
        )

    @bot.tree.command(
        name="set-ping",
        description="Choose who is pinged on the first message of each new assignment.",
    )
    @app_commands.describe(
        target="What to ping. Auto follows a role named assignment/assignments, then @everyone.",
        role="Required when target is role.",
        user="Required when target is user.",
    )
    @app_commands.choices(
        target=[
            app_commands.Choice(
                name="Auto-detect (assignment role, else @everyone)", value="auto"
            ),
            app_commands.Choice(name="Everyone", value="everyone"),
            app_commands.Choice(name="A role", value="role"),
            app_commands.Choice(name="A user", value="user"),
            app_commands.Choice(name="No ping", value="none"),
        ]
    )
    @app_commands.guild_only()
    @app_commands.check(manage_check)
    async def set_ping_command(
        interaction: discord.Interaction,
        target: str,
        role: Optional[discord.Role] = None,
        user: Optional[discord.Member] = None,
    ) -> None:
        guild = require_guild(interaction)
        warning = ""

        if target == "role":
            if role is None:
                await interaction.response.send_message(
                    "Choose a role too: `/set-ping target:role role:@Assignments`.",
                    ephemeral=True,
                )
                return
            if role.is_default():
                await interaction.response.send_message(
                    "That is the @everyone role. Use `/set-ping target:everyone` instead.",
                    ephemeral=True,
                )
                return
            if not role.mentionable and not guild.me.guild_permissions.mention_everyone:
                warning = (
                    " The role is not mentionable, so enable **Allow anyone to @mention this role** "
                    "or the ping will not notify members."
                )
            settings.set_ping(bot.settings, "role", role.id)
            expected = role.mention
        elif target == "user":
            if user is None:
                await interaction.response.send_message(
                    "Choose a user too: `/set-ping target:user user:@Name`.",
                    ephemeral=True,
                )
                return
            settings.set_ping(bot.settings, "user", user.id)
            expected = user.mention
        elif target == "everyone":
            if not guild.me.guild_permissions.mention_everyone:
                warning = " I do not have **Mention Everyone**, so the ping will not notify members."
            settings.set_ping(bot.settings, "everyone")
            expected = "@everyone"
        elif target == "none":
            settings.set_ping(bot.settings, "none")
            expected = "nobody"
        else:
            settings.set_ping(bot.settings, "auto")
            ping, _ = bot.resolve_ping(guild)
            expected = ping.label or ping.mention() or "@everyone"

        settings.save_settings(config.SETTINGS_PATH, bot.settings)
        await interaction.response.send_message(
            f"New assignments will ping {expected}.{warning}",
            ephemeral=True,
        )

    @bot.tree.command(
        name="test",
        description="Send a test announcement to the configured channel.",
    )
    @app_commands.guild_only()
    @app_commands.check(manage_check)
    async def test_command(interaction: discord.Interaction) -> None:
        guild = require_guild(interaction)
        channel, _ = bot.resolve_channel(guild)
        ping, _ = bot.resolve_ping(guild)
        if channel is None:
            await interaction.response.send_message(
                "No writable announcement channel was found. Use `/set-channel` first.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await asyncio.to_thread(discord_notify.send_test, channel.id, ping)
        except Exception as exc:
            await interaction.followup.send(
                f"The test message failed: {type(exc).__name__}. Check the bot logs.",
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            f"Test announcement sent to {channel.mention}.", ephemeral=True
        )

    @bot.tree.command(
        name="check",
        description="Check ELMS now instead of waiting for the next scheduled check.",
    )
    @app_commands.guild_only()
    @app_commands.check(manage_check)
    async def check_command(interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        result = await bot.check_now()
        await interaction.followup.send(f"ELMS check {result}.", ephemeral=True)

    @bot.tree.command(
        name="status",
        description="Show how long the bot has been online and when it checks next.",
    )
    @app_commands.guild_only()
    async def status_command(interaction: discord.Interaction) -> None:
        guild = require_guild(interaction)
        channel, channel_source = bot.resolve_channel(guild)
        embed = discord.Embed(title="ELMS Notifier status", color=0x22C55E)
        embed.add_field(name="Online since", value=_format_dt(bot.started_at), inline=True)
        embed.add_field(name="Last check", value=_format_dt(bot.last_check), inline=True)
        embed.add_field(name="Next check", value=_format_dt(bot.next_check), inline=True)
        embed.add_field(name="Last result", value=bot.last_result, inline=True)
        embed.add_field(
            name="Announcement channel",
            value=channel.mention if channel else "Not configured",
            inline=False,
        )
        embed.set_footer(text=f"Channel source: {bot.channel_source_label(channel_source)}")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot.tree.error
    async def on_app_command_error(
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.CheckFailure):
            message = str(error) or MANAGE_HINT
        else:
            log.error("Slash command failed: %s.", type(error).__name__)
            message = "Something went wrong. Check the bot logs for details."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    return bot


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    # Public repository logs are public. Keep third-party loggers above the
    # level where they report request URLs or channel IDs.
    logging.getLogger("discord").setLevel(logging.ERROR)
    logging.getLogger("httpx").setLevel(logging.ERROR)
    logging.getLogger("httpcore").setLevel(logging.ERROR)

    try:
        config.require_discord(require_channel=False)
    except RuntimeError as exc:
        log.error("%s", exc)
        return 1

    bot = build_bot()
    try:
        bot.run(config.DISCORD_BOT_TOKEN, log_handler=None)
    except discord.LoginFailure:
        log.error("Discord rejected the bot token. Reset it and update DISCORD_BOT_TOKEN.")
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
