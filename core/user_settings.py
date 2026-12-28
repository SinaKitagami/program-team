import aiohttp
import discord

from core import level_card, ui
from core import util as ut
from core.card import Card, plain
from core.info_pages import code_list

NICK_LENGTHS = range(2, 29)


def color_text(color):
    return f"#{ut.valid_color(color):06x}"


class UserSettings(ui.Screen):
    """/settings meの画面。自分の設定を1枚にまとめる"""

    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.bot = ctx.bot
        self.guild = ctx.guild

    def guarded(self, run, *names):
        async def callback(interaction, *values, **inputs):
            if await self.allow(interaction, *names):
                await run(interaction, *values, **inputs)
        return callback

    async def update(self, interaction, notice="変更しました。", **values):
        await self.bot.settings.users.update(self.owner.id, **values)
        await self.refresh(interaction, notice)

    async def draw(self):
        row = await self.bot.settings.ensure_user(self.owner)
        activity = self.bot.get_cog("ActivityRoles")
        levels = self.bot.get_cog("Levels")
        card = Card("🙋 あなたの設定", self.bot.ec)
        card.description = "ほかの人には見えていません。選ぶと、すぐに反映されます。"
        card.add_field("グローバルチャットの表示名", plain(row["gnick"] or ""))
        card.add_field("グローバルチャットの色", color_text(row["gcolor"]))
        if features := self.bot.features_of(self.owner.id):
            card.add_fold("あなたに設定されている機能(features)", code_list(features))

        card.rows += [
            ui.small("レベルカードのデザイン"),
            ui.row(ui.select(self.guarded(self._set_card, "card_edit", "level"), "デザインを選ぶ", options=[
                discord.SelectOption(
                    label=label, value=str(number),
                    default=level_card.CARDS[number] == level_card.known(row["levcard"]))
                for number, label in level_card.LABELS.items()]))]

        switches = [self._switch(
            "オンライン状態をほかの人に見せる", bool(row["online_agreed"]), self._toggle_online, "onlinenotif")]
        if activity:
            switches.append(self._switch(
                "プレイ中などの役職を受け取る", self.owner.id in activity.optin_users, self._toggle_activity,
                "activity_role_setting"))
        if levels and self.guild:
            switches.append(self._switch(
                "このサーバーでレベルを数える", await levels.is_counted(self.guild.id, self.owner.id), self._toggle_level,
                "toggle_level_count", "level"))
        card.rows += [ui.small("押すと、オンとオフが切り替わります"), *(ui.row(switch) for switch in switches), ui.row(
            ui.button(
                "グローバルチャットの名前と色を変える", self.guarded(self._ask_look, "edit_nick", "edit_color", "global_chat"),
                ui.Style.primary),
            ui.button("連携した役職の情報を更新する", self.guarded(self._sync, "sync_metadata")))]
        return card.container()

    def _switch(self, label, is_on, run, *names):
        return ui.button(
            f"{label}:{'オン' if is_on else 'オフ'}", self.guarded(run, *names),
            ui.Style.success if is_on else ui.Style.secondary)

    async def _set_card(self, interaction, values):
        await self.update(interaction, levcard=level_card.CARDS[int(values[0])])

    async def _toggle_online(self, interaction):
        row = await self.bot.settings.users.get(self.owner.id)
        await self.update(interaction, online_agreed=int(not row["online_agreed"]))

    async def _toggle_activity(self, interaction):
        cog = self.bot.get_cog("ActivityRoles")
        await cog.set_optin(self.owner.id, self.owner.id not in cog.optin_users)
        await self.refresh(interaction, "変更しました。")

    async def _toggle_level(self, interaction):
        await self.bot.get_cog("Levels").toggle_count(self.guild.id, self.owner.id)
        await self.refresh(interaction, "変更しました。")

    async def _ask_look(self, interaction):
        row = await self.bot.settings.users.get(self.owner.id)
        await self._open_look(interaction, row["gnick"], ut.valid_color(row["gcolor"]))

    async def _open_look(self, interaction, nick, color):
        await interaction.response.send_modal(ui.Form(
            "グローバルチャットの名前と色", self.guarded(self._set_look, "edit_nick", "edit_color", "global_chat"),
            nick=ui.text_input("表示名", description="2文字以上28文字以下", default=nick, max_length=100),
            color=ui.pick_input(
                "色", ui.ColorPicker, description="返信・署名・スタンプのあるメッセージに付きます", default=color)))

    async def _set_look(self, interaction, nick, color):
        problem = None
        if len(nick) not in NICK_LENGTHS:
            problem = "表示名は、2文字以上28文字以下にしてください。"
        elif ut.INVITE_REGEX.search(nick):
            problem = "表示名に、招待リンクは使えません。"
        if problem:
            await ui.ask_again(
                interaction, problem,
                lambda pressed: self._open_look(pressed, nick, color))
            return
        await self.update(interaction, gnick=nick, gcolor=color)

    async def _sync(self, interaction):
        await interaction.response.defer()
        row = await self.bot.cursor.fetchone("SELECT oauth_ref_token FROM users WHERE id = %s", (self.owner.id,))
        if not row["oauth_ref_token"]:
            text = "まだアプリの連携が行われていません。サーバーのメニューの「連携ロール」から、思惟奈ちゃんの連携が使われている役職を選んで連携してください。"
        else:
            try:
                await self.bot.update_connect_metadata(self.owner.id, row["oauth_ref_token"], True)
                text = "連携した役職の情報を更新しました。"
            except (aiohttp.ClientResponseError, KeyError) as error:
                if getattr(error, "status", 400) >= 500:
                    raise
                text = "更新できませんでした。一度連携を外して、もう一度連携してください。"
        await self.refresh(interaction, text)
