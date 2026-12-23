import asyncio
import functools
import json
import random
import re
from typing import Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash
from core.ui import InputModal, ask_again

MESSAGE_LIMIT = 2000
MAX_COMMANDS = 100
FEATURE_LOCKS = {
    "level_count": "clevel",
    "send_hashtag": "shash",
    "server_command": "scom",
    "profile_reaction": "disable_profile_msg",
}
COMMAND_KINDS = (
    ("one", "決まった返信", "いつも同じ内容を返す"),
    ("random", "ランダム", "書いた中から1つを選んで返す"),
    ("role", "役職", "使った人に役職を付け外しする"),
)
def is_admin(ctx):
    return ctx.author.guild_permissions.administrator or ctx.author.id == ut.CREATOR_ID


def can_manage_commands(channel, user):
    permissions = channel.permissions_for(user)
    return (permissions.manage_guild and permissions.manage_roles) or user.id == ut.CREATOR_ID


def fill_emojis(text, emojis):
    """{0}を絵文字の一覧に、{0[番号]}をその絵文字に置き換える。ほかの波括弧はそのまま残す"""
    def replace(match):
        index = match[1]
        if index is None:
            return str(emojis)
        return emojis[int(index)] if int(index) < len(emojis) else match[0]
    return re.sub(r"\{0(?:\[(\d+)\])?\}", replace, text)


class CommandModal(InputModal, title="独自コマンドの登録"):
    """独自コマンドの種類、説明、返事を書く画面"""

    def __init__(self, bot, name, emojis, can_use_role, *, kind=None, guide=None, reply=None, role=None):
        super().__init__()
        self.bot = bot
        self.name = name
        self.emojis = [str(emoji) for emoji in emojis]
        self.can_use_role = can_use_role
        self.again = functools.partial(CommandModal, bot, name, emojis, can_use_role)

        self.kind = discord.ui.RadioGroup(options=[
            discord.RadioGroupOption(label=label, value=value, description=description, default=value == kind)
            for value, label, description in COMMAND_KINDS if value != "role" or can_use_role])
        self.guide = discord.ui.TextInput(default=guide, max_length=1000)
        self.reply = discord.ui.TextInput(
            default=reply, required=False, max_length=4000, style=discord.TextStyle.paragraph)
        self.role = discord.ui.RoleSelect(required=False, default_values=[role] if role else [])

        self.add_item(discord.ui.Label(text="種類", component=self.kind))
        self.add_item(discord.ui.Label(text="コマンドの説明", component=self.guide))
        self.add_item(discord.ui.Label(
            text="返信内容", description="ランダムは1行に1つ書く。返信の中で改行するときは\\nと書く", component=self.reply))
        if can_use_role:
            self.add_item(discord.ui.Label(
                text="付け外しする役職", description="種類が役職のときだけ選ぶ", component=self.role))
        if self.emojis:
            self.add_item(discord.ui.TextDisplay(self._emoji_guide()))

    def _emoji_guide(self):
        text = "返信内容に`{0[番号]}`と書くと、サーバー絵文字になります。\n"
        for index, emoji in enumerate(self.emojis):
            item = f"{index}:{emoji} "
            if len(text) + len(item) > MESSAGE_LIMIT:
                break
            text += item
        return text

    async def on_submit(self, interaction):
        kind = self.kind.value
        role = self.role.values[0] if self.role.values else None
        problem = None
        if kind == "role":
            reply = role.id if role else None
            problem = None if role else "役職を選んでください。"
        else:
            reply = self._replies(interaction, kind)
            texts = reply if kind == "random" else [reply]
            if not any(texts):
                problem = "返信内容を書いてください。"
            elif any(len(text) > MESSAGE_LIMIT for text in texts):
                problem = f"返信内容は、1つにつき{MESSAGE_LIMIT}文字までです。"
        if problem:
            await ask_again(interaction, problem, functools.partial(
                self.again, kind=kind, guide=self.guide.value, reply=self.reply.value, role=role))
            return
        is_manager = can_manage_commands(interaction.channel, interaction.user)
        async with self.bot.settings.guilds.edit(interaction.guild_id, "commands") as commands_:
            is_allowed = is_manager or (kind != "role" and self.name not in commands_)
            is_full = self.name not in commands_ and len(commands_) >= MAX_COMMANDS
            if is_allowed and not is_full:
                commands_[self.name] = {
                    "mode": kind, "rep": reply, "createdBy": interaction.user.id, "guide": self.guide.value}
        if is_allowed and is_full:
            text = f"独自コマンドは、1つのサーバーに{MAX_COMMANDS}件までです。"
        else:
            text = await self.bot._(interaction.user, "scmd-add-fin" if is_allowed else "need-manage")
        await interaction.response.send_message(text)

    def _replies(self, interaction, kind):
        text = ut.plain_mentions(self.reply.value, interaction.guild)
        if kind == "one":
            return fill_emojis(text, self.emojis)
        return [fill_emojis(line.replace("\\n", "\n"), self.emojis) for line in text.splitlines() if line.strip()]


class settings(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    setting_cmds = slash.Group(name="settings")

    async def _change_language(self, ctx, table, row_id, lang):
        if lang not in self.bot.translate_handler.supported_locales:
            await ctx.send(await ctx._("setl-cantuse"))
            return
        await table.update(row_id, lang=lang)
        await ctx.send(await ctx._("setl-set"))

    @setting_cmds.command(description="思惟奈ちゃんの一部場面でのサーバー言語設定")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(lang="設定言語")
    @slash.guild_only()
    async def guildlang(self, ctx, lang: str):
        await self._change_language(ctx, self.bot.settings.guilds, ctx.guild.id, lang)

    @setting_cmds.command(description="思惟奈ちゃんの一部場面でのサーバー言語設定")
    @app_commands.describe(lang="設定言語")
    async def userlang(self, ctx, lang: str):
        await self.bot.settings.ensure_user(ctx.author)
        await self._change_language(ctx, self.bot.settings.users, ctx.author.id, lang)

    @guildlang.autocomplete("lang")
    @userlang.autocomplete("lang")
    async def _complete_language(self, _interaction, current):
        return ut.choices(self.bot.translate_handler.supported_locales, current)

    @setting_cmds.command(description="思惟奈ちゃんのサーバーログの送信設定を行います。")
    @app_commands.describe(channel="送信先チャンネル")
    @slash.guild_only()
    async def sendlogto(self, ctx, channel: Optional[discord.TextChannel]):
        if not is_admin(ctx):
            await ctx.send("このコマンドの使用には、管理者権限が必要です。")
            return
        await ctx.defer()
        await self.bot.settings.guilds.update(ctx.guild.id, sendlog=channel.id if channel else None)
        if channel is None:
            await ctx.send("解除しました。")
            return
        if await self._send_test_log(ctx.guild.me):
            await ctx.send("変更しました。ニックネーム変更通知が送られているかどうか確認してください。")
        else:
            await ctx.send("変更しました。Botに自分のニックネームを変える権限がないため、確認用の通知は送っていません。")

    async def _send_test_log(self, me):
        nick = me.nick
        try:
            await me.edit(nick="ニックネーム変更テスト")
            await asyncio.sleep(1)
            await me.edit(nick=nick)
        except discord.Forbidden:
            return False
        await asyncio.sleep(1)
        return True

    @slash.command(description="指定されたコマンドに対して、利用制限をかけることができます。")
    @app_commands.describe(mode="使用するモード", comname="(add/del)制限をかける/解除するコマンドの名前")
    @slash.guild_only()
    async def comlock(self, ctx, mode: Literal["add", "del", "view"], comname: Optional[str]):
        guilds = self.bot.settings.guilds
        if mode == "view":
            locks = (await guilds.get(ctx.guild.id))["lockcom"]
            await ctx.send(await ctx._("comlock-view", json.dumps(locks)))
            return
        if not comname:
            await ctx.send("コマンド名が指定されていません！")
            return
        if not is_admin(ctx):
            await ctx.send(await ctx._("need-admin"))
            return
        async with guilds.edit(ctx.guild.id, "lockcom") as locks:
            known = comname in locks
            if mode == "add" and not known:
                locks.append(comname)
            elif mode == "del":
                locks[:] = [name for name in locks if name != comname]
        if mode == "add":
            await ctx.send(f"`{comname}`は、すでに登録されています。" if known else await ctx._("upf-add", comname))
        else:
            await ctx.send(await ctx._("deleted-text") if known else f"`{comname}`は登録されていません。")

    @comlock.autocomplete("comname")
    async def _complete_lock(self, interaction, current):
        if interaction.namespace.mode == "del":
            return ut.choices((await self.bot.settings.guilds.get(interaction.guild_id))["lockcom"], current)
        return ut.choices(sorted({command.name for command in self.bot.tree.walk_commands()}), current)

    @setting_cmds.command(description="メンバーの参加、退出時のメッセージ設定")
    @app_commands.describe(mode="どうするか", when="送信を行うとき", channel="送信先チャンネル", content="送信文字列")
    @app_commands.choices(mode=[
        app_commands.Choice(name="view", value=0),
        app_commands.Choice(name="set", value=1),
    ])
    @app_commands.choices(when=[
        app_commands.Choice(name="join", value="welcome"),
        app_commands.Choice(name="leave", value="cu"),
    ])
    @app_commands.choices(channel=[
        app_commands.Choice(name="system_channel", value="sysch"),
        app_commands.Choice(name="dm", value="dm"),
    ])
    @slash.guild_only()
    async def set_action_msg(self, ctx, mode: int, when: Optional[str] = "welcome", channel: Optional[str] = "sysch",
                             *, content: Optional[str]):
        if mode == 0:
            await self._show_action_messages(ctx)
        elif mode == 1:
            if not (ctx.channel.permissions_for(ctx.author).administrator or ctx.author.id == ut.CREATOR_ID):
                await ctx.send(await ctx._("need-admin"))
                return
            async with self.bot.settings.guilds.edit(ctx.guild.id, "jltasks") as saved:
                saved[when] = {"content": content, "sendto": channel}
            await ctx.send(await ctx._("ssm-set"))

    async def _show_action_messages(self, ctx):
        saved = (await self.bot.settings.guilds.get(ctx.guild.id))["jltasks"]
        embed = discord.Embed(title=await ctx._("ssm-sendcontent"), description=ctx.guild.name, color=self.bot.ec)
        send_to = await ctx._("ssm-sendto")
        for when, label in (("welcome", "ssm-welcome"), ("cu", "ssm-seeyou")):
            if when in saved:
                embed.add_field(
                    name=await ctx._(label),
                    value=f"{saved[when].get('content')}({send_to}:{saved[when].get('sendto')})")
        await ctx.send(embed=embed)

    @setting_cmds.command(description="サーバー独自の応答コマンドを作成できます。(/server_commandで呼び出せます。)")
    @app_commands.describe(mode="どうするか", name="コマンド名")
    @app_commands.choices(mode=[
        app_commands.Choice(name="add", value=0),
        app_commands.Choice(name="help", value=1),
        app_commands.Choice(name="all", value=2),
        app_commands.Choice(name="delete", value=3),
    ])
    @slash.guild_only()
    async def servercmd(self, ctx, mode: int, name: Optional[str]):
        saved = (await self.bot.settings.guilds.get(ctx.guild.id))["commands"]
        if mode == 0:
            await self._add_command(ctx, name, saved)
        elif mode == 1:
            await self._show_command(ctx, name, saved)
        elif mode == 2:
            if saved:
                await ctx.send(ut.cut(f"{await ctx._('scmd-all-list')}{list(saved)}", MESSAGE_LIMIT))
            else:
                await ctx.send(await ctx._("scmd-all-notfound"))
        elif mode == 3:
            await self._delete_command(ctx, name)
        else:
            await ctx.send(await ctx._("scmd-except"))

    @servercmd.autocomplete("name")
    async def _complete_command(self, interaction, current):
        return ut.choices((await self.bot.settings.guilds.get(interaction.guild_id))["commands"], current)

    async def _show_command(self, ctx, name, saved):
        if not saved:
            await ctx.send(await ctx._("scmd-all-notfound"))
        elif name not in saved:
            await ctx.send(await ctx._("scmd-help-notfound"))
        else:
            author = saved[name]["createdBy"]
            if isinstance(author, int):
                author = await self.bot.fetch_user(author)
            await ctx.send(await ctx._("scmd-help-title", name, author, saved[name]["guide"]))

    async def _delete_command(self, ctx, name):
        if not can_manage_commands(ctx.channel, ctx.author):
            await ctx.send(await ctx._("need-manage"))
            return
        async with self.bot.settings.guilds.edit(ctx.guild.id, "commands") as saved:
            deleted = saved.pop(name, None)
        await ctx.send(await ctx._("scmd-help-notfound" if deleted is None else "scmd-del"))

    async def _add_command(self, ctx, name, saved):
        if not name:
            await ctx.send("コマンド名が指定されていません！")
            return
        if name in saved and not can_manage_commands(ctx.channel, ctx.author):
            await ctx.send(await ctx._("need-manage"))
            return
        await ctx.open(CommandModal(self.bot, name, ctx.guild.emojis, can_manage_commands(ctx.channel, ctx.author)))

    @slash.command(description="このサーバーの独自コマンドを使います。")
    @app_commands.describe(name="コマンド名")
    @app_commands.autocomplete(name=_complete_command)
    @slash.guild_only()
    async def server_command(self, ctx, name: str):
        guild = await self.bot.settings.guilds.get(ctx.guild.id)
        if "scom" in guild["lockcom"]:
            await ctx.send("このサーバーでは、独自コマンドが無効になっています。", ephemeral=True)
        elif name not in guild["commands"]:
            await ctx.send(await ctx._("scmd-help-notfound"), ephemeral=True)
        else:
            await ctx.send(await self._custom_reply(ctx, guild["commands"][name]))

    async def _custom_reply(self, ctx, command):
        if command["mode"] == "random":
            return random.choice(command["rep"])
        if command["mode"] == "one":
            return command["rep"]
        role = ctx.guild.get_role(command["rep"])
        if role is None:
            return await ctx._("scmd-notfound-role")
        if role >= ctx.author.top_role:
            return await ctx._("scmd-notrole")
        if role in ctx.author.roles:
            await ctx.author.remove_roles(role)
            return await ctx._("scmd-delrole")
        await ctx.author.add_roles(role)
        return await ctx._("scmd-addrole")

    @slash.command(description="ハッシュタグとしてチャンネルを使用する設定を切り替えます。")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @slash.guild_only()
    async def hashtag(self, ctx):
        async with self.bot.settings.guilds.edit(ctx.guild.id, "hash") as channels:
            connected = ctx.channel.id in channels
            if connected:
                channels.remove(ctx.channel.id)
            else:
                channels.append(ctx.channel.id)
        await ctx.send(await ctx._("hash-disconnect" if connected else "hash-connect"))

    @setting_cmds.command(description="レベルアップ通知の送信先を変更できます。")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(to="送信先チャンネル")
    @slash.guild_only()
    async def levelupsendto(self, ctx, to: Optional[discord.TextChannel]):
        await self.bot.settings.guilds.update(ctx.guild.id, levelupsendto=to.id if to else 0)
        await ctx.send(await ctx._("changed"))

    @setting_cmds.command(description="機能の有効化設定")
    @app_commands.describe(feature_name="設定する機能", enable="有効にするかどうか")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @slash.guild_only()
    async def toggle_features(
            self, ctx, feature_name: Literal[
                "level_count", "send_hashtag", "server_command", "profile_reaction"],
            enable: bool = True):
        lock = FEATURE_LOCKS[feature_name]
        async with self.bot.settings.guilds.edit(ctx.guild.id, "lockcom") as locks:
            if enable and lock in locks:
                locks.remove(lock)
            elif not enable and lock not in locks:
                locks.append(lock)
        await ctx.send(f"機能`{feature_name}`を{'有効' if enable else '無効'}にしました。")


async def setup(bot):
    await bot.add_cog(settings(bot))
