import asyncio
import contextlib
import random
import time

import discord
from discord import app_commands
from discord.ext import commands

from core import level_card, slash, ui
from core import util as ut
from core.card import Card, plain
from core.errors import CONNECTION_ERRORS, REQUEST_ERRORS

MAX_EXP = 2147483647
MAX_LEVEL = 2147483647
COUNT_SECONDS = 60
MAX_COUNTED = 10000
EDIT_ROWS = 500
RANKING_ROWS = 10
MAX_SHOWN_REWARDS = 75
SYNC_RESULT_LIMIT = 1500
READ_ERRORS = (discord.DiscordException, *CONNECTION_ERRORS)
CARD_FILE = "sinas_level_card.png"
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
SELECT = "SELECT level, exp, last_level_count, is_level_count_enable FROM levels WHERE guild_id = %s AND user_id = %s"
NEW_ROW = "INSERT INTO levels (user_id, guild_id, level, exp, last_level_count, is_level_count_enable) VALUES "


def next_exp(level):
    """次のレベルに上がるための経験値"""
    return min(level ** 3 + 20, MAX_EXP)


def clamp(value, limit):
    return max(0, min(value, limit))


class Levels(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._counted = {}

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
            self._remember(key, now)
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
            " WHERE guild_id = %s AND user_id = %s AND last_level_count = %s AND level = %s AND exp = %s",
            (level, exp, now, guild_id, user_id, row["last_level_count"], row["level"], row["exp"]))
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
        text = f"{message.author.mention}さん、このサーバーでのレベルが{level}に上がったよ！"
        with contextlib.suppress(*REQUEST_ERRORS):
            await channel.send(view=ui.note(f"{emoji}{text}"), allowed_mentions=discord.AllowedMentions(users=False))

    async def _reward(self, guild, member, role_id):
        role = role_id and guild.get_role(role_id)
        if role:
            with contextlib.suppress(*REQUEST_ERRORS):
                await member.add_roles(role)

    async def is_counted(self, guild_id, user_id):
        row = await self.bot.cursor.fetchone(SELECT, (guild_id, user_id))
        return row is None or bool(row["is_level_count_enable"])

    async def toggle_count(self, guild_id, user_id):
        self._counted.pop((guild_id, user_id), None)
        await self.bot.cursor.execute(
            f"{NEW_ROW}(%s, %s, 0, 0, 0, 0)"
            " ON DUPLICATE KEY UPDATE is_level_count_enable = NOT is_level_count_enable", (user_id, guild_id))

    level_group = slash.Group(name="level", description="レベルについての情報を表示します。")

    @level_group.command(name="ranking", description="レベルランキングを表示します。")
    @slash.guild_only()
    async def level_ranking(self, ctx):
        await ctx.defer()
        row = await self.bot.cursor.fetchone(
            "SELECT COUNT(*) AS count FROM levels WHERE guild_id = %s AND is_level_count_enable", (ctx.guild.id,))
        pages = max(1, -(-row["count"] // RANKING_ROWS))
        await ui.send_pages(ctx, pages, lambda page: self._ranking_page(ctx, page))

    async def _ranking_page(self, ctx, page):
        first = page * RANKING_ROWS
        rows = await self.bot.cursor.fetchall(
            "SELECT user_id, level, exp FROM levels WHERE guild_id = %s AND is_level_count_enable"
            " ORDER BY level DESC, exp DESC, user_id LIMIT %s OFFSET %s", (ctx.guild.id, RANKING_ROWS, first))
        lines = []
        for rank, row in enumerate(rows, first + 1):
            name = await self._name_in_ranking(ctx, row["user_id"])
            lines.append(
                f"{MEDALS.get(rank, f'**{rank}.**')} {name}\n"
                f"-# レベル{row['level']}・経験値{row['exp']}/{next_exp(row['level'])}")
        card = Card("🏆 サーバーレベルランキング", self.bot.ec)
        card.description = "\n".join(lines) or "まだだれもいません。"
        return card.container()

    async def _name_in_ranking(self, ctx, user_id):
        member = ctx.guild.get_member(user_id)
        if member:
            return member.mention
        user = await self.bot.find_user(user_id)
        return f"{plain(str(user))}(サーバー外のユーザー)" if user else f"id:`{user_id}`"

    @level_group.command(name="card", description="レベルカードを表示します。")
    @app_commands.describe(tu="表示する人(省略すると自分)")
    @app_commands.rename(tu="member")
    @slash.cooldown(20)
    @app_commands.checks.bot_has_permissions(attach_files=True)
    @slash.guild_only()
    async def level(self, ctx, tu: discord.Member | None):
        member = tu or ctx.author
        row = await self.bot.cursor.fetchone(SELECT, (ctx.guild.id, member.id))
        if row is None:
            await ctx.fail("まだレベルの記録がありません。")
            return
        await ctx.defer()
        profile = await self.bot.settings.users.get(member.id)
        card = level_card.known(profile and profile["levcard"])
        goal = next_exp(row["level"])
        text = level_card.CardText(
            name=member.display_name,
            level=f"レベル:{row['level']}",
            experience=f"経験値:{row['exp']}/{goal}",
            remaining=f"次のレベルまで:{goal - row['exp']}",
            credit=f"背景は、{level_card.credit_name(card)}さん作成です。")
        icon, banner = await asyncio.gather(self._read_icon(member), self._read_banner(member))
        picture = await asyncio.to_thread(level_card.draw, text, card, icon, banner)
        await ctx.send(
            view=ui.picture_view(CARD_FILE, self.bot.ec, description=(
                f"{member.display_name}のレベルカード。{text.level}、{text.experience}、{text.remaining}")),
            file=discord.File(picture, CARD_FILE))

    async def _read_icon(self, member):
        try:
            return await member.display_avatar.replace(static_format="png").read()
        except READ_ERRORS:
            return b""

    async def _read_banner(self, member):
        try:
            user = await self.bot.fetch_user(member.id)
            return await user.banner.replace(size=1024, format="png").read() if user.banner else None
        except READ_ERRORS:
            return None

    @slash.command(name="level_manage", description="レベルに応じて付与する役職と、メンバーのレベルを変えます。")
    @app_commands.default_permissions(administrator=True)
    @slash.guild_only()
    async def level_manage(self, ctx):
        await LevelManager(self, ctx).open(ctx, ephemeral=True)

    async def sync_rewards(self, guild):
        """今のレベルに足りない役職を付け、{レベル: 付けた人の名前}と、付与できなかった役職を返す"""
        settings = await self.bot.settings.guilds.get(guild.id)
        roles = {int(level): guild.get_role(role_id) for level, role_id in settings["reward"].items()}
        roles = {level: role for level, role in sorted(roles.items()) if role}
        rows = await self.bot.cursor.fetchall(
            "SELECT user_id, level FROM levels WHERE guild_id = %s", (guild.id,))
        added, failed = {level: [] for level in roles}, set()
        for row in rows:
            member = guild.get_member(row["user_id"])
            for level, role in roles.items():
                if member and level <= row["level"] and role not in member.roles and role not in failed:
                    try:
                        await member.add_roles(role)
                    except discord.Forbidden:
                        failed.add(role)
                        continue
                    except REQUEST_ERRORS:
                        continue
                    added[level].append(member.display_name)
        return {level: names for level, names in added.items() if names}, failed

    async def add_levels(self, guild_id, users, level, exp):
        level = max(-MAX_LEVEL, min(level, MAX_LEVEL))
        exp = max(-MAX_EXP, min(exp, MAX_EXP))
        await self._edit_levels(
            guild_id, users, level, exp,
            "level = LEAST(GREATEST(level + %s, 0), %s), exp = LEAST(GREATEST(exp + %s, 0), %s)",
            (level, MAX_LEVEL, exp, MAX_EXP))

    async def set_levels(self, guild_id, users, level, exp):
        await self._edit_levels(
            guild_id, users, level, exp, "level = %s, exp = %s", (clamp(level, MAX_LEVEL), clamp(exp, MAX_EXP)))

    async def _edit_levels(self, guild_id, users, level, exp, change, change_args):
        """まとめて書き換える。まだレベルのない人の行は、levelとexpで作る"""
        ids = [user.id for user in users if "cu:on_msg" not in self.bot.features_of(user.id)]
        new = (clamp(level, MAX_LEVEL), clamp(exp, MAX_EXP), int(time.time()))
        async with self.bot.cursor.transaction() as cursor:
            for start in range(0, len(ids), EDIT_ROWS):
                part = ids[start:start + EDIT_ROWS]
                rows = ", ".join(["(%s, %s, %s, %s, %s, 1)"] * len(part))
                values = [value for user_id in part for value in (user_id, guild_id, *new)]
                await cursor.execute(f"{NEW_ROW}{rows} ON DUPLICATE KEY UPDATE {change}", (*values, *change_args))


class LevelManager(ui.Screen):
    """レベルごとの役職と、メンバーのレベルの変更"""

    def __init__(self, cog, ctx):
        super().__init__(ctx.author)
        self.require_access(ctx)
        self.cog = cog
        self.bot = ctx.bot
        self.guild = ctx.guild

    async def draw(self):
        rewards = (await self.bot.settings.ensure_guild(self.guild.id))["reward"]
        rewards = sorted(rewards.items(), key=lambda item: int(item[0]))
        card = Card("📈 レベルの管理", self.bot.ec)
        card.description = "決めたレベルになった人に、役職を付与します。"
        card.add_field("レベルごとの役職", ut.join_within(
            (f"\nレベル{level}:<@&{role_id}>" for level, role_id in rewards), 1000, "\nなど") or None)
        card.rows += ui.select_rows(self._remove_rewards, "役職の付与をやめるレベル", [
            discord.SelectOption(label=f"レベル{level}", value=level, description=self._role_name(role_id))
            for level, role_id in rewards][:MAX_SHOWN_REWARDS], is_multiple=True)
        card.rows += [
            ui.row(
                ui.button("レベルに役職を決める", self._ask_reward, ui.Style.primary),
                ui.button("今のメンバーにも付与", self._sync, disabled=not rewards)),
            ui.small("レベルの変更"),
            ui.row(
                ui.button("メンバーのレベルを変える", self._ask_users),
                ui.button("役職を持つ人のレベルを変える", self._ask_role))]
        return card.container()

    def _role_name(self, role_id):
        role = self.guild.get_role(role_id)
        return ut.cut(role.name, 100) if role else "(削除された役職)"

    async def _ask_reward(self, interaction):
        if await self.allow(interaction, "set", "level_reward"):
            await self._open_reward(interaction)

    async def _open_reward(self, interaction, level=None, role=()):
        await interaction.response.send_modal(self.form(
            "レベルに役職を決める", self._set_reward,
            level=ui.text_input("レベル", default=level, max_length=10),
            role=ui.pick_input("付与する役職", discord.ui.RoleSelect, default_values=role)))

    async def _set_reward(self, interaction, level, role):
        problem = None
        if not level.strip().isdecimal():
            problem = "レベルは数字で入力してください。"
        elif not ut.can_give(interaction.user, role[0]):
            problem = ut.CANNOT_GIVE
        if problem:
            await ui.ask_again(interaction, problem, lambda pressed: self._open_reward(pressed, level, role))
            return
        async with self.bot.settings.guilds.edit(self.guild.id, "reward") as rewards:
            rewards[str(int(level))] = role[0].id
        notice = f"レベル{int(level)}で{role[0].mention}を付与するようにしました。"
        await self.refresh(interaction, f"{notice}\n{ut.unassignable(role)}".strip())

    async def _remove_rewards(self, interaction, levels):
        if not await self.allow(interaction, "set", "level_reward"):
            return
        async with self.bot.settings.guilds.edit(self.guild.id, "reward") as rewards:
            for level in levels:
                rewards.pop(level, None)
        await self.refresh(interaction, "変更しました。もう付与した役職は、そのまま残ります。")

    async def _sync(self, interaction):
        if not await self.allow(interaction, "sync", "level_reward"):
            return
        await interaction.response.defer()
        await self.refresh(interaction, "付与しています。人数が多いと、時間がかかります。")
        work, is_done = await ui.wait_for_reply(self.cog.sync_rewards(self.guild))
        if not is_done:
            await self.refresh(interaction, "人数が多いため、まだ付与しています。このまま続けるので、時間をおいて、もう一度押してください。")
        added, failed = await work
        if not is_done:
            return
        result = ut.join_within(
            (f"\nレベル{level}:{plain('、'.join(names))}" for level, names in added.items()), SYNC_RESULT_LIMIT, "\nなど")
        notice = f"役職を付与した人:{result}" if added else "新しく役職を付与した人はいません。"
        if failed:
            names = " ".join(role.mention for role in failed)
            notice += f"\n思惟奈ちゃんの権限が足りないため、付与できなかった役職:{ut.cut(names, SYNC_RESULT_LIMIT)}"
        await self.refresh(interaction, notice)

    async def _ask_users(self, interaction):
        if await self.allow(interaction, "level_edit"):
            await self._open_edit(interaction, discord.ui.UserSelect)

    async def _ask_role(self, interaction):
        if await self.allow(interaction, "level_edit"):
            await self._open_edit(interaction, discord.ui.RoleSelect)

    async def _open_edit(self, interaction, kind, **written):
        is_role = kind is discord.ui.RoleSelect
        title = "役職を持つ人のレベルを変える" if is_role else "メンバーのレベルを変える"

        async def submit(interaction, **values):
            await self._change_levels(interaction, kind, **values)
        await interaction.response.send_modal(self.form(
            title, submit,
            targets=ui.pick_input(
                "役職" if is_role else "メンバー", kind, max_values=1 if is_role else 25,
                default_values=written.get("targets", [])),
            mode=ui.pick_input("変え方", discord.ui.RadioGroup, options=[
                discord.RadioGroupOption(label=label, value=value, default=value == written.get("mode", "add"))
                for value, label in (("add", "今の値に足す(減らすときは-を付ける)"), ("set", "入力した値にする"))]),
            level=ui.text_input("レベル", default=written.get("level", "0"), max_length=11),
            exp=ui.text_input("経験値", default=written.get("exp", "0"), max_length=11)))

    @staticmethod
    async def _confirm(interaction, role, count, mode, level, exp):
        change = f"レベルに{level}、経験値に{exp}を足し" if mode == "add" else f"レベルを{level}、経験値を{exp}にし"
        accepted, asked = await ui.ask(
            interaction.followup.send, interaction.user,
            f"{role.mention}を持つ{count}人の{change}ますか？元の値には戻せません。", "変える", "キャンセル",
            ephemeral=True, wait=True, allowed_mentions=discord.AllowedMentions.none())
        if not accepted:
            await asked.edit(view=ui.note("変えませんでした。"))
        return accepted

    async def _change_levels(self, interaction, kind, targets, mode, level, exp):
        try:
            numbers = int(level), int(exp)
        except ValueError:
            await ui.ask_again(interaction, "レベルと経験値は数字で入力してください。", lambda pressed: self._open_edit(
                pressed, kind, targets=targets, mode=mode, level=level, exp=exp))
            return
        await interaction.response.defer()
        users = targets[0].members if kind is discord.ui.RoleSelect else targets
        if kind is discord.ui.RoleSelect and not await self._confirm(
                interaction, targets[0], len(users), mode, *numbers):
            return
        change = self.cog.add_levels if mode == "add" else self.cog.set_levels
        await change(self.guild.id, users, *numbers)
        await self.refresh(interaction, f"{len(users)}人のレベルを変えました。(一部のユーザーは対象外です)")


async def setup(bot):
    await bot.add_cog(Levels(bot))
