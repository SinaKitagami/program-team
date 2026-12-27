import re
from typing import Any

import discord

from core import ids, ui
from core import util as ut
from core.card import Card, plain
from core.server_settings.base import MESSAGE_LIMIT, Section

MAX_COMMANDS = 100
EMOJIS_PER_PAGE = 25
COMMAND_KINDS = (
    ("one", "決まった返信", "いつも同じ内容を返します"),
    ("random", "ランダム", "入力した中から1つを選んで返します"),
    ("role", "役職", "使った人に役職を付与します。もう一度使うと外れます"),
)
KIND_NAMES = {value: label for value, label, _description in COMMAND_KINDS}


def can_manage_commands(channel, user):
    permissions = channel.permissions_for(user)
    return (permissions.manage_guild and permissions.manage_roles) or user.id == ids.CREATOR


def fill_emojis(text, emojis):
    """{0}を絵文字の一覧に、{0[番号]}をその絵文字に置き換える。ほかの波括弧はそのまま残す"""
    def replace(match):
        index = match[1]
        if index is None:
            return str(emojis)
        return emojis[int(index)] if int(index) < len(emojis) else match[0]
    return re.sub(r"\{0(?:\[(\d+)\])?\}", replace, text)


class CustomCommands(Section):
    label = "独自コマンド"
    description = "このサーバーだけの、返事をするコマンド"
    names = ("servercmd", "settings")
    is_for_admin = False

    def __init__(self, screen):
        super().__init__(screen)
        self.chosen: Any = None
        self.is_deleting = False

    @property
    def emojis(self):
        return [str(emoji) for emoji in self.guild.emojis]

    async def draw(self):
        saved = (await self.settings())["commands"]
        card = Card("💬 独自コマンド", self.bot.ec)
        command = saved.get(self.chosen)
        card.description = (
            f"{len(saved)}件あります。{self.bot.mention_name('server_command')}で使えます。" if saved else "まだありません。「追加する」で作れます。")
        if command:
            card.add_field("名前", plain(self.chosen))
            card.add_field("種類", KIND_NAMES.get(command["mode"], command["mode"]))
            card.add_field("説明", command.get("guide"))
            card.add_field("作った人", await self._author(command.get("createdBy")))
            card.add_field("返信内容", self._reply_text(command))
        if self.emojis:
            self.screen.set_pages(-(-len(self.emojis) // EMOJIS_PER_PAGE))
            first = self.screen.page * EMOJIS_PER_PAGE
            shown = list(enumerate(self.emojis))[first:first + EMOJIS_PER_PAGE]
            card.add_fold(
                f"返信に使えるサーバー絵文字の番号({shown[0][0]}〜{shown[-1][0]})",
                "返信内容に`{0[番号]}`と入力すると、絵文字になります。\n" + " ".join(f"{index}:{emoji}" for index, emoji in shown))
        card.rows += ui.select_rows(self._guarded(self._choose), "コマンドを選ぶ", [
            discord.SelectOption(
                label=ut.cut(name, 100).strip() or "(名前なし)", value=str(number),
                description=ut.cut((found.get("guide") or "").strip(), 100) or None,
                default=name == self.chosen) for number, (name, found) in enumerate(saved.items())][:MAX_COMMANDS])
        can_change = command and can_manage_commands(self.screen.ctx.channel, self.screen.owner)
        if can_change and self.is_deleting:
            card.rows.append(ui.row(
                ui.button("このコマンドを削除", self._guarded(self._delete), ui.Style.danger),
                ui.button("キャンセル", self._guarded(self._keep))))
            return card.container()
        buttons: list[discord.ui.Item] = [ui.button("追加する", self._guarded(self._ask_new), ui.Style.primary)]
        if can_change:
            buttons.append(ui.button("変更する", self._guarded(self._ask_change)))
            buttons.append(ui.More(ui.MenuAction("削除する", self._guarded(self._ask_delete), is_risky=True)))
        card.rows.append(ui.row(*buttons))
        return card.container()

    def _guarded(self, run):
        return self.guarded(run, "servercmd", lambda _interaction: True)

    async def _author(self, author):
        return plain(str(await self.bot.find_user(author) or "(不明)")) if isinstance(author, int) else author or "(不明)"

    def _reply_text(self, command):
        if command["mode"] == "role":
            return f"<@&{command['rep']}>を付与・解除する"
        return "\n".join(command["rep"]) if command["mode"] == "random" else command["rep"]

    async def _choose(self, interaction, values):
        names = list((await self.settings())["commands"])
        self.chosen = names[int(values[0])] if int(values[0]) < len(names) else None
        self.is_deleting = False
        await self.screen.refresh(interaction)

    async def _ask_new(self, interaction):
        await interaction.response.send_modal(self._form(interaction, None, {}))

    async def _ask_change(self, interaction):
        command = (await self.settings())["commands"].get(self.chosen)
        if command is None:
            await self.screen.refresh(interaction, "そのコマンドは、もう削除されています。")
            return
        is_role = command["mode"] == "role"
        reply = command["rep"]
        if command["mode"] == "random":
            reply = "\n".join(text.replace("\n", "\\n") for text in reply)
        if not is_role and len(reply) > ui.INPUT_LIMIT:
            await ui.tell(interaction, (
                f"返信内容が{ui.INPUT_LIMIT}文字を超えているため、入力画面では変更できません。"
                "削除してから、短くして追加し直してください。"))
            return
        await interaction.response.send_modal(self._form(interaction, self.chosen, {
            "kind": command["mode"], "guide": command.get("guide"), "reply": None if is_role else reply,
            "role": [role] if is_role and (role := self.guild.get_role(command["rep"])) else []}))

    def _form(self, interaction, name, written):
        """nameは変更するコマンドの名前。新しく作るときはNone"""
        can_use_role = can_manage_commands(interaction.channel, interaction.user)
        inputs = {}
        if name is None:
            inputs["name"] = ui.text_input("名前", default=written.get("name"), max_length=100)
        inputs["kind"] = ui.pick_input("種類", discord.ui.RadioGroup, options=[
            discord.RadioGroupOption(
                label=label, value=value, description=description, default=value == written.get("kind", "one"))
            for value, label, description in COMMAND_KINDS if value != "role" or can_use_role])
        inputs["guide"] = ui.text_input("コマンドの説明", default=written.get("guide"), max_length=1000)
        inputs["reply"] = ui.text_input(
            "返信内容", description="ランダムは1行に1つ入力します。返信の中で改行するときは\\nと入力します",
            default=written.get("reply"), required=False, max_length=4000, is_long=True)
        if can_use_role:
            inputs["role"] = ui.pick_input(
                "付与する役職", discord.ui.RoleSelect, description="種類が役職のときだけ選びます", required=False,
                default_values=written.get("role", []))

        async def submit(interaction, role=(), **values):
            values.setdefault("name", name)
            await self._save(interaction, name, role=role, **values)
        return ui.Form("独自コマンドの変更" if name else "独自コマンドの追加", self._guarded(submit), **inputs)

    async def _save(self, interaction, old_name, name, kind, guide, reply, role):
        saved_reply = role[0].id if kind == "role" and role else self._replies(kind, reply)
        problem = self._problem(interaction.user, kind, saved_reply, role)
        if role and kind != "role":
            problem = "役職を付与するには、種類で「役職」を選んでください。文章を返すときは、役職の欄を空にしてください。"
        current = (await self.settings())["commands"]
        if old_name is None and name in current:
            problem = f"`{name}`は、もうあります。別の名前にするか、一覧から選んで変更してください。"
        elif name not in current and len(current) >= MAX_COMMANDS:
            problem = f"独自コマンドは、1つのサーバーに{MAX_COMMANDS}件までです。使わないものを削除してから、もう一度送ってください。"
        if problem:
            written = {"name": name, "kind": kind, "guide": guide, "reply": reply, "role": role}
            await ui.ask_again(interaction, problem, lambda pressed: pressed.response.send_modal(
                self._form(pressed, old_name, written)))
            return
        is_manager = can_manage_commands(interaction.channel, interaction.user)
        async with self.edit("commands") as saved:
            is_allowed = is_manager or (kind != "role" and name not in saved)
            is_full = name not in saved and len(saved) >= MAX_COMMANDS
            if is_allowed and not is_full:
                saved[name] = {"mode": kind, "rep": saved_reply, "createdBy": interaction.user.id, "guide": guide}
        if not is_allowed:
            text = "「サーバー管理」と「ロールの管理」の権限が必要です。"
        elif is_full:
            text = f"独自コマンドは、1つのサーバーに{MAX_COMMANDS}件までです。"
        else:
            self.chosen, self.is_deleting = name, False
            text = f"`{name}`を登録しました。\n{ut.unassignable(role if kind == 'role' else ())}".strip()
        await self.done(interaction, text)

    def _replies(self, kind, reply):
        text = ut.plain_mentions(reply, self.guild)
        if kind == "random":
            return [
                fill_emojis(line.replace("\\n", "\n"), self.emojis) for line in text.splitlines() if line.strip()]
        return fill_emojis(text, self.emojis)

    @staticmethod
    def _problem(member, kind, reply, role):
        if kind == "role" and role:
            return None if ut.can_give(member, role[0]) else ut.CANNOT_GIVE
        if kind == "role":
            return "役職を選んでください。"
        texts = reply if kind == "random" else [reply]
        if not any(texts):
            return "返信内容を入力してください。"
        if any(len(text) > MESSAGE_LIMIT for text in texts):
            return f"返信内容は、1つにつき{MESSAGE_LIMIT}文字までです。"
        return None

    async def _ask_delete(self, interaction):
        self.is_deleting = True
        await self.screen.refresh(interaction)

    async def _keep(self, interaction):
        self.is_deleting = False
        await self.screen.refresh(interaction)

    async def _delete(self, interaction):
        if not can_manage_commands(interaction.channel, interaction.user):
            await ui.tell(interaction, "「サーバー管理」と「ロールの管理」の権限が必要です。")
            return
        async with self.edit("commands") as saved:
            saved.pop(self.chosen, None)
        name, self.chosen, self.is_deleting = self.chosen, None, False
        await self.done(interaction, f"`{name}`を削除しました。")
