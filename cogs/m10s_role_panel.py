import json
import time

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui
from core.card import Card

TTL = 300
MAX_ROLES = 25
MAX_PANELS = 25
LABEL_LIMIT = 80
TITLE = "思惟奈ちゃん役職パネル"
GUIDE = "ボタンを押すと、役職を付けたり外したりできます。"
MISSING_ROLE = "(ロール取得失敗)"
AUTO_EMOJIS = "🔴🟠🟡🟢🔵🟣🟤⚫⚪🟥🟧🟨🟩🟦🟪🟫⬛⬜❤🧡💛💚💙💜🤎"
BAD_EMOJI = "その絵文字は使えません。思惟奈ちゃんのいるサーバーの絵文字か、標準の絵文字を指定してください。"
NOT_CHANGED = "パネルを変更できませんでした。パネルの投稿が残っているか確認してください。"


async def toggle_role(member, role):
    """役職を付け外しして、結果の文を返す"""
    if role in member.roles:
        await member.remove_roles(role)
        return f"{role.mention}を外しました。"
    await member.add_roles(role)
    return f"{role.mention}を付けました。"


def failure_text(emoji):
    return f"{emoji}の役職を付け外しできませんでした。サーバーの管理者に、パネルの設定を確認してもらってください。"


def panel_text(message):
    """パネルの見出しと説明。利用者が変えられるので、投稿から読む"""
    for item in message.components:
        for part in getattr(item, "children", ()):
            if isinstance(part, discord.TextDisplay):
                return part.content
    return f"### {TITLE}\n{GUIDE}"


def panel_view(guild, text, roles, color):
    """rolesは、絵文字から役職のIDを引く辞書"""
    parts = [discord.ui.TextDisplay(text)]
    buttons = []
    lines = []
    for emoji, role_id in roles.items():
        role = guild.get_role(int(role_id))
        lines.append(f"{emoji} {role.mention if role else MISSING_ROLE}")
        buttons.append(RoleButton(emoji, ut.cut(role.name, LABEL_LIMIT) if role else MISSING_ROLE))
    if lines:
        parts += [discord.ui.Separator(), discord.ui.TextDisplay("\n".join(lines))]
    parts += [ui.row(*buttons[start:start + 5]) for start in range(0, len(buttons), 5)]
    view = discord.ui.LayoutView(timeout=None)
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
    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        cog = interaction.client.get_cog("m10s_role_panel")
        roles = await cog.find_roles(interaction.message.id)
        role = roles and interaction.guild.get_role(int(roles.get(self.emoji, 0)))
        try:
            text = await toggle_role(interaction.user, role) if role else failure_text(self.emoji)
        except discord.HTTPException:
            text = failure_text(self.emoji)
        await ui.tell(interaction, text, color=ui.COLOR)


class PanelScreen(ui.Screen):
    """サーバーにある役職パネルの一覧と、選んだパネルの編集"""

    def __init__(self, cog, ctx):
        super().__init__(ctx.author)
        self.require_access(ctx)
        self.cog = cog
        self.ctx = ctx
        self.guild = ctx.guild
        self.chosen = None
        self.is_deleting = False

    async def draw(self):
        panels = await self.cog.panels_in(self.guild)
        panel = next((panel for panel in panels if panel["id"] == self.chosen), None)
        card = Card("🎭 役職パネル", self.ctx.bot.ec)
        if not panels:
            card.description = "まだパネルはありません。「新しく作る」を押すと、このチャンネルにパネルを出します。"
        else:
            card.description = f"{len(panels)}個のパネルがあります。選ぶと編集できます。"
            card.rows.append(ui.row(ui.select(self._choose, "編集するパネルを選ぶ", options=[
                discord.SelectOption(
                    label=self._place(row), value=str(row["id"]), description=f"役職{len(json.loads(row['roles']))}個",
                    default=row is panel)
                for row in panels[:MAX_PANELS]])))
        if panel is None:
            card.rows.append(ui.row(ui.button("新しく作る", self._create, ui.Style.primary)))
            return card.container()
        self._draw_panel(card, panel)
        return card.container()

    def _place(self, row):
        channel = self.guild.get_channel_or_thread(row["channel_id"] or 0)
        made_at = discord.utils.snowflake_time(row["id"]).astimezone(ut.JST)
        return ut.cut(f"#{ut.channel_name(channel) if channel else '(消えたチャンネル)'}・{made_at:%Y/%m/%d %H:%M}", 100)

    def _draw_panel(self, card, panel):
        roles = json.loads(panel["roles"])
        url = f"https://discord.com/channels/{self.guild.id}/{panel['channel_id']}/{panel['id']}"
        card.add_link("パネルを見る", url)
        lines = [f"{emoji} <@&{role_id}>" for emoji, role_id in roles.items()]
        card.add_field("役職", "\n".join(lines) or None)
        if self.is_deleting:
            card.rows.append(ui.row(
                ui.button("このパネルを消す", self._delete, ui.Style.danger), ui.button("やめる", self._keep)))
            return
        if roles:
            card.rows.append(ui.row(ui.select(self._remove, "取り除く役職を選ぶ", options=[
                discord.SelectOption(
                    label=self._role_name(role_id), value=emoji, emoji=emoji) for emoji, role_id in roles.items()])))
        card.rows.append(ui.row(
            ui.button("役職を足す", self._ask_roles, ui.Style.primary, disabled=len(roles) >= MAX_ROLES),
            ui.button("新しく作る", self._create),
            ui.More(
                ui.MenuAction("見出しと説明を変える", self._ask_text),
                ui.MenuAction("パネルを消す", self._ask_delete, is_risky=True))))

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
        except discord.HTTPException:
            await self.refresh(interaction, "このチャンネルに投稿できませんでした。私の権限を確認してください。")
        else:
            await self.refresh(interaction, "パネルを出しました。「役職を足す」で、付けられる役職を選んでください。")

    async def _ask_roles(self, interaction):
        if not await self.allow(interaction, "add"):
            return
        await interaction.response.send_modal(self.form(
            "役職を足す", self._add,
            roles=ui.pick_input("役職", discord.ui.RoleSelect, max_values=MAX_ROLES),
            emoji=ui.text_input(
                "絵文字", description="役職を1つ選んだときだけ使います。省略すると自動で付けます。", required=False)))

    async def _add(self, interaction, roles, emoji):
        await interaction.response.defer()
        await self.refresh(interaction, await self._add_roles(roles, emoji.strip()))

    async def _add_roles(self, roles, emoji):
        """足せなかったときは理由を返す"""
        if not all(ut.can_give(self.ctx.author, role) for role in roles):
            return ut.CANNOT_GIVE
        current = await self.cog.read(self.chosen)
        if current is None:
            return NOT_CHANGED
        if len(current) + len(roles) > MAX_ROLES:
            return f"1つのパネルに追加できる役職は、{MAX_ROLES}個までです。"
        if emoji and len(roles) == 1:
            emojis = [ui.find_emoji(self.ctx.bot, emoji)]
            if emojis[0] is None:
                return BAD_EMOJI
            if emojis[0] in current:
                return "その絵文字は、もうこのパネルで使っています。"
        else:
            emojis = [mark for mark in AUTO_EMOJIS if mark not in current]
        return await self._change({**current, **{mark: role.id for mark, role in zip(emojis, roles)}})

    async def _remove(self, interaction, values):
        if not await self.allow(interaction, "remove"):
            return
        await interaction.response.defer()
        roles = await self.cog.read(self.chosen) or {}
        await self.refresh(interaction, await self._change(
            {emoji: role_id for emoji, role_id in roles.items() if emoji not in values}))

    async def _change(self, roles, text=None):
        return None if await self.cog.change(self.guild, self.chosen, roles, text) else NOT_CHANGED

    async def _ask_text(self, interaction):
        message = await self.cog.find_message(self.guild, self.chosen)
        if message is None:
            await self.refresh(interaction, NOT_CHANGED)
            return
        title, _, body = panel_text(message).removeprefix("### ").partition("\n")
        await interaction.response.send_modal(self.form(
            "見出しと説明を変える", self._change_text,
            title=ui.text_input("見出し", default=title, max_length=200),
            body=ui.text_input("説明", default=body, is_long=True, max_length=1500, required=False)))

    async def _change_text(self, interaction, title, body):
        await interaction.response.defer()
        roles = await self.cog.read(self.chosen)
        await self.refresh(interaction, await self._change(roles, f"### {title}\n{body}".strip()))

    async def _ask_delete(self, interaction):
        if not await self.allow(interaction, "delete"):
            return
        self.is_deleting = True
        await self.refresh(interaction)

    async def _keep(self, interaction):
        self.is_deleting = False
        await self.refresh(interaction)

    async def _delete(self, interaction):
        await interaction.response.defer()
        is_deleted = await self.cog.delete(self.guild, self.chosen)
        self.is_deleting = False
        if is_deleted:
            self.chosen = None
        await self.refresh(interaction, "パネルを消しました。" if is_deleted else "パネルの投稿を消せませんでした。")


class m10s_role_panel(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._panels = {}
        self._expires = 0

    async def cog_load(self):
        self.bot.add_dynamic_items(RoleButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(RoleButton)

    async def find_roles(self, message_id):
        """パネルの絵文字と役職のID。押されるたびにDBを読まないように、全部のパネルを最大5分メモリに持つ"""
        if self._expires < time.monotonic():
            rows = await self.bot.cursor.fetchall("SELECT id, roles FROM role_panels")
            self._panels = {row["id"]: json.loads(row["roles"]) for row in rows}
            self._expires = time.monotonic() + TTL
        return self._panels.get(message_id)

    async def _execute(self, sql, args):
        try:
            await self.bot.cursor.execute(sql, args)
        finally:
            self._expires = 0

    async def panels_in(self, guild):
        return await self.bot.cursor.fetchall(
            "SELECT id, roles, channel_id FROM role_panels WHERE guild_id = %s ORDER BY id DESC", (guild.id,))

    async def read(self, panel_id):
        """編集の前に、今の役職をDBから読む"""
        row = await self.bot.cursor.fetchone("SELECT roles FROM role_panels WHERE id = %s", (panel_id,))
        return json.loads(row["roles"]) if row else None

    async def find_message(self, guild, panel_id):
        """パネルの投稿。消えているか、見えなければNone"""
        row = await self.bot.cursor.fetchone("SELECT channel_id FROM role_panels WHERE id = %s", (panel_id,))
        channel = row and guild.get_channel_or_thread(row["channel_id"] or 0)
        if not channel:
            return None
        try:
            return await channel.fetch_message(panel_id)
        except discord.HTTPException:
            return None

    async def create(self, channel):
        message = await channel.send(view=panel_view(
            channel.guild, f"### {TITLE}\n{GUIDE}", {}, self.bot.ec), allowed_mentions=discord.AllowedMentions.none())
        await self._execute(
            "INSERT INTO role_panels (id, roles, guild_id, channel_id) VALUES (%s, '{}', %s, %s)",
            (message.id, channel.guild.id, channel.id))
        return message.id

    async def change(self, guild, panel_id, roles, text=None):
        """表示を変えられたときだけ、DBに書く。変えられたかを返す"""
        message = await self.find_message(guild, panel_id)
        if message is None or roles is None:
            return False
        try:
            await message.edit(
                view=panel_view(guild, text or panel_text(message), roles, self.bot.ec),
                allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            return False
        await self._execute(
            "UPDATE role_panels SET roles = %s WHERE id = %s", (json.dumps(roles), panel_id))
        return True

    async def delete(self, guild, panel_id):
        """投稿がもう無いときは、記録だけを消す"""
        message = await self.find_message(guild, panel_id)
        if message:
            try:
                await message.delete()
            except discord.NotFound:
                pass
            except discord.HTTPException:
                return False
        await self._execute("DELETE FROM role_panels WHERE id = %s", (panel_id,))
        return True

    @slash.command(description="役職パネルを作ったり、編集したりします。")
    @app_commands.default_permissions(administrator=True)
    @slash.guild_only()
    async def rolepanel(self, ctx):
        await PanelScreen(self, ctx).open(ctx, ephemeral=True)


async def setup(bot):
    await bot.add_cog(m10s_role_panel(bot))
