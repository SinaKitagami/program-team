import asyncio
import random
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import level_card

MAX_EXP = 2147483647
MAX_LEVEL = 2147483647
COUNT_SECONDS = 60
MAX_COUNTED = 10000
NAME_SECONDS = 3600
EDIT_ROWS = 500
RANKING_LIMIT = 100
DESCRIPTION_LIMIT = 2036
SYNC_RESULT_LIMIT = 4000
SELECT = "SELECT level, exp, last_level_count, is_level_count_enable FROM levels WHERE guild_id = %s AND user_id = %s"
NEW_ROW = "INSERT INTO levels (user_id, guild_id, level, exp, last_level_count, is_level_count_enable) VALUES "


def next_exp(level):
    """次のレベルに上がるための経験値"""
    return min(level ** 3 + 20, MAX_EXP)


def clamp(value, limit):
    return max(0, min(value, limit))


class levels(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._counted = {}
        self._names = {}

    @commands.Cog.listener()
    async def on_message(self, message):
        guild, author = message.guild, message.author
        if not guild or message.is_system() or author.bot:
            return
        if any("cu:on_msg" in self.bot.features_of(target) for target in (author.id, guild.id)):
            return
        settings = await self.bot.settings.guilds.get(guild.id)
        if settings and "clevel" in settings["lockcom"]:
            return
        level = await self._count(guild.id, author.id)
        if settings and level is not None:
            await self._notify(message, settings["levelupsendto"], level)
            await self._reward(guild, author, settings["reward"].get(str(level)))

    async def _count(self, guild_id, user_id):
        """1分に1回、経験値を足す。レベルが上がったら、新しいレベルを返す"""
        now = int(time.time())
        key = (guild_id, user_id)
        if now - self._counted.get(key, 0) < COUNT_SECONDS:
            return None
        gained = random.randint(5, 15)
        row = await self.bot.cursor.fetchone(SELECT, (guild_id, user_id))
        if row is None:
            await self.bot.cursor.execute(
                f"{NEW_ROW}(%s, %s, 0, %s, %s, 1) ON DUPLICATE KEY UPDATE user_id = user_id",
                (user_id, guild_id, gained, now))
            self._remember(key, now)
            return None
        if not row["is_level_count_enable"]:
            return None
        if now - row["last_level_count"] < COUNT_SECONDS:
            self._remember(key, row["last_level_count"])
            return None
        level, exp = row["level"], row["exp"] + gained
        if exp >= next_exp(level):
            exp -= next_exp(level)
            level = min(level + 1, MAX_LEVEL)
        changed = await self.bot.cursor.execute(
            "UPDATE levels SET level = %s, exp = %s, last_level_count = %s"
            " WHERE guild_id = %s AND user_id = %s AND last_level_count = %s",
            (level, exp, now, guild_id, user_id, row["last_level_count"]))
        self._remember(key, now)
        return level if changed and level != row["level"] else None

    def _remember(self, key, counted_at):
        """1分以内の投稿で、DBに問い合わせずに済ませる"""
        if len(self._counted) >= MAX_COUNTED:
            self._counted.clear()
        self._counted[key] = counted_at

    async def _notify(self, message, channel_id, level):
        channel = self.bot.get_channel(int(channel_id)) if channel_id else message.channel
        if channel is None:
            return
        emoji = self.bot.create_emoji_str("s_levelup", 653161518212448266)
        text = await self.bot._(message.author, "levelup-notify", message.author.mention, level)
        try:
            await channel.send(f"{emoji}{text}", allowed_mentions=discord.AllowedMentions(users=False))
        except discord.HTTPException:
            pass

    async def _reward(self, guild, member, role_id):
        role = role_id and guild.get_role(role_id)
        if role:
            try:
                await member.add_roles(role)
            except discord.HTTPException:
                pass

    @commands.hybrid_group(name="level", description="レベル関連の機能を表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def level_group(self, ctx):
        pass

    @level_group.command(name="ranking", description="レベルランキングを表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(start_rank="開始順位", end_rank="終了順位")
    @commands.guild_only()
    async def level_ranking(self, ctx, start_rank: Optional[int] = 1, end_rank: Optional[int] = 10):
        first = max(1, start_rank or 1)
        count = clamp((end_rank or 10) - first + 1, RANKING_LIMIT)
        async with ctx.typing():
            rows = await self.bot.cursor.fetchall(
                "SELECT user_id, level, exp FROM levels WHERE guild_id = %s AND is_level_count_enable"
                " ORDER BY level DESC, exp DESC, user_id LIMIT %s OFFSET %s",
                (ctx.guild.id, count, min(first, MAX_LEVEL) - 1))
            text = ""
            for rank, row in enumerate(rows, first):
                name = await self._name_in_ranking(ctx, row["user_id"])
                line = f"> {rank}.{name}\n　level:{row['level']},exp:{row['exp']}\n"
                if len(text + line) > DESCRIPTION_LIMIT:
                    text += f"({await ctx._('ranklev-lenover')})"
                    break
                text += line
            embed = discord.Embed(title=await ctx._("ranklev-title"), description=text, color=self.bot.ec)
        await ctx.send(embed=embed)

    async def _name_in_ranking(self, ctx, user_id):
        member = ctx.guild.get_member(user_id)
        if member:
            return member.mention
        name = await self._outsider_name(user_id)
        return f"{name}({await ctx._('ranklev-outsideg')})" if name else f"id:`{user_id}`"

    async def _outsider_name(self, user_id):
        """サーバーにいない人の名前。Discordに問い合わせた結果は1時間使い回す"""
        user = self.bot.get_user(user_id)
        if user:
            return str(user)
        expires, name = self._names.get(user_id, (0, None))
        if expires < time.monotonic():
            try:
                name = str(await self.bot.fetch_user(user_id))
            except discord.NotFound:
                name = None
            self._names[user_id] = (time.monotonic() + NAME_SECONDS, name)
        return name

    @level_group.command(name="card_edit", description="レベルカードを変更します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.choices(number=[
        app_commands.Choice(name="kazuta123_1", value=1),
        app_commands.Choice(name="kazuta123_2", value=2),
        app_commands.Choice(name="kazuta123_3", value=7),
        app_commands.Choice(name="m@ji☆(デフォルト)", value=3),
        app_commands.Choice(name="tomohiro0405", value=4),
        app_commands.Choice(name="氷河", value=5),
        app_commands.Choice(name="雪銀 翔", value=6),
    ])
    @app_commands.describe(number="変更するレベルカード")
    async def switchlevelcard(self, ctx, number: int = None):
        profile = await self.bot.settings.ensure_user(ctx.author)
        if number is None:
            await ctx.say("slc-your", level_card.designer(profile["levcard"] or level_card.DEFAULT_CARD))
        elif number in level_card.CARDS:
            card = level_card.CARDS[number]
            await self.bot.settings.users.update(ctx.author.id, levcard=card)
            await ctx.say("slc-set", number, level_card.designer(card))
        else:
            await ctx.say("slc-numb")

    @level_group.command(
        name="toggle_level_count", aliases=["switchlevelup", "switchLevelup"], description="レベルカウントを切り替えます")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def switchlevelup(self, ctx):
        async with self.bot.cursor.transaction() as cursor:
            await cursor.execute(
                f"{NEW_ROW}(%s, %s, 0, 0, 0, 0)"
                " ON DUPLICATE KEY UPDATE is_level_count_enable = NOT is_level_count_enable"
                " RETURNING is_level_count_enable", (ctx.author.id, ctx.guild.id))
            row = await cursor.fetchone()
        await ctx.say("sLu-on" if row["is_level_count_enable"] else "sLu-off")

    @level_group.command(name="card", description="レベルカードを表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.cooldown(1, 20, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 20)
    @commands.bot_has_permissions(attach_files=True)
    @app_commands.checks.bot_has_permissions(attach_files=True)
    @commands.guild_only()
    async def level(self, ctx, tu: Optional[discord.Member]):
        member = tu or ctx.author
        async with ctx.typing():
            row = await self.bot.cursor.fetchone(SELECT, (ctx.guild.id, member.id))
            if row is None:
                await ctx.say("level-notcount")
                return
            profile = await self.bot.settings.users.get(member.id)
            card = (profile and profile["levcard"]) or level_card.DEFAULT_CARD
            goal = next_exp(row["level"])
            text = level_card.CardText(
                name=member.display_name,
                level=f"{await ctx.l10n(member, 'lc-level')}{row['level']}",
                experience=f"{await ctx.l10n(member, 'lc-exp')}{row['exp']}/{goal}",
                remaining=f"{await ctx.l10n(member, 'lc-next')}{goal - row['exp']}",
                credit=await ctx.l10n(member, "lc-createdby", level_card.credit_name(card)))
            icon, banner = await asyncio.gather(self._read_icon(member), self._read_banner(member))
            picture = await asyncio.to_thread(level_card.draw, text, card, icon, banner)
        await ctx.send(file=discord.File(picture, "sina'slevelcard.png"))

    async def _read_icon(self, member):
        try:
            return await member.display_avatar.replace(static_format="png").read()
        except discord.DiscordException:
            return b""

    async def _read_banner(self, member):
        try:
            user = await self.bot.fetch_user(member.id)
            return await user.banner.replace(size=1024, format="png").read() if user.banner else None
        except discord.DiscordException:
            return None

    @commands.hybrid_group(name="level_reward", description="レベルに応じた役職付与の設定です。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @commands.guild_only()
    async def reward_cmds(self, ctx):
        pass

    @reward_cmds.command(name="sync", description="レベル役職を同期します。設定後に実行してください。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def lrewardupd(self, ctx):
        async with ctx.typing():
            settings = await self.bot.settings.guilds.get(ctx.guild.id)
            roles = {int(level): ctx.guild.get_role(role_id) for level, role_id in settings["reward"].items()}
            roles = {level: role for level, role in sorted(roles.items()) if role}
            rows = await self.bot.cursor.fetchall(
                "SELECT user_id, level FROM levels WHERE guild_id = %s", (ctx.guild.id,))
            added = {level: [] for level in roles}
            for row in rows:
                member = ctx.guild.get_member(row["user_id"])
                for level, role in roles.items():
                    if member and level <= row["level"] and role not in member.roles:
                        try:
                            await member.add_roles(role)
                        except discord.HTTPException:
                            continue
                        added[level].append(member.display_name)
        result = "\n".join(f"レベル{level}:{','.join(names)}" for level, names in added.items() if names)
        result = ut.cut(result.replace("`", "'"), SYNC_RESULT_LIMIT) or "なし"
        await ctx.send("完了しました。", embed=ut.getEmbed("追加者一覧", f"```{result}```"))

    @reward_cmds.command(name="set", description="レベルに応じた役職を設定できます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def levelreward(self, ctx, lv: int, rl: Optional[discord.Role]):
        async with self.bot.settings.guilds.edit(ctx.guild.id, "reward") as rewards:
            missing = rl is None and rewards.pop(str(lv), None) is None
            if rl:
                rewards[str(lv)] = rl.id
        if missing:
            await ctx.send("エラー: そのレベルには報酬が設定されていません。")
        else:
            await ctx.say("changed")

    @commands.hybrid_group(name="level_edit", description="サーバーレベルを変更できます。")
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def edit_level(self, ctx):
        if not ctx.invoked_subcommand:
            await ctx.reply(
                "> サーバーレベル編集\n"
                "　`[user/role] add [メンバーor役職を特定できるもの] [追加するレベル] [オプション:追加する経験値]`:追加/減少\n"
                "　`[user/role] set [メンバーor役職を特定できるもの] [設定するレベル] [オプション:設定する経験値]`:設定")

    @edit_level.group(name="user", description="ユーザーに関して設定を変更します。")
    @ut.runnable_check()
    async def group_user(self, ctx):
        pass

    @edit_level.group(name="role", description="ロールに関して設定を変更します。")
    @ut.runnable_check()
    async def group_role(self, ctx):
        pass

    @group_user.command(name="add", description="ユーザーレベルに、特定の値を加算します。")
    @ut.runnable_check()
    async def user_add(self, ctx, target: discord.User, lev: int, exp: Optional[int] = 0):
        await self._add_levels(ctx, [target], lev, exp)

    @group_user.command(name="set", description="ユーザーレベルを、特定の値に設定します。")
    @ut.runnable_check()
    async def user_set(self, ctx, target: discord.User, lev: int, exp: Optional[int] = 0):
        await self._set_levels(ctx, [target], lev, exp)

    @group_role.command(name="add", description="そのロールを持つメンバーのレベルに、特定の値を加算します。")
    @ut.runnable_check()
    async def role_add(self, ctx, target: discord.Role, lev: int, exp: Optional[int] = 0):
        await self._add_levels(ctx, target.members, lev, exp)

    @group_role.command(name="set", description="そのロールを持つメンバーのレベルを、特定の値に設定します。")
    @ut.runnable_check()
    async def role_set(self, ctx, target: discord.Role, lev: int, exp: Optional[int] = 0):
        await self._set_levels(ctx, target.members, lev, exp)

    async def _add_levels(self, ctx, users, level, exp):
        level = max(-MAX_LEVEL, min(level, MAX_LEVEL))
        exp = max(-MAX_EXP, min(exp, MAX_EXP))
        await self._edit_levels(
            ctx, users, level, exp,
            "level = LEAST(GREATEST(level + %s, 0), %s), exp = LEAST(GREATEST(exp + %s, 0), %s)",
            (level, MAX_LEVEL, exp, MAX_EXP))
        await ctx.reply(
            f"> サーバーレベル編集\n　{len(users)}人のレベルを編集しました。"
            "(レベルがないメンバー等、一部ユーザーには干渉していません。)")

    async def _set_levels(self, ctx, users, level, exp):
        await self._edit_levels(
            ctx, users, level, exp, "level = %s, exp = %s", (clamp(level, MAX_LEVEL), clamp(exp, MAX_EXP)))
        await ctx.reply(
            f"> サーバーレベル編集\n　{len(users)}人のレベルを設定しました。"
            "(レベルがないメンバー等、一部ユーザーには干渉していません。)")

    async def _edit_levels(self, ctx, users, level, exp, change, change_args):
        """まとめて書き換える。まだレベルのない人の行は、levelとexpで作る"""
        await ctx.defer()
        ids = [user.id for user in users if "cu:on_msg" not in self.bot.features_of(user.id)]
        new = (clamp(level, MAX_LEVEL), clamp(exp, MAX_EXP), int(time.time()))
        async with self.bot.cursor.transaction() as cursor:
            for start in range(0, len(ids), EDIT_ROWS):
                part = ids[start:start + EDIT_ROWS]
                rows = ", ".join(["(%s, %s, %s, %s, %s, 1)"] * len(part))
                values = [value for user_id in part for value in (user_id, ctx.guild.id, *new)]
                await cursor.execute(f"{NEW_ROW}{rows} ON DUPLICATE KEY UPDATE {change}", (*values, *change_args))


async def setup(bot):
    await bot.add_cog(levels(bot))
