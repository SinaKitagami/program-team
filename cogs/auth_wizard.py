import asyncio
import contextlib
import copy
import json
from dataclasses import dataclass, field
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from core import slash, ui
from core import util as ut
from core.card import Card, plain
from core.errors import REQUEST_ERRORS, explain
from core.ui import find_emoji, reports_errors

DEFAULT_NEXT = "➡"
CLOSE_SECONDS = 10
CHANNEL_PREFIX = "sinaauth-"
MAX_OPTIONS = 20
MAX_PAGES = 25
MAX_VIEWERS = 25
PREVIEW_LIMIT = 100
TITLE = "サーバーユーザー認証"
NOT_FOUND = "見つかりません"
PAGE_LIMIT = 3800
DONE = f"### {TITLE}\nあなたの認証が完了しました！\n10秒後にこのチャンネルは削除されます。"
CANNOT_GIVE = "思惟奈ちゃんの権限が足りないか、役職が削除されているため、役職を付与できませんでした。サーバーの管理者に知らせてください。"
CHANGED_BY_OTHERS = (
    "この画面を開いた後に、ほかの人が設定を保存しました。まだ保存していません。\n"
    "この内容で上書きするときは、もう一度「保存する」を押してください。")
EXPIRED = "時間が過ぎたため、画面を閉じました。設定するときは、もう一度{}を使ってください。"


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


def page_view(bot, setting, number, chosen=()):
    """参加した人に見せるページ。chosenは選んだ選択肢の番号"""
    page = setting.pages[number]
    card = Card(TITLE, bot.ec)
    card.description = ut.cut(page["text"], PAGE_LIMIT)
    card.footer = f"{number + 1}/{len(setting.pages)}ページ"
    options = [
        OptionButton(number, index, find_emoji(bot, str(text)), index in chosen)
        for index, text in enumerate(page["reactions"][:MAX_OPTIONS])]
    card.rows += [ui.row(*options[start:start + 5]) for start in range(0, len(options), 5)]
    card.rows.append(ui.row(NextButton(number, setting.next_emoji)))
    view = ui.Layout(timeout=None)
    return view.add_item(card.container())


def chosen_options(message):
    """押されて色の変わっている選択肢の番号"""
    buttons = (button for item in message.components for row in getattr(item, "children", ())
               for button in getattr(row, "children", ()))
    return {
        int(button.custom_id.rsplit(":", 1)[1]) for button in buttons
        if (button.custom_id or "").startswith("auth:pick:") and button.style is discord.ButtonStyle.success}


async def find_page(interaction, number):
    """押した人が本人で、ページがまだあれば設定を返す。違えば案内する"""
    if interaction.channel.topic != str(interaction.user.id):
        await ui.tell(interaction, "認証を受ける本人だけが操作できます。")
        return None
    setting = await load(interaction.client, interaction.guild_id)
    if setting is None or number >= len(setting.pages):
        await ui.tell(interaction, "認証の設定が変わったため、続けられません。サーバーの管理者に知らせてください。")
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
                view=page_view(interaction.client, setting, self.page, chosen))


class NextButton(discord.ui.DynamicItem[discord.ui.Button], template=r"auth:next:(?P<page>\d+)"):
    def __init__(self, page, emoji=DEFAULT_NEXT):
        super().__init__(discord.ui.Button(
            emoji=emoji, label="次へ", custom_id=f"auth:next:{page}", style=discord.ButtonStyle.primary))
        self.page = page

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(int(match["page"]))

    @reports_errors
    async def callback(self, interaction: Any):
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
            await interaction.followup.send(view=ui.note(CANNOT_GIVE, color=ui.ERROR_COLOR))
        elif is_last:
            await interaction.edit_original_response(view=ui.note(DONE))
            await self._finish(interaction.channel)
        else:
            await interaction.edit_original_response(view=page_view(interaction.client, setting, self.page + 1))

    @staticmethod
    async def _give(member, roles):
        try:
            await member.add_roles(*roles)
        except REQUEST_ERRORS:
            return False
        return True

    @staticmethod
    async def _finish(channel):
        if channel.permissions_for(channel.guild.me).manage_channels:
            await asyncio.sleep(CLOSE_SECONDS)
            with contextlib.suppress(discord.NotFound):
                await channel.delete()


class AuthScreen(ui.DeletingScreen):
    """今の設定を見せ、下書きを編集する画面。「保存する」を押すまでDBに書かない"""

    def __init__(self, bot, owner, setting):
        super().__init__(owner)
        self.bot = bot
        self.is_new = setting is None
        self.saved = copy.deepcopy(setting)
        self.setting = setting or Setting()
        self.is_changed = False
        self.page = 0
        self.last_interaction = None

    async def interaction_check(self, interaction):
        if not await super().interaction_check(interaction):
            return False
        self.last_interaction = interaction
        return True

    async def on_timeout(self):
        text = EXPIRED.format(self.bot.mention_name("authsetting"))
        if self.last_interaction is None:
            await self._expire(ui.note(text))
            return
        with contextlib.suppress(*REQUEST_ERRORS):
            await self.last_interaction.edit_original_response(view=ui.note(text))

    @property
    def current(self):
        return self.setting.pages[self.page]

    @property
    def _status(self):
        if self.is_new:
            return "まだ作っていません。"
        text = "使用する" if self.setting.is_used else "使用しない"
        return f"{text}・**まだ保存していない変更があります**" if self.is_changed else text

    async def draw(self):
        setting, guild = self.setting, self.owner.guild
        pages = setting.pages
        self.page = max(0, min(self.page, len(pages) - 1))
        card = Card("🔐 認証ウィザード", self.bot.ec)
        card.description = "参加した人ごとにチャンネルを作り、ページを最後まで読んだ人に役職を付与します。"
        card.add_field("利用状況", self._status)
        card.add_field("付与する役職", role_name(guild, setting.role) if setting.role else "未設定")
        card.add_field("認証を見られる役職", viewer_names(guild, setting.viewers))
        card.add_field("チャンネルを作成するカテゴリー", category_name(guild, setting.category))
        card.add_field("次に進む絵文字", setting.next_emoji)
        if pages:
            options = [
                f"{emoji} {role_name(guild, role_id) if role_id else '(役職なし)'}"
                for emoji, role_id in zip(self.current["reactions"], self.current["give_role"], strict=False)]
            card.add_fold(f"{self.page + 1}ページ目の本文(全{len(pages)}ページ)", ut.cut(self.current["text"], 1000))
            card.add_fold(f"{self.page + 1}ページ目の選択肢({len(options)}個)", ut.cut("\n".join(options), 500))
            first = max(0, min(self.page - MAX_PAGES // 2, len(pages) - MAX_PAGES))
            card.rows.append(ui.row(ui.select(self._choose, "編集するページ", options=[
                discord.SelectOption(
                    label=f"{number + 1}ページ目", value=str(number), default=number == self.page,
                    description=ut.cut(" ".join(page["text"].split()), PREVIEW_LIMIT) or None)
                for number, page in enumerate(pages)][first:first + MAX_PAGES])))
            card.rows.append(self.delete_buttons("このページを削除") if self.is_deleting else ui.row(
                ui.button("このページを編集", self._rewrite),
                ui.button("選択肢を追加", self._ask_option, disabled=len(options) >= MAX_OPTIONS),
                ui.button("このページを削除", self._ask_delete, ui.Style.danger)))
            card.rows += ui.select_rows(self._remove_options, "取り除く選択肢を選ぶ", [
                discord.SelectOption(
                    label=self._option_label(number, role_id), value=str(number),
                    emoji=find_emoji(self.bot, str(emoji)))
                for number, (emoji, role_id) in enumerate(
                    zip(self.current["reactions"], self.current["give_role"], strict=False))][:ui.SELECT_LIMIT],
                is_multiple=True)
        buttons = [
            ui.button("基本の設定", self._ask_basics),
            ui.button("ページを追加", self._add_page, disabled=len(pages) >= MAX_PAGES)]
        if not self.is_new and not self.is_changed:
            buttons.append(ui.button("使用をやめる" if setting.is_used else "使用する", self._toggle))
        buttons.append(ui.button("保存する", self._store, ui.Style.primary, disabled=not self.is_changed))
        card.rows.append(ui.row(*buttons))
        return card.container()

    async def _change(self, interaction, notice=None):
        self.is_changed = True
        self.is_deleting = False
        await self.refresh(interaction, notice)

    async def _choose(self, interaction, values):
        self.page = int(values[0])
        self.is_deleting = False
        await self.refresh(interaction)

    async def _toggle(self, interaction):
        self.setting.is_used = not self.setting.is_used
        await self.bot.cursor.execute(
            "UPDATE welcome_auth SET uses = %s WHERE id = %s", (self.setting.is_used, interaction.guild_id))
        self.saved.is_used = self.setting.is_used
        await self.refresh(interaction)

    async def _ask_page(self, interaction, number, text=None):
        async def write(sent, text):
            if not ui.fits(text):
                await ui.ask_again(sent, f"テキストが{ui.TOO_LONG}", lambda pressed: self._ask_page(pressed, number, text))
                return
            pages = self.setting.pages
            if number < len(pages):
                pages[number]["text"] = text
            else:
                pages.append({"reactions": [], "give_role": [], "text": text})
                self.page = len(pages) - 1
            await self._change(sent)

        await interaction.response.send_modal(self.form(
            "ページの内容", write,
            text=ui.text_input("ページのテキスト", is_long=True, max_length=PAGE_LIMIT, default=text)))

    async def _rewrite(self, interaction):
        await self._ask_page(interaction, self.page, self.current["text"][:PAGE_LIMIT])

    async def _add_page(self, interaction):
        await self._ask_page(interaction, len(self.setting.pages))

    async def _delete(self, interaction):
        del self.setting.pages[self.page]
        await self._change(interaction)

    def _option_label(self, number, role_id):
        role = role_id and self.owner.guild.get_role(role_id)
        return ut.cut(f"{number + 1}. {role.name if role else NOT_FOUND if role_id else '役職なし'}", 100)

    async def _remove_options(self, interaction, values):
        page = self.current
        for name in ("reactions", "give_role"):
            page[name] = [found for number, found in enumerate(page[name]) if str(number) not in values]
        await self._change(interaction)

    async def _ask_option(self, interaction):
        await self._open_option(interaction, self.current)

    async def _open_option(self, interaction, page, written=None, chosen=()):
        async def retry(sent, problem, emoji, roles):
            await ui.ask_again(sent, problem, lambda pressed: self._open_option(pressed, page, emoji, roles))

        async def add(sent, emoji, roles):
            mark = find_emoji(self.bot, emoji)
            if mark is None:
                await retry(sent, "その絵文字は使えません。", emoji, roles)
            elif mark in page["reactions"]:
                await retry(sent, "その絵文字は、もう選択肢にあります。", emoji, roles)
            elif roles and not ut.can_give(sent.user, roles[0]):
                await retry(sent, ut.CANNOT_GIVE, emoji, roles)
            else:
                page["reactions"].append(mark)
                page["give_role"].append(roles[0].id if roles else None)
                await self._change(sent, ut.unassignable(roles))

        await interaction.response.send_modal(self.form(
            "選択肢を追加", add,
            emoji=ui.text_input(
                "絵文字", description="サーバーの絵文字は、IDでも入力できます", default=written, max_length=100),
            roles=ui.pick_input(
                "選んだ人に付与する役職", discord.ui.RoleSelect, description="付与しないときは、選ばずに送信してください",
                required=False, min_values=0, default_values=chosen)))

    async def _ask_basics(self, interaction):
        setting, guild = self.setting, self.owner.guild
        category = setting.category and guild.get_channel(setting.category)
        await interaction.response.send_modal(self.form(
            "基本の設定", self._set_basics,
            role=ui.pick_input(
                "認証後に付与する役職", discord.ui.RoleSelect,
                default_values=[role for role in [guild.get_role(setting.role or 0)] if role]),
            viewers=ui.pick_input(
                "認証を見られる役職", discord.ui.RoleSelect, required=False, min_values=0, max_values=MAX_VIEWERS,
                default_values=[role for role in map(guild.get_role, setting.viewers) if role][:MAX_VIEWERS]),
            category=ui.pick_input(
                "チャンネルを作成するカテゴリー", discord.ui.ChannelSelect,
                description="選ばないと、カテゴリーの外に作成します", required=False, min_values=0,
                channel_types=[discord.ChannelType.category], default_values=[category] if category else []),
            emoji=ui.text_input(
                "次に進む絵文字", description="サーバーの絵文字は、IDでも入力できます", default=setting.next_emoji,
                max_length=100)))

    async def _set_basics(self, interaction, role, viewers, category, emoji):
        setting, notices = self.setting, []
        if role[0].id == setting.role or ut.can_give(interaction.user, role[0]):
            setting.role = role[0].id
            notices.append(ut.unassignable(role))
        else:
            notices.append(f"「認証後に付与する役職」は変えていません。{ut.CANNOT_GIVE}")
        setting.viewers = [viewer.id for viewer in viewers]
        setting.category = category[0].id if category else None
        mark = find_emoji(self.bot, emoji)
        setting.next_emoji = mark or setting.next_emoji
        if mark is None:
            notices.append("その絵文字は使えないため、「次に進む絵文字」は変えていません。")
        await self._change(interaction, "\n".join(filter(None, notices)))

    async def _store(self, interaction):
        if not self.setting.role:
            await self.refresh(interaction, "先に「基本の設定」で、認証後に付与する役職を選んでください。")
        elif not self.setting.pages:
            await self.refresh(interaction, "ページは、1つ以上必要です。「ページを追加」で作ってください。")
        else:
            current = await load(self.bot, interaction.guild_id)
            if current != self.saved:
                self.saved = current
                await self.refresh(interaction, CHANGED_BY_OTHERS)
                return
            await save(self.bot, interaction.guild_id, self.setting)
            self.saved = await load(self.bot, interaction.guild_id)
            self.is_new = self.is_changed = False
            await self.refresh(interaction, "保存しました。")


def role_name(guild, role_id):
    role = guild.get_role(role_id)
    return role.mention if role else NOT_FOUND


def viewer_names(guild, role_ids):
    return " ".join(role_name(guild, role_id) for role_id in role_ids) or "なし"


def category_name(guild, channel_id):
    if not channel_id:
        return "カテゴリーなし"
    channel = guild.get_channel(channel_id)
    return plain(ut.channel_name(channel)) if channel else NOT_FOUND


class AuthWizard(commands.Cog):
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
        try:
            channel = await parent.create_text_channel(
                f"{CHANNEL_PREFIX}{member.name}", overwrites=overwrites, topic=str(member.id), position=0)
            await channel.send(view=page_view(self.bot, setting, 0))
        except REQUEST_ERRORS as error:
            self.bot.logger.warning("サーバー%sの認証を始められなかった", guild.id, exc_info=True)
            await self._tell_failure(member, error)

    async def _tell_failure(self, member, error):
        """サーバーログの送信先が決まっていれば、管理者に知らせる"""
        failure = explain(error)
        if log := self.bot.get_cog("GuildLog"):
            await log.log(member.guild, "認証を始められませんでした", {
                "メンバー": member.mention,
                "理由": failure.text if failure else (
                    f"設定に使えない内容があります。{self.bot.mention_name('authsetting')}を確認してください。({error.text})")})

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        """認証を終えずに抜けた人のチャンネルを消す"""
        for channel in member.guild.text_channels:
            if channel.name.startswith(CHANNEL_PREFIX) and channel.topic == str(member.id):
                try:
                    await channel.delete()
                except REQUEST_ERRORS:
                    self.bot.logger.warning("認証チャンネル%sを消せなかった", channel.id)

    @slash.command(name="authsetting", description="サーバーに参加した人への認証を作ったり、編集したりします。")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True, manage_messages=True, manage_roles=True)
    @slash.guild_only()
    async def _setting(self, ctx):
        setting = await load(self.bot, ctx.guild.id)
        screen = AuthScreen(self.bot, ctx.author, setting)
        screen.require_access(ctx)
        await screen.open(ctx, ephemeral=True)


async def setup(bot):
    await bot.add_cog(AuthWizard(bot))
