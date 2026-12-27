import asyncio

import aiomysql
import discord

from core import ids, ui
from core import util as ut
from core.card import Card, plain_name
from core.errors import REQUEST_ERRORS, explain
from core.global_chat import is_password

DEFAULT_NETWORK = "main"
MEMBERS_LIMIT = 1700
MEMBERS_PER_PAGE = 20
NEW_NAME_LIMIT = 96
GUIDE = (
    "- 接続すると、同じ接続先のチャンネルどうしで、ほかのサーバーとチャットできます。\n"
    "- ほかのサーバーの人の発言は、Botの投稿として届きます。\n"
    "- 接続する前に、下の利用規約を確認してください。")
LINKS = (
    ("利用規約", ids.GLOBAL_CHAT_TERMS),
    ("変更履歴", "https://sina-chan.com/legal/release-note"),
)


class GlobalChatScreen(ui.PagedScreen):
    """/global_chatの画面。このチャンネルをつないだり、切断したりする"""

    def __init__(self, ctx, protecting):
        """protectingは、以前の形のパスワードの置き換えが終わるのを待つもの"""
        super().__init__(ctx.author)
        self.require_access(ctx)
        self.bot = ctx.bot
        self.chat = ctx.bot.global_chat
        self.channel = ctx.channel
        self.protecting = protecting
        self.looked_up = None
        self.is_leaving = False

    async def _allow(self, interaction, name):
        return await self.allow(interaction, name, "global_chat")

    async def draw(self):
        connection = await self.chat.connection(self.channel.id)
        names = list(dict.fromkeys(filter(None, (connection and connection["connected_to"], self.looked_up))))
        members = {name: await self.chat.members(name) for name in names}
        self.set_pages(-(-max(map(len, members.values()), default=0) // MEMBERS_PER_PAGE))
        card = Card("🌐 グローバルチャット", self.bot.ec)
        card.add_fold("グローバルチャットについて", GUIDE)
        for label, url in LINKS:
            card.add_link(label, url)
        if connection:
            card.description = f"このチャンネルは、`{connection['connected_to']}`につながっています。"
        else:
            card.description = "このチャンネルは、まだつながっていません。"
        for name in names:
            await self._add_members(card, name, members[name])
        if buttons := self.turn_buttons():
            card.rows.append(ui.row(*buttons))
        look_up = ui.button("ほかの接続先を調べる", self._ask_name)
        if self.is_leaving:
            card.rows.append(ui.row(
                ui.button("このチャンネルを切断する", self._leave, ui.Style.danger), ui.button("キャンセル", self._stay)))
        elif connection:
            card.rows.append(ui.row(ui.button("切断する", self._ask_leave, ui.Style.danger), look_up))
        else:
            card.rows.append(ui.row(ui.button("接続する", self._ask_connect, ui.Style.primary), look_up))
        return card.container()

    async def _add_members(self, card, name, members):
        first = self.page * MEMBERS_PER_PAGE
        lines = [await self._describe(row["id"]) for row in members[first:first + MEMBERS_PER_PAGE]]
        card.add_fold(f"「{name}」につながっているチャンネル({len(members)}個)", ut.join_within(
            (f"{line}\n" for line in lines), MEMBERS_LIMIT, "など"))

    async def _describe(self, channel_id):
        try:
            channel = await self.bot.find_channel(channel_id)
        except REQUEST_ERRORS:
            return f"不明なサーバー(チャンネルID:{channel_id})"
        return f"{plain_name(channel.guild.name)} › {plain_name(channel.name)}"

    async def _ask_connect(self, interaction):
        if await self._allow(interaction, "connect"):
            await self._open_connect(interaction, DEFAULT_NETWORK)

    async def _open_connect(self, interaction, name):
        await interaction.response.send_modal(self.form(
            "グローバルチャットに接続する", self._connect,
            name=ui.text_input(
                "接続先の名前", description="同じ名前のチャンネルどうしがつながります。無い名前なら、新しく作ります",
                default=name, max_length=200),
            password=ui.text_input(
                "パスワード", description="パスワード付きの接続先に接続するときか、新しく作って鍵をかけるときだけ入力します",
                required=False, max_length=200)))

    async def _connect(self, interaction, name, password):
        await interaction.response.defer()
        problem = await self._problem()
        if problem:
            await self.refresh(interaction, problem)
            return
        network = await self.chat.network(name)
        problem = await self._network_problem(network, name, password)
        if problem:
            await ui.ask_again(interaction, problem, lambda pressed: self._open_connect(pressed, name))
            return
        try:
            if network is None:
                await self.chat.create(self.channel, name, password or None)
                notice = f"新しい接続先`{name}`を作って、接続しました。"
            elif await self.chat.connect(self.channel, network["name"]):
                notice = f"`{network['name']}`に接続しました。"
            else:
                notice = "このチャンネルは、もう接続されています。"
        except aiomysql.IntegrityError:
            notice = "ほぼ同時に別の操作があったため、接続を取りやめました。もう一度お試しください。"
        except REQUEST_ERRORS as error:
            failure = explain(error)
            notice = f"途中で失敗したため、元に戻しました。\n{failure.text if failure else f'理由:{getattr(error, "text", None) or error}'}"
        await self.refresh(interaction, notice)

    async def _problem(self):
        user = await self.bot.settings.ensure_user(self.owner)
        if user["gban"] == 1:
            return "あなたはグローバルチャットを使えないため、接続できません。"
        if isinstance(self.channel, discord.Thread):
            return "スレッドは接続できません。チャンネルで実行してください。"
        if await self.chat.connection(self.channel.id):
            return "このチャンネルは、もう接続されています。"
        return None

    async def _network_problem(self, network, name, password):
        if network is None:
            if len(name) > NEW_NAME_LIMIT:
                return f"新しい接続先の名前は、{NEW_NAME_LIMIT}文字までです。短くしてください。"
            if await self.chat.has_same_key(name):
                return "先頭の48文字が同じ接続先がすでにあります。別の名前にしてください。"
            return None
        if not network["pass"]:
            return None
        await self.protecting
        network = await self.chat.network(network["name"])
        if not password:
            return "この接続先には、パスワードが必要です。"
        key = self.owner.id, network["name"]
        if not self.chat.can_try(key):
            return "パスワードの間違いが続いたため、しばらく接続できません。10分ほどたってから、もう一度お試しください。"
        self.chat.count_failure(key)
        if await asyncio.to_thread(is_password, password, network["pass"]):
            self.chat.forget_failures(key)
            return None
        return "パスワードが違います。"

    async def _ask_leave(self, interaction):
        if await self._allow(interaction, "dconnect"):
            self.is_leaving = True
            await self.refresh(interaction)

    async def _stay(self, interaction):
        self.is_leaving = False
        await self.refresh(interaction)

    async def _leave(self, interaction):
        await interaction.response.defer()
        self.is_leaving = False
        connection = await self.chat.connection(self.channel.id)
        if connection:
            try:
                webhook = await self.bot.fetch_webhook(connection["wh_id"])
                await webhook.delete(
                    reason=f"思惟奈ちゃんグローバルチャット:{connection['connected_to']}からの切断が行われたため")
            except REQUEST_ERRORS:
                self.bot.logger.warning("切断したチャンネル%sのWebhookを消せなかった", self.channel.id)
            await self.chat.disconnect(self.channel.id)
        await self.refresh(interaction, "切断しました。ご利用ありがとうございました。")

    async def _ask_name(self, interaction):
        if await self._allow(interaction, "gchinfo"):
            await self._open_name(interaction, DEFAULT_NETWORK)

    async def _open_name(self, interaction, name):
        await interaction.response.send_modal(self.form(
            "接続先を調べる", self._look_up, name=ui.text_input("接続先の名前", default=name, max_length=200)))

    async def _look_up(self, interaction, name):
        await interaction.response.defer()
        self.looked_up = None
        network = await self.chat.network(name)
        if network is None:
            await ui.ask_again(
                interaction, "その名前の接続先はありません。", lambda pressed: self._open_name(pressed, name))
        elif network["pass"] and self.owner.id not in self.bot.team_sina and all(
                row["id"] != self.channel.id for row in await self.chat.members(name)):
            await self.refresh(
                interaction, "その接続先はパスワード付きのため、つながっているチャンネルでだけ確認できます。")
        else:
            self.looked_up = network["name"]
            await self.refresh(interaction)
