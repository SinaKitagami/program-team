import asyncio
import contextlib
import json
import time
from collections import defaultdict
from typing import Any, NamedTuple

import discord
from discord import app_commands
from discord.ext import commands

from core import slash, ui
from core import util as ut
from core.card import Card
from core.errors import REQUEST_ERRORS

TTL = 300
MAX_ROLES = 25
MAX_PANELS = 100
LABEL_LIMIT = 80
TITLE = "思惟奈ちゃん役職パネル"
GUIDE = "ボタンを押すと、役職を付与したり、外したりできます。"
MISSING_ROLE = "(削除された役職)"
AUTO_EMOJIS = "🔴🟠🟡🟢🔵🟣🟤⚫⚪🟥🟧🟨🟩🟦🟪🟫⬛⬜❤🧡💛💚💙💜🤎"
BAD_EMOJI = (
    "その絵文字は使えません。思惟奈ちゃんのいるサーバーの絵文字か、標準の絵文字を使ってください。\n"
    "サーバーの絵文字は、チャットで`\\:名前:`と送ると表示される`<:名前:ID>`を入力します。")
USED_EMOJI = "その絵文字は、もうこのパネルで使っています。"
SINGLE_GUIDE = "-# 付与できる役職は1つだけです。別の役職を押すと、入れ替わります。"
NOT_CHANGED = "パネルを変更できませんでした。パネルの投稿が残っているか、思惟奈ちゃんがそのチャンネルを見られるかを確認してください。"


class Panel(NamedTuple):
    """rolesは、絵文字から役職のIDを引く辞書。singleなら、1人が付けられる役職は1つだけ"""

    roles: dict
    single: bool

    @classmethod
    def from_row(cls, row):
        return cls(json.loads(row["roles"]), bool(row["single"]))


async def toggle_role(member, role, panel):
    """役職を付け外しして、結果の文を返す"""
    if role in member.roles:
        await member.remove_roles(role)
        return f"{role.mention}を外しました。"
    others = {int(role_id) for role_id in panel.roles.values()} if panel.single else set()
    replaced = [other for other in member.roles if other.id in others]
    if not replaced:
        await member.add_roles(role)
        return f"{role.mention}を付与しました。"
    kept = [other for other in member.roles if other not in replaced and not other.is_default()]
    await member.edit(roles=[*kept, role])
    return f"{role.mention}を付与して、{'、'.join(other.mention for other in replaced)}を外しました。"


def failure_text(emoji, role):
    if role is None:
        return f"{emoji}の役職は、削除されているか、パネルから外されています。サーバーの管理者に知らせてください。"
    return (
        f"思惟奈ちゃんの権限が足りないため、{role.mention}の付与や解除ができませんでした。思惟奈ちゃんに「ロールの管理」の権限があるか、"
        "思惟奈ちゃんの役職がその役職より上にあるかを、サーバーの管理者に確認してもらってください。")


def panel_text(message):
    """パネルの見出しと説明。利用者が変えられるので、投稿から読む"""
    for item in message.components:
        for part in getattr(item, "children", ()):
            if isinstance(part, discord.TextDisplay):
                return part.content
    return f"### {TITLE}\n{GUIDE}"


def panel_view(guild, text, panel, color):
    parts = [discord.ui.TextDisplay(text)]
    buttons = []
    lines = []
    for emoji, role_id in panel.roles.items():
        role = guild.get_role(int(role_id))
        lines.append(f"{emoji} {role.mention if role else MISSING_ROLE}")
        buttons.append(RoleButton(emoji, ut.cut(role.name, LABEL_LIMIT) if role else MISSING_ROLE))
    if panel.single:
        lines.append(SINGLE_GUIDE)
    if lines:
        parts += [discord.ui.Separator(), discord.ui.TextDisplay("\n".join(lines))]
    parts += [ui.row(*buttons[start:start + 5]) for start in range(0, len(buttons), 5)]
    view = ui.Layout(timeout=None)
    return view.add_item(discord.ui.Container(*parts, accent_colour=color))


class RoleButton(discord.ui.DynamicItem[discord.ui.Button], template="rolepanel:(?P<emoji>.+)"):
    """パネルのボタン。再起動の後も押せる"""

    def __init__(self, emoji, label=None):
        super().__init__(discord.ui.Button(emoji=emoji, label=label, custom_id=f"rolepanel:{emoji}"))
        self.emoji = emoji

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(match["emoji"])

    @ui.reports_errors
    async def callback(self, interaction: Any):
        await interaction.response.defer(ephemeral=True, thinking=True)
        cog = interaction.client.get_cog("RolePanel")
        panel = await cog.find_panel(interaction.message.id)
        role = panel and interaction.guild.get_role(int(panel.roles.get(self.emoji, 0)))
        try:
            text = role and await toggle_role(interaction.user, role, panel)
        except discord.Forbidden:
            text = None
        await ui.tell(
            interaction, text or failure_text(self.emoji, role), color=ui.COLOR if text else ui.ERROR_COLOR)


class PanelScreen(ui.DeletingScreen):
    """サーバーにある役職パネルの一覧と、選んだパネルの編集"""

    def __init__(self, cog, ctx):
        super().__init__(ctx.author)
        self.require_access(ctx)
        self.cog = cog
        self.ctx = ctx
        self.guild = ctx.guild
        self.chosen = None

    async def draw(self):
        panels = await self.cog.panels_in(self.guild)
        panel = next((panel for panel in panels if panel["id"] == self.chosen), None)
        card = Card("🎭 役職パネル", self.ctx.bot.ec)
        if not panels:
            card.description = "まだパネルはありません。「新しく作る」を押すと、このチャンネルにパネルを出します。"
        else:
            card.description = f"{len(panels)}個のパネルがあります。選ぶと編集できます。"
            card.rows += ui.select_rows(self._choose, "編集するパネルを選ぶ", [
                discord.SelectOption(
                    label=self._place(row), value=str(row["id"]), description=self._names(row),
                    default=row is panel)
                for row in panels[:MAX_PANELS]])
        if panel is None:
            card.rows.append(ui.row(ui.button("新しく作る", self._create, ui.Style.primary)))
            return card.container()
        self._draw_panel(card, panel)
        return card.container()

    def _names(self, row):
        names = [self._role_name(role_id) for role_id in json.loads(row["roles"]).values()]
        return ut.cut(f"役職{len(names)}個:{'、'.join(names)}", 100) if names else "役職はまだありません"

    def _place(self, row):
        channel = self.guild.get_channel_or_thread(row["channel_id"] or 0)
        made_at = discord.utils.snowflake_time(row["id"]).astimezone(ut.JST)
        return ut.cut(f"#{ut.channel_name(channel) if channel else '(削除されたチャンネル)'}・{made_at:%Y/%m/%d %H:%M}", 100)

    def _draw_panel(self, card, panel):
        roles = json.loads(panel["roles"])
        url = f"https://discord.com/channels/{self.guild.id}/{panel['channel_id']}/{panel['id']}"
        card.add_link("パネルを見る", url)
        lines = [f"{emoji} <@&{role_id}>" for emoji, role_id in roles.items()]
        if panel["single"]:
            lines.append("-# 1人に付与できるのは、この中の1つだけです")
        card.add_field("役職", "\n".join(lines) or None)
        if self.is_deleting:
            card.rows.append(self.delete_buttons("このパネルを削除"))
            return
        if roles:
            card.rows.append(ui.row(ui.select(self._remove, "取り除く役職を選ぶ", max_values=len(roles), options=[
                discord.SelectOption(
                    label=self._role_name(role_id), value=emoji, emoji=emoji) for emoji, role_id in roles.items()])))
        card.rows.append(ui.row(
            ui.button("役職を追加", self._ask_roles, ui.Style.primary, disabled=len(roles) >= MAX_ROLES),
            ui.button("新しく作る", self._create),
            ui.More(
                ui.MenuAction("見出しと説明を編集", self._ask_text),
                ui.MenuAction(
                    "いくつでも付与できるようにする" if panel["single"] else "1つだけ付与できるようにする", self._toggle_single),
                ui.MenuAction("パネルを削除", self._ask_delete, is_risky=True))))

    def _role_name(self, role_id):
        role = self.guild.get_role(int(role_id))
        return ut.cut(role.name, 100) if role else MISSING_ROLE

    async def _choose(self, interaction, values):
        self.chosen = int(values[0])
        self.is_deleting = False
        await self.refresh(interaction)

    async def _create(self, interaction):
        if not await self.allow(interaction, "create"):
            return
        await interaction.response.defer()
        try:
            self.chosen = await self.cog.create(self.ctx.channel)
        except REQUEST_ERRORS:
            await self.refresh(interaction, "このチャンネルに投稿できませんでした。思惟奈ちゃんの権限を確認してください。")
        else:
            await self.refresh(interaction, "パネルを出しました。「役職を追加」で、付与する役職を選んでください。")

    async def _ask_roles(self, interaction):
        if not await self.allow(interaction, "add"):
            return
        await self._open_roles(interaction)

    async def _open_roles(self, interaction, roles=(), emoji=None):
        await interaction.response.send_modal(self.form(
            "役職を追加", self._add,
            roles=ui.pick_input("役職", discord.ui.RoleSelect, max_values=MAX_ROLES, default_values=roles),
            emoji=ui.text_input(
                "絵文字",
                description="役職を1つ選んだときだけ使います。空なら自動で付きます。サーバーの絵文字は、<:名前:ID>かIDの数字で入力します",
                placeholder="例:👍、<:sina:653161518346534912>", default=emoji, required=False)))

    async def _add(self, interaction, roles, emoji):
        await interaction.response.defer()
        problem = await self._add_roles(interaction.user, roles, emoji.strip())
        if problem and problem != NOT_CHANGED:
            await ui.ask_again(interaction, problem, lambda pressed: self._open_roles(pressed, roles, emoji))
        else:
            await self.refresh(interaction, problem or ut.unassignable(roles))

    async def _add_roles(self, member, roles, emoji):
        """足せなかったときは理由を返す"""
        if not all(ut.can_give(member, role) for role in roles):
            return ut.CANNOT_GIVE
        async with self.cog.editing[self.chosen]:
            return await self._add_to_panel(roles, emoji)

    async def _add_to_panel(self, roles, emoji):
        panel = await self.cog.read(self.chosen)
        if panel is None:
            return NOT_CHANGED
        current = panel.roles
        if used := [role.mention for role in roles if role.id in map(int, current.values())]:
            return f"{'、'.join(used)}は、もうこのパネルにあります。"
        if len(current) + len(roles) > MAX_ROLES:
            return f"1つのパネルに追加できる役職は、{MAX_ROLES}個までです。"
        if emoji and len(roles) == 1:
            emojis = [ui.find_emoji(self.ctx.bot, emoji)]
            if emojis[0] is None:
                return BAD_EMOJI
            if emojis[0] in current:
                return USED_EMOJI
        else:
            emojis = [mark for mark in AUTO_EMOJIS if mark not in current]
        return await self._change(panel._replace(
            roles={**current, **{mark: role.id for mark, role in zip(emojis, roles, strict=False)}}))

    async def _remove(self, interaction, values):
        if not await self.allow(interaction, "remove"):
            return
        await interaction.response.defer()
        await self.refresh(interaction, await self._edit(lambda panel: panel._replace(
            roles={emoji: role_id for emoji, role_id in panel.roles.items() if emoji not in values})))

    async def _toggle_single(self, interaction):
        if not await self.allow(interaction, "add"):
            return
        await interaction.response.defer()
        await self.refresh(interaction, await self._edit(lambda panel: panel._replace(single=not panel.single)))

    async def _edit(self, change, text=None):
        """今の内容を読んでから書き終えるまで、ほかの人の編集を待たせる"""
        async with self.cog.editing[self.chosen]:
            panel = await self.cog.read(self.chosen)
            return await self._change(panel and change(panel), text)

    async def _change(self, panel, text=None):
        return None if await self.cog.change(self.guild, self.chosen, panel, text) else NOT_CHANGED

    async def _ask_text(self, interaction):
        message = await self.cog.find_message(self.guild, self.chosen)
        if message is None:
            await self.refresh(interaction, NOT_CHANGED)
            return
        title, _, body = panel_text(message).removeprefix("### ").partition("\n")
        await interaction.response.send_modal(self.form(
            "見出しと説明を編集", self._change_text,
            title=ui.text_input("見出し", default=title, max_length=200),
            body=ui.text_input("説明", default=body, is_long=True, max_length=1500, required=False)))

    async def _change_text(self, interaction, title, body):
        await interaction.response.defer()
        await self.refresh(interaction, await self._edit(lambda panel: panel, f"### {title}\n{body}".strip()))

    async def allow_delete(self, interaction):
        return await self.allow(interaction, "delete")

    async def _delete(self, interaction):
        await interaction.response.defer()
        is_deleted = await self.cog.delete(self.guild, self.chosen)
        self.is_deleting = False
        if is_deleted:
            self.chosen = None
        await self.refresh(interaction, "パネルを削除しました。" if is_deleted else "パネルの投稿を削除できませんでした。")


class RolePanel(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._panels = {}
        self._expires = 0
        self.editing = defaultdict(asyncio.Lock)

    async def cog_load(self):
        self.bot.add_dynamic_items(RoleButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(RoleButton)

    async def find_panel(self, message_id):
        """押されるたびにDBを読まないように、全部のパネルを最大5分メモリに持つ"""
        if self._expires < time.monotonic():
            rows = await self.bot.cursor.fetchall("SELECT id, roles, single FROM role_panels")
            self._panels = {row["id"]: Panel.from_row(row) for row in rows}
            self._expires = time.monotonic() + TTL
        return self._panels.get(message_id)

    async def _execute(self, sql, args):
        try:
            await self.bot.cursor.execute(sql, args)
        finally:
            self._expires = 0

    async def panels_in(self, guild):
        return await self.bot.cursor.fetchall(
            "SELECT id, roles, channel_id, single FROM role_panels WHERE guild_id = %s ORDER BY id DESC", (guild.id,))

    async def read(self, panel_id):
        """編集の前に、今の内容をDBから読む"""
        row = await self.bot.cursor.fetchone("SELECT roles, single FROM role_panels WHERE id = %s", (panel_id,))
        return Panel.from_row(row) if row else None

    async def find_message(self, guild, panel_id):
        """パネルの投稿。消えているか、見えなければNone"""
        row = await self.bot.cursor.fetchone("SELECT channel_id FROM role_panels WHERE id = %s", (panel_id,))
        channel = row and guild.get_channel_or_thread(row["channel_id"] or 0)
        if not channel:
            return None
        try:
            return await channel.fetch_message(panel_id)
        except REQUEST_ERRORS:
            return None

    async def create(self, channel):
        message = await channel.send(
            view=panel_view(channel.guild, f"### {TITLE}\n{GUIDE}", Panel({}, False), self.bot.ec),
            allowed_mentions=discord.AllowedMentions.none())
        try:
            await self._execute(
                "INSERT INTO role_panels (id, roles, guild_id, channel_id) VALUES (%s, '{}', %s, %s)",
                (message.id, channel.guild.id, channel.id))
        except Exception:
            await message.delete(delay=0)
            raise
        return message.id

    async def change(self, guild, panel_id, panel, text=None):
        """表示を変えられたときだけ、DBに書く。変えられたかを返す"""
        message = await self.find_message(guild, panel_id)
        if message is None or panel is None:
            return False
        try:
            await message.edit(
                view=panel_view(guild, text or panel_text(message), panel, self.bot.ec),
                allowed_mentions=discord.AllowedMentions.none())
        except REQUEST_ERRORS:
            return False
        await self._execute(
            "UPDATE role_panels SET roles = %s, single = %s WHERE id = %s",
            (json.dumps(panel.roles), panel.single, panel_id))
        return True

    async def delete(self, guild, panel_id):
        """投稿がもう無いときは、記録だけを消す"""
        message = await self.find_message(guild, panel_id)
        if message:
            try:
                with contextlib.suppress(discord.NotFound):
                    await message.delete()
            except REQUEST_ERRORS:
                return False
        await self._execute("DELETE FROM role_panels WHERE id = %s", (panel_id,))
        return True

    @slash.command(description="役職パネルを作ったり、編集したりします。")
    @app_commands.default_permissions(administrator=True)
    @slash.guild_only()
    async def rolepanel(self, ctx):
        await PanelScreen(self, ctx).open(ctx, ephemeral=True)


async def setup(bot):
    await bot.add_cog(RolePanel(bot))
