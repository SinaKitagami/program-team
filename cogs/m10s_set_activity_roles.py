from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut

ACTIVITY_TYPES = {
    -1: "unknown(不明)", 0: "playing(プレイ中)", 1: "streaming(配信中)", 2: "listening(再生中)", 3: "watching(視聴中)",
    4: "custom(カスタムステータス)", 5: "competing(競争中)"}
REASON = "アクティビティロール"


class m10s_act_role(commands.Cog):
    """プレイ中などの状態に応じて役職を付ける。状態は頻繁に変わるので、設定は起動時に全部読んでおく"""

    def __init__(self, bot):
        self.bot = bot
        self.optin_users = set()
        self.guild_roles = {}

    async def cog_load(self):
        try:
            users = await self.bot.cursor.fetchall("SELECT id FROM actrole_optin WHERE is_enable = 1")
            roles = await self.bot.cursor.fetchall("SELECT guild_id, activity_type, role_id FROM activity_roles")
        except Exception:
            self.bot.logger.exception("アクティビティロールの設定を読めなかった")
            return
        self.optin_users = {row["id"] for row in users}
        for row in roles:
            self.guild_roles.setdefault(row["guild_id"], {})[row["activity_type"]] = row["role_id"]

    @commands.hybrid_command(
        name="activity_role_setting", description="プレイ中ステータスに応じた役職付与を受け付けるかどうか")
    @app_commands.describe(is_enable="有効化するかどうか")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def actrole_set(self, ctx, is_enable: bool):
        await self.bot.cursor.execute(
            "INSERT INTO actrole_optin (id, is_enable) VALUES (%s, %s) ON DUPLICATE KEY UPDATE is_enable = %s",
            (ctx.author.id, is_enable, is_enable))
        if is_enable:
            self.optin_users.add(ctx.author.id)
        else:
            self.optin_users.discard(ctx.author.id)
        await ctx.reply(f"プレイ中に応じた役職設定を、{is_enable}に設定したよ！")

    @commands.hybrid_command(aliases=["prole"], description="特定アクティビティタイプで付与する役職設定")
    @app_commands.describe(activity_type="検出するアクティビティタイプ", role="付与するロール")
    @app_commands.choices(activity_type=[
        app_commands.Choice(name=name, value=value) for value, name in ACTIVITY_TYPES.items()])
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @commands.guild_only()
    async def playing_roles(self, ctx, activity_type: int, role: Optional[discord.Role]):
        if activity_type not in ACTIVITY_TYPES:
            await ctx.reply("> エラー\n　アクティビティタイプが不明です。`s-help prole`を参考にしてください。")
            return
        roles = self.guild_roles.setdefault(ctx.guild.id, {})
        if role:
            await self.bot.cursor.execute(
                "INSERT INTO activity_roles (guild_id, activity_type, role_id) VALUES (%s, %s, %s)"
                " ON DUPLICATE KEY UPDATE role_id = %s", (ctx.guild.id, activity_type, role.id, role.id))
            roles[activity_type] = role.id
        else:
            await self.bot.cursor.execute(
                "DELETE FROM activity_roles WHERE guild_id = %s AND activity_type = %s", (ctx.guild.id, activity_type))
            roles.pop(activity_type, None)
        await ctx.reply("> アクティビティロール\n　正常に登録/更新/削除が完了しました。")

    @commands.Cog.listener()
    async def on_presence_update(self, before, after):
        roles = self.guild_roles.get(after.guild.id)
        if after.bot or after.id not in self.optin_users or not roles:
            return
        types = {int(activity.type) for activity in after.activities}
        if types == {int(activity.type) for activity in before.activities}:
            return
        wanted = {roles[activity_type] for activity_type in types if activity_type in roles}
        current = {role.id for role in after.roles}
        extra = [role for role in after.roles if role.id in roles.values() and role.id not in wanted]
        missing = [role for role in map(after.guild.get_role, wanted - current) if role]
        try:
            if extra:
                await after.remove_roles(*extra, reason=REASON)
            if missing:
                await after.add_roles(*missing, reason=REASON)
        except discord.HTTPException:
            self.bot.logger.warning("%sのアクティビティロールを付け替えられなかった", after.guild.id)


async def setup(bot):
    await bot.add_cog(m10s_act_role(bot))
