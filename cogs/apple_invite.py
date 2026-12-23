import asyncio
import logging
from collections import defaultdict

import discord
from discord.ext import commands, tasks

import m10s_util as ut

logger = logging.getLogger("sina.invite")

UNKNOWN = "不明"
MAX_FIELDS = 25
SAVE = (
    "INSERT INTO invites (id, guild_id, uses, inviter_id) VALUES (%s, %s, %s, %s)"
    " ON DUPLICATE KEY UPDATE uses = VALUES(uses)")


class AppleInviteCog(commands.Cog):
    """招待の使用回数を覚えておき、参加した人がどの招待で来たかを推定する"""

    def __init__(self, bot):
        self.bot = bot
        self.db = bot.cursor
        self._locks = defaultdict(asyncio.Lock)

    async def cog_unload(self):
        self.invite_checker.cancel()

    async def get_log_channel(self, guild_id):
        settings = await self.bot.settings.guilds.get(guild_id)
        return self.bot.get_channel(settings["sendlog"]) if settings and settings["sendlog"] else None

    def _can_read(self, guild):
        return self.bot.apple_util.has_all_perms(
            guild.me, None, "manage_guild", "create_instant_invite", "manage_channels")

    async def _save(self, guild, invites):
        rows = [
            (invite.code, guild.id, invite.uses or 0, invite.inviter and invite.inviter.id) for invite in invites
            if not invite.inviter or "cu:on_msg" not in self.bot.features_of(invite.inviter.id)]
        if rows:
            await self.db.executemany(SAVE, rows)

    async def _delete(self, codes):
        if codes:
            await self.db.executemany("DELETE FROM invites WHERE id = %s", [(code,) for code in codes])

    async def _saved_invites(self, guild):
        rows = await self.db.fetchall("SELECT id, uses, inviter_id FROM invites WHERE guild_id = %s", (guild.id,))
        return {row["id"]: row for row in rows}

    async def sync_invites(self):
        """サーバーログのあるサーバーの記録を、今ある招待に合わせる"""
        for row in await self.db.fetchall("SELECT id FROM guilds WHERE sendlog IS NOT NULL"):
            guild = self.bot.get_guild(row["id"])
            if guild and self._can_read(guild):
                try:
                    async with self._locks[guild.id]:
                        await self._sync(guild)
                except discord.HTTPException:
                    logger.warning("サーバー%sの招待を読めなかった", guild.id, exc_info=True)

    async def _sync(self, guild):
        invites = await guild.invites()
        await self._save(guild, invites)
        await self._delete((await self._saved_invites(guild)).keys() - {invite.code for invite in invites})

    @tasks.loop(minutes=10)
    async def invite_checker(self):
        try:
            await self.sync_invites()
        except Exception:
            logger.exception("招待の同期に失敗した")

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.invite_checker.is_running():
            self.invite_checker.start()

    @commands.Cog.listener()
    async def on_invite_create(self, invite):
        guild = invite.guild
        if isinstance(guild, discord.Guild) and self._can_read(guild) and await self.get_log_channel(guild.id):
            await self._save(guild, [invite])

    @commands.Cog.listener()
    async def on_invite_delete(self, invite):
        await self._delete([invite.code])

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        await self.db.execute("DELETE FROM invites WHERE guild_id = %s", (guild.id,))

    @commands.Cog.listener()
    async def on_member_join(self, member):
        guild = member.guild
        channel = await self.get_log_channel(guild.id)
        if channel is None or not self._can_read(guild):
            return
        async with self._locks[guild.id]:
            used = await self._find_used(guild)
        embed = discord.Embed(title=f"{member}の招待の情報", description=str(member.id))
        embed.set_thumbnail(url=member.display_avatar.url)
        for code, inviter_id in used[:MAX_FIELDS]:
            inviter = inviter_id and self.bot.get_user(inviter_id)
            embed.add_field(
                name=f"招待はこれかも? {code}",
                value=f"{inviter or UNKNOWN} - {inviter_id}" if inviter_id else UNKNOWN)
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass

    async def _find_used(self, guild):
        """使われた招待と作った人。使用回数の増えたものが無ければ、無くなった招待を全部返す"""
        invites = await guild.invites()
        saved = await self._saved_invites(guild)
        await self._save(guild, invites)
        for invite in invites:
            if invite.code in saved and invite.uses > saved[invite.code]["uses"]:
                return [(invite.code, saved[invite.code]["inviter_id"])]
        gone = saved.keys() - {invite.code for invite in invites}
        await self._delete(gone)
        return [(code, saved[code]["inviter_id"]) for code in sorted(gone)]

    @commands.command(hidden=True)
    @commands.guild_only()
    @ut.is_team_sina()
    @ut.runnable_check()
    @commands.has_permissions(manage_guild=True, create_instant_invite=True)
    async def checkoffline(self, ctx):
        created = await ctx.channel.create_invite(max_uses=1, max_age=0, reason="temporary invite")
        try:
            invite = await self.bot.fetch_invite(created.code)
        finally:
            await created.delete()
        online = [
            member for member in ctx.guild.members
            if member.status is not discord.Status.offline and await self.bot.can_use_online(member)]
        await ctx.author.send(f"オンライン隠し: {invite.approximate_presence_count - len(online)}人")


async def setup(bot):
    await bot.add_cog(AppleInviteCog(bot))
