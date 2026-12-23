import asyncio
import json
from dataclasses import dataclass, field

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash
from core.ui import InputModal, OwnerView, find_emoji, reports_errors

DEFAULT_NEXT = "➡"
CLOSE_SECONDS = 10
CHANNEL_PREFIX = "sinaauth-"
EDITOR_TIMEOUT = 840
MAX_OPTIONS = 20
MAX_PAGES = 25
MAX_VIEWERS = 25
PREVIEW_LIMIT = 100
FIELD_LIMIT = 1024
TITLE = "サーバーユーザー認証"
NOT_FOUND = "見つかりません"
DONE = "> サーバーユーザー認証\n あなたの認証が完了しました！\n10秒後にこのチャンネルは削除されます。"
CANNOT_GIVE = "> サーバーユーザー認証\n　役職を付けられませんでした。サーバーの管理者に知らせてください。"
GUIDE = """
        ✏で設定を行います。
        🔄で利用設定を切り替えます。
        ❌で表示を消します。"""


@dataclass
class Setting:
    """認証の設定。pagesの1つは{"text", "reactions", "give_role"}で、give_roleはreactionsと同じ順"""

    category: int | None = None
    is_used: bool = True
    viewers: list = field(default_factory=list)
    next_emoji: str = DEFAULT_NEXT
    pages: list = field(default_factory=list)
    role: int | None = None


async def load(bot, guild_id):
    row = await bot.cursor.fetchone("SELECT * FROM welcome_auth WHERE id = %s", (guild_id,))
    return row and Setting(
        category=row["category"], is_used=bool(row["uses"]), viewers=json.loads(row["can_view"]),
        next_emoji=find_emoji(bot, row["next_reaction"]) or DEFAULT_NEXT, pages=json.loads(row["au_w"]),
        role=row["give_role"])


async def save(bot, guild_id, setting):
    await bot.cursor.execute(
        "INSERT INTO welcome_auth (id, category, uses, can_view, next_reaction, au_w, give_role)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)"
        " ON DUPLICATE KEY UPDATE category = VALUES(category), can_view = VALUES(can_view),"
        " next_reaction = VALUES(next_reaction), au_w = VALUES(au_w), give_role = VALUES(give_role)",
        (guild_id, setting.category, setting.is_used, json.dumps(setting.viewers), setting.next_emoji,
         json.dumps(setting.pages), setting.role))


def page_message(bot, setting, number, chosen=()):
    """参加した人に見せるページ。chosenは選んだ選択肢の番号"""
    page = setting.pages[number]
    view = discord.ui.View(timeout=None)
    for index, text in enumerate(page["reactions"][:MAX_OPTIONS]):
        view.add_item(OptionButton(number, index, find_emoji(bot, str(text)), index in chosen))
    view.add_item(NextButton(number, setting.next_emoji))
    embed = ut.getEmbed(TITLE, f"※{setting.next_emoji}で進行します。\n{page['text']}")
    return {"embed": embed, "view": view}


def chosen_options(message):
    """押されて色の変わっている選択肢の番号"""
    return {
        int(button.custom_id.rsplit(":", 1)[1]) for row in message.components for button in row.children
        if button.custom_id.startswith("auth:pick:") and button.style is discord.ButtonStyle.success}


async def find_page(interaction, number):
    """押した人が本人で、ページがまだあれば設定を返す。違えば案内する"""
    if interaction.channel.topic != str(interaction.user.id):
        await interaction.response.send_message("認証を受ける本人だけが操作できます。", ephemeral=True)
        return None
    setting = await load(interaction.client, interaction.guild_id)
    if setting is None or number >= len(setting.pages):
        await interaction.response.send_message(
            "認証の設定が変わったため、続けられません。サーバーの管理者に知らせてください。", ephemeral=True)
        return None
    return setting


class OptionButton(discord.ui.DynamicItem[discord.ui.Button], template=r"auth:pick:(?P<page>\d+):(?P<index>\d+)"):
    def __init__(self, page, index, emoji=None, is_chosen=False):
        super().__init__(discord.ui.Button(
            emoji=emoji, label=None if emoji else f"選択肢{index + 1}", custom_id=f"auth:pick:{page}:{index}",
            style=discord.ButtonStyle.success if is_chosen else discord.ButtonStyle.secondary))
        self.page = page
        self.index = index

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(int(match["page"]), int(match["index"]))

    @reports_errors
    async def callback(self, interaction):
        setting = await find_page(interaction, self.page)
        if setting:
            chosen = chosen_options(interaction.message) ^ {self.index}
            await interaction.response.edit_message(
                **page_message(interaction.client, setting, self.page, chosen))


class NextButton(discord.ui.DynamicItem[discord.ui.Button], template=r"auth:next:(?P<page>\d+)"):
    def __init__(self, page, emoji=DEFAULT_NEXT):
        super().__init__(discord.ui.Button(
            emoji=emoji, label="次へ", custom_id=f"auth:next:{page}", style=discord.ButtonStyle.primary))
        self.page = page

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(int(match["page"]))

    @reports_errors
    async def callback(self, interaction):
        setting = await find_page(interaction, self.page)
        if setting is None:
            return
        await interaction.response.defer()
        given = setting.pages[self.page]["give_role"]
        role_ids = [given[index] for index in sorted(chosen_options(interaction.message)) if index < len(given)]
        is_last = self.page + 1 >= len(setting.pages)
        roles = [role for role in map(interaction.guild.get_role, filter(None, role_ids)) if role]
        if is_last:
            roles.append(interaction.guild.get_role(setting.role))
        if None in roles or not await self._give(interaction.user, roles):
            await interaction.followup.send(CANNOT_GIVE)
        elif is_last:
            await interaction.edit_original_response(view=None)
            await self._finish(interaction.channel)
        else:
            await interaction.edit_original_response(**page_message(interaction.client, setting, self.page + 1))

    @staticmethod
    async def _give(member, roles):
        try:
            await member.add_roles(*roles)
        except discord.HTTPException:
            return False
        return True

    @staticmethod
    async def _finish(channel):
        await channel.send(DONE)
        if channel.permissions_for(channel.guild.me).manage_channels:
            await asyncio.sleep(CLOSE_SECONDS)
            await channel.delete()


class AdminView(OwnerView):
    """開いた後に管理者でなくなった人は、押せなくする"""

    async def interaction_check(self, interaction):
        if not await super().interaction_check(interaction):
            return False
        if interaction.permissions.administrator:
            return True
        await interaction.response.send_message("この操作には、管理者権限が必要です。", ephemeral=True)
        return False


class PanelView(AdminView):
    """/authsettingの最初の表示"""

    def __init__(self, cog, owner, setting):
        super().__init__(owner)
        self.cog = cog
        self.setting = setting

    async def on_timeout(self):
        try:
            await self.message.delete()
            await self.message.channel.send(
                "一定時間操作がなかったため、パネルを削除しました。設定する際は再度コマンド実行をお願いします。")
        except discord.HTTPException:
            pass

    @discord.ui.button(emoji="✏", label="設定")
    async def edit(self, interaction, _button):
        self.stop()
        await interaction.response.edit_message(view=None)
        view = EditorView(self.cog.bot, self.owner, self.setting or Setting(), is_new=self.setting is None)
        view.message = await interaction.followup.send(embed=view.create_embed(), view=view, ephemeral=True, wait=True)

    @discord.ui.button(emoji="🔄", label="利用設定の切り替え")
    async def toggle(self, interaction, _button):
        self.stop()
        if self.setting is None:
            text = "初めに✏から利用設定を行ってください。"
        else:
            await self.cog.bot.cursor.execute(
                "UPDATE welcome_auth SET uses = %s WHERE id = %s", (not self.setting.is_used, interaction.guild_id))
            text = f"利用設定を「{'使用しない' if self.setting.is_used else '使用する'}」に切り替えました。"
        await interaction.response.edit_message(embed=ut.getEmbed("認識ウィザード", text), view=None)

    @discord.ui.button(emoji="❌", label="閉じる")
    async def close(self, interaction, _button):
        self.stop()
        await interaction.response.defer()
        await interaction.delete_original_response()


class EditorView(AdminView):
    """設定の下書き。「保存する」を押すまでDBに書かない"""

    def __init__(self, bot, owner, setting, *, is_new):
        super().__init__(owner, timeout=EDITOR_TIMEOUT)
        self.bot = bot
        self.setting = setting
        self.is_new = is_new
        self.page = 0
        self.last_interaction = None
        self._refresh()

    @property
    def current(self):
        return self.setting.pages[self.page]

    def _refresh(self):
        pages = self.setting.pages
        self.page = max(0, min(self.page, len(pages) - 1))
        self.choose_page.options = [
            discord.SelectOption(
                label=f"{number + 1}ページ目", value=str(number), default=number == self.page,
                description=ut.cut(" ".join(page["text"].split()), PREVIEW_LIMIT) or None)
            for number, page in enumerate(pages)] or [discord.SelectOption(label="ページはまだありません")]
        self.choose_page.disabled = not pages
        for button in (self.rewrite, self.add_option, self.clear_options, self.delete_page):
            button.disabled = not pages
        self.add_page.disabled = len(pages) >= MAX_PAGES

    def create_embed(self):
        setting, guild = self.setting, self.owner.guild
        embed = discord.Embed(
            title=f"認証ウィザードの{'作成' if self.is_new else '編集'}",
            description="「基本の設定」と「ページを追加」で内容を決めて、最後に「保存する」を押してください。")
        embed.add_field(name="与える役職", value=role_name(guild, setting.role) if setting.role else "未設定")
        embed.add_field(name="認証を閲覧できる役職", value=viewer_names(guild, setting.viewers))
        embed.add_field(name="作成されるカテゴリー", value=category_name(guild, setting.category))
        embed.add_field(name="次に進む絵文字", value=setting.next_emoji)
        if setting.pages:
            options = [
                f"{emoji} {role_name(guild, role_id) if role_id else '(役職なし)'}"
                for emoji, role_id in zip(self.current["reactions"], self.current["give_role"], strict=False)]
            embed.add_field(
                name=f"{self.page + 1}ページ目(全{len(setting.pages)}ページ)",
                value=ut.cut(self.current["text"], FIELD_LIMIT) or "(本文なし)", inline=False)
            embed.add_field(name="選択肢", value=ut.cut("\n".join(options), FIELD_LIMIT) or "なし", inline=False)
        return embed

    async def redraw(self, interaction):
        self.last_interaction = interaction
        self._refresh()
        await interaction.response.edit_message(embed=self.create_embed(), view=self)

    async def on_timeout(self):
        try:
            await (self.last_interaction.edit_original_response if self.last_interaction else self.message.edit)(
                content="タイムアウトしました。再度設定をするには、初めからやり直してください。", embed=None, view=None)
        except discord.HTTPException:
            pass

    @discord.ui.select(placeholder="編集するページ", row=0, options=[discord.SelectOption(label="1ページ目")])
    async def choose_page(self, interaction, select):
        self.page = int(select.values[0])
        await self.redraw(interaction)

    @discord.ui.button(label="このページを書き直す", row=1)
    async def rewrite(self, interaction, _button):
        await interaction.response.send_modal(PageModal(self, self.page))

    @discord.ui.button(label="選択肢を追加", row=1)
    async def add_option(self, interaction, _button):
        if len(self.current["reactions"]) >= MAX_OPTIONS:
            await interaction.response.send_message(f"選択肢は、1ページに{MAX_OPTIONS}個までです。", ephemeral=True)
        else:
            await interaction.response.send_modal(OptionModal(self))

    @discord.ui.button(label="選択肢を全部消す", row=1)
    async def clear_options(self, interaction, _button):
        self.current.update(reactions=[], give_role=[])
        await self.redraw(interaction)

    @discord.ui.button(label="このページを消す", row=1)
    async def delete_page(self, interaction, _button):
        del self.setting.pages[self.page]
        await self.redraw(interaction)

    @discord.ui.button(label="基本の設定", row=2)
    async def edit_basics(self, interaction, _button):
        await interaction.response.send_modal(BasicsModal(self))

    @discord.ui.button(label="ページを追加", row=2)
    async def add_page(self, interaction, _button):
        await interaction.response.send_modal(PageModal(self, len(self.setting.pages)))

    @discord.ui.button(label="保存する", row=2, style=discord.ButtonStyle.primary)
    async def store(self, interaction, _button):
        if not self.setting.role:
            text = "先に「基本の設定」で、認証後に与える役職を選んでください。"
        elif not self.setting.pages:
            text = "> 作成はまだ続いています！\nウィザードは、必ず1ページは作成する必要があります！"
        else:
            await save(self.bot, interaction.guild_id, self.setting)
            self.stop()
            await interaction.response.edit_message(
                content="> 作成ウィザード\n作成が完了しました！設定の確認や変更は、再度`/authsetting`コマンドで行えます。"
                if self.is_new else "変更が完了しました。", embed=None, view=None)
            return
        await interaction.response.send_message(text, ephemeral=True)


class BasicsModal(InputModal, title="基本の設定"):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        setting, guild = editor.setting, editor.owner.guild
        category = setting.category and guild.get_channel(setting.category)
        self.role = discord.ui.RoleSelect(
            required=True, default_values=[role for role in [guild.get_role(setting.role or 0)] if role])
        self.viewers = discord.ui.RoleSelect(
            required=False, min_values=0, max_values=MAX_VIEWERS,
            default_values=[role for role in map(guild.get_role, setting.viewers) if role][:MAX_VIEWERS])
        self.category = discord.ui.ChannelSelect(
            required=False, min_values=0, channel_types=[discord.ChannelType.category],
            default_values=[category] if category else [])
        self.emoji = discord.ui.TextInput(default=setting.next_emoji, max_length=100)
        self.add_item(discord.ui.Label(text="認証後に与える役職", component=self.role))
        self.add_item(discord.ui.Label(text="認証を閲覧できる役職", component=self.viewers))
        self.add_item(discord.ui.Label(
            text="チャンネルを作成するカテゴリー", description="選ばなければ、カテゴリーに所属しないチャンネルになります。",
            component=self.category))
        self.add_item(discord.ui.Label(
            text="次に進む絵文字", description="サーバーの絵文字は、IDでも書けます。", component=self.emoji))

    async def on_submit(self, interaction):
        setting = self.editor.setting
        setting.role = self.role.values[0].id
        setting.viewers = [role.id for role in self.viewers.values]
        setting.category = self.category.values[0].id if self.category.values else None
        emoji = find_emoji(interaction.client, self.emoji.value)
        setting.next_emoji = emoji or setting.next_emoji
        await self.editor.redraw(interaction)
        if emoji is None:
            await interaction.followup.send("その絵文字は使えないため、「次に進む絵文字」は変えていません。", ephemeral=True)


class PageModal(InputModal, title="ページの内容"):
    def __init__(self, editor, number):
        super().__init__()
        self.editor = editor
        self.number = number
        pages = editor.setting.pages
        self.text = discord.ui.TextInput(
            style=discord.TextStyle.paragraph, max_length=4000,
            default=pages[number]["text"] if number < len(pages) else None)
        self.add_item(discord.ui.Label(text="ページのテキスト", component=self.text))

    async def on_submit(self, interaction):
        pages = self.editor.setting.pages
        if self.number < len(pages):
            pages[self.number]["text"] = self.text.value
        else:
            pages.append({"reactions": [], "give_role": [], "text": self.text.value})
            self.editor.page = len(pages) - 1
        await self.editor.redraw(interaction)


class OptionModal(InputModal, title="選択肢を追加"):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.page = editor.current
        self.emoji = discord.ui.TextInput(max_length=100)
        self.role = discord.ui.RoleSelect(required=False, min_values=0)
        self.add_item(discord.ui.Label(
            text="絵文字", description="サーバーの絵文字は、IDでも書けます。", component=self.emoji))
        self.add_item(discord.ui.Label(
            text="選んだ人に付ける役職", description="付けない場合は、選ばずに送信してください。", component=self.role))

    async def on_submit(self, interaction):
        emoji = find_emoji(interaction.client, self.emoji.value)
        if emoji is None:
            await interaction.response.send_message("その絵文字は使えません。", ephemeral=True)
        elif emoji in self.page["reactions"]:
            await interaction.response.send_message("その絵文字は、もう選択肢にあります。", ephemeral=True)
        else:
            self.page["reactions"].append(emoji)
            self.page["give_role"].append(self.role.values[0].id if self.role.values else None)
            await self.editor.redraw(interaction)


def role_name(guild, role_id):
    role = guild.get_role(role_id)
    return role.name if role else NOT_FOUND


def viewer_names(guild, role_ids):
    return ut.cut("\n".join(role_name(guild, role_id) for role_id in role_ids), FIELD_LIMIT) or "なし"


def category_name(guild, channel_id):
    if not channel_id:
        return "カテゴリーに所属しない"
    channel = guild.get_channel(channel_id)
    return f"{channel.name}({channel.id})" if channel else NOT_FOUND


class m10s_auth_wiz(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(OptionButton, NextButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(OptionButton, NextButton)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if member.bot:
            return
        guild = member.guild
        setting = await load(self.bot, guild.id)
        if setting is None or not setting.is_used or not setting.pages:
            return
        overwrites = {
            member: discord.PermissionOverwrite(read_messages=True, send_messages=True),
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_messages=True),
        }
        for role in filter(None, map(guild.get_role, setting.viewers)):
            overwrites[role] = discord.PermissionOverwrite(read_messages=True)
        category = guild.get_channel(setting.category or 0)
        parent = category if isinstance(category, discord.CategoryChannel) else guild
        channel = await parent.create_text_channel(
            f"{CHANNEL_PREFIX}{member.name}", overwrites=overwrites, topic=str(member.id), position=0)
        await channel.send(**page_message(self.bot, setting, 0))

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        """認証を終えずに抜けた人のチャンネルを消す"""
        for channel in member.guild.text_channels:
            if channel.name.startswith(CHANNEL_PREFIX) and channel.topic == str(member.id):
                try:
                    await channel.delete()
                except discord.HTTPException:
                    self.bot.logger.warning("認証チャンネル%sを消せなかった", channel.id)

    @slash.command(name="authsetting", description="簡易メンバー認証を作成できます。")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_messages=True, manage_roles=True)
    @slash.guild_only()
    async def _setting(self, ctx):
        setting = await load(self.bot, ctx.guild.id)
        embed = discord.Embed(title="認証ウィザードの設定", description=GUIDE, color=self.bot.ec)
        embed.set_footer(text="create by mii-10")
        fields = {"利用状況": "使用しない"}
        if setting and setting.is_used:
            fields = {
                "利用状況": "使用する",
                "認証を閲覧できる役職": viewer_names(ctx.guild, setting.viewers),
                "作成されるカテゴリー": category_name(ctx.guild, setting.category),
                "次に進むリアクション": setting.next_emoji,
                "現在の認証の長さ": len(setting.pages),
                "与える役職": role_name(ctx.guild, setting.role),
            }
        for name, value in fields.items():
            embed.add_field(name=name, value=value, inline=False)
        view = PanelView(self, ctx.author, setting)
        view.message = await ctx.send(embed=embed, view=view)


async def setup(bot):
    await bot.add_cog(m10s_auth_wiz(bot))
