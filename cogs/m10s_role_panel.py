import json
import time
from dataclasses import dataclass

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core.ui import ask, find_emoji, reports_errors

TTL = 300
MAX_ROLES = 25
LABEL_LIMIT = 80
UNKNOWN_PANEL = "> パネルIDが数字ではない、またはパネルがこのチャンネルに見つかりません。"
UNKNOWN_ID = "> 役職パネル\n　該当IDのパネルがありません！"
NOT_ADDED = "付与できていないリアクションがあります。該当の役職はリアクションでの付与ができません。"
HELP = """> 役職パネル機能
            `create`:このチャンネルに役職パネルを作成します。
            `add [(このチャンネルにある)パネルID] [絵文字] [役職が特定できるもの]`:パネルに役職を追加します。
            `remove [(このチャンネルにある)パネルID] [絵文字]`:パネルから役職を取り除きます。
            `delete [(このチャンネルにある)パネルID]`:該当パネルを削除します。
            """


@dataclass(frozen=True)
class Panel:
    roles: dict
    has_buttons: bool


async def toggle_role(member, role):
    """役職を付け外しして、結果の文を返す"""
    if role in member.roles:
        await member.remove_roles(role)
        return f"> {member.mention}！役職を除去しました！"
    await member.add_roles(role)
    return f"> {member.mention}！役職を付与しました！"


def failure_text(emoji):
    return f"> {emoji}での役職の付与に失敗しました。原因を見つけてパネルを修正してください。"


class RoleButton(discord.ui.DynamicItem[discord.ui.Button], template="rolepanel:(?P<emoji>.+)"):
    """パネルのボタン。再起動の後も押せる"""

    def __init__(self, emoji, label=None):
        super().__init__(discord.ui.Button(emoji=emoji, label=label, custom_id=f"rolepanel:{emoji}"))
        self.emoji = emoji

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(match["emoji"])

    @reports_errors
    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        cog = interaction.client.get_cog("m10s_role_panel")
        panel = await cog.find_panel(interaction.message.id)
        role = panel and interaction.guild.get_role(int(panel.roles.get(self.emoji, 0)))
        try:
            text = await toggle_role(interaction.user, role) if role else failure_text(self.emoji)
        except discord.HTTPException:
            text = failure_text(self.emoji)
        await interaction.followup.send(text, ephemeral=True)


class m10s_role_panel(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._panels = {}
        self._expires = 0

    async def cog_load(self):
        self.bot.add_dynamic_items(RoleButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(RoleButton)

    async def find_panel(self, message_id):
        """リアクションのたびにDBを読まないように、全部のパネルを最大5分メモリに持つ"""
        if self._expires < time.monotonic():
            rows = await self.bot.cursor.fetchall("SELECT id, roles, has_buttons FROM role_panels")
            self._panels = {row["id"]: Panel(json.loads(row["roles"]), bool(row["has_buttons"])) for row in rows}
            self._expires = time.monotonic() + TTL
        return self._panels.get(message_id)

    async def _execute(self, sql, args):
        try:
            await self.bot.cursor.execute(sql, args)
        finally:
            self._expires = 0

    @commands.hybrid_group(name="rolepanel", aliases=["paneledit"])
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    @commands.bot_has_permissions(manage_messages=True, manage_roles=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_messages=True, manage_roles=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def role_panel(self, ctx):
        if ctx.invoked_subcommand is None:
            await ctx.send(HELP)

    @role_panel.command(name="create", description="新規役職パネルを発行します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def p_create(self, ctx):
        answer, question = await ask(
            ctx.send, ctx.author, "> パネル発行の確認\nこのチャンネルにパネルを発行してもよろしいですか？", "はい", "いいえ")
        if answer:
            panel = await ctx.send(embed=self._new_embed(ctx.author))
            await self._execute(
                "INSERT INTO role_panels (id, roles, has_buttons) VALUES (%s, '{}', 1)", (panel.id,))
            text = (f"> パネルを発行しました！\n　パネルのIDは`{panel.id}`です。編集や削除時に使用します。"
                    "(紛失時はパネルのメッセージIDを取り出してください。)")
        elif answer is None:
            text = "> パネルは発行されていません！\n時間内に応答がなかったため、作成はキャンセルされました。"
        else:
            text = "> パネルは発行されていません！\n作成はキャンセルされました。"
        await question.edit(content=text, view=None)

    def _new_embed(self, author):
        return ut.getEmbed(
            "思惟奈ちゃん役職パネル", f"このパネルは{author.mention}によって作成されました。", self.bot.ec)

    @role_panel.command(name="delete", description="役職パネルを削除します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def p_delete(self, ctx, pid: str):
        if not pid.isdecimal():
            await ctx.send("> パネルIDが数字ではありません！")
            return
        found = await self._fetch(ctx, pid)
        if found is None:
            return
        message, _panel = found
        answer, question = await ask(
            ctx.send, ctx.author, "> パネル削除の確認\n該当パネルを削除してもよろしいですか？", "はい", "いいえ")
        if answer:
            try:
                await message.delete()
            except discord.NotFound:
                pass
            await self._execute("DELETE FROM role_panels WHERE id = %s", (message.id,))
            text = "> 役職パネル\n　削除が完了しました。"
        elif answer is None:
            text = "> パネルは削除されていません！\n時間内に応答がなかったため、削除はキャンセルされました。"
        else:
            text = "> パネルは削除されていません！\n削除はキャンセルされました。"
        await question.edit(content=text, view=None)

    async def _fetch(self, ctx, pid):
        """このチャンネルにあるパネルの投稿と内容。見つからなければ案内してNoneを返す"""
        try:
            message = await ctx.channel.fetch_message(int(pid))
        except (ValueError, discord.HTTPException):
            await ctx.send(UNKNOWN_PANEL)
            return None
        panel = await self.find_panel(message.id)
        if panel is None:
            await ctx.send(UNKNOWN_ID)
            return None
        return message, panel

    @role_panel.command(name="add", description="パネルに役職を追加します。")
    @app_commands.describe(pid="役職パネルのID", emoji="付与するときに使う絵文字", role="付与する役職")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def p_add(self, ctx, pid: str, emoji: str, role: discord.Role):
        await ctx.defer()
        found = await self._fetch(ctx, pid)
        if found is None:
            return
        message, panel = found
        emoji = find_emoji(self.bot, emoji)
        if emoji is None:
            await ctx.send("> 役職パネル\n　その絵文字は使えません。思惟奈ちゃんのいるサーバーの絵文字か、標準の絵文字を指定してください。")
        elif emoji in panel.roles:
            await ctx.send(">役職パネル\n　該当絵文字を使用した役職付与が既に存在します！")
        elif len(panel.roles) >= MAX_ROLES:
            await ctx.send(f"> 役職パネル\n　1つのパネルに追加できる役職は、{MAX_ROLES}個までです。")
        else:
            await self._change(ctx, message, Panel({**panel.roles, emoji: role.id}, panel.has_buttons))

    @role_panel.command(name="remove", description="パネルから役職を取り除きます。")
    @app_commands.describe(pid="役職パネルのID", emoji="取り除きたい役職に紐づいている絵文字")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def p_remove(self, ctx, pid: str, emoji: str):
        await ctx.defer()
        found = await self._fetch(ctx, pid)
        if found is None:
            return
        message, panel = found
        key = emoji if emoji in panel.roles else find_emoji(self.bot, emoji)
        if key not in panel.roles:
            await ctx.send(">役職パネル\n　該当絵文字を使用した役職付与が存在しません！")
            return
        roles = {emoji: role_id for emoji, role_id in panel.roles.items() if emoji != key}
        await self._change(ctx, message, Panel(roles, panel.has_buttons))

    async def _change(self, ctx, message, panel):
        """表示を変えられたときだけ、DBに書く"""
        embed = message.embeds[0] if message.embeds else self._new_embed(ctx.author)
        embed.clear_fields()
        view = discord.ui.View(timeout=None) if panel.has_buttons else None
        for emoji, role_id in panel.roles.items():
            role = ctx.guild.get_role(int(role_id))
            embed.add_field(name=emoji, value=role.mention if role else "(ロール取得失敗)")
            if view is not None:
                view.add_item(RoleButton(emoji, ut.cut(role.name, LABEL_LIMIT) if role else "(ロール取得失敗)"))
        embed.set_footer(text=f"最終更新者:{ctx.author}")
        try:
            await message.edit(embed=embed, view=view)
        except discord.HTTPException:
            await ctx.send("> 役職パネル\n　パネルを変更できませんでした。パネルの投稿が残っているかと、絵文字を確認してください。")
            return
        await self._execute(
            "UPDATE role_panels SET roles = %s WHERE id = %s", (json.dumps(panel.roles), message.id))
        if not panel.has_buttons:
            await self._renew_reactions(ctx, message, panel.roles)
        if ctx.interaction:
            await ctx.interaction.delete_original_response()

    @staticmethod
    async def _renew_reactions(ctx, message, emojis):
        failed = False
        try:
            await message.clear_reactions()
        except discord.HTTPException:
            failed = True
        for emoji in emojis:
            try:
                await message.add_reaction(discord.PartialEmoji.from_str(emoji))
            except discord.HTTPException:
                failed = True
        if failed:
            await ctx.channel.send(NOT_ADDED)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        """ボタンになる前に作ったパネル"""
        if payload.guild_id is None or payload.user_id == self.bot.user.id:
            return
        panel = await self.find_panel(payload.message_id)
        guild = self.bot.get_guild(payload.guild_id)
        if panel is None or panel.has_buttons or guild is None:
            return
        emoji = str(payload.emoji)
        if emoji not in panel.roles:
            return
        channel = guild.get_channel_or_thread(payload.channel_id) or self.bot.get_partial_messageable(
            payload.channel_id, guild_id=guild.id)
        try:
            await self._answer_reaction(guild, channel, payload, int(panel.roles[emoji]))
        except discord.Forbidden:
            pass

    @staticmethod
    async def _answer_reaction(guild, channel, payload, role_id):
        member, emoji = payload.member, payload.emoji
        try:
            await channel.get_partial_message(payload.message_id).remove_reaction(emoji, member)
        except discord.Forbidden:
            await channel.send("> 役職パネル\n　リアクションを外せません。思惟奈ちゃんに「メッセージの管理」の権限を付けてください。")
        except discord.HTTPException:
            pass
        role = guild.get_role(role_id)
        try:
            text = role and await toggle_role(member, role)
        except discord.HTTPException:
            text = None
        if text:
            await channel.send(text, delete_after=5)
        else:
            await channel.send(failure_text(emoji))


async def setup(bot):
    await bot.add_cog(m10s_role_panel(bot))
