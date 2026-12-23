import asyncio
import re

import discord
from discord import ChannelType

import m10s_util as ut
from core import ui
from core.card import Card, plain

MESSAGE_LIMIT = 2000
MAX_COMMANDS = 100
EMOJIS_LIMIT = 1500
LANGUAGES = {"ja": "日本語", "en": "English"}
NOT_ALLOWED = "この設定を変えるには、管理者の権限が必要です。"
FEATURES = (
    ("clevel", "レベルのカウント"), ("shash", "ハッシュタグ"), ("scom", "独自コマンド"),
    ("disable_profile_msg", "プロフィール作成のリアクション"))
FEATURE_LOCKS = {lock for lock, _label in FEATURES}
NEWS_CHANNEL = 667351221106901042
TOPIC_CHANNEL = 677862542298710037
TEXT_CHANNELS = [ChannelType.text, ChannelType.news]
TALK_CHANNELS = [*TEXT_CHANNELS, ChannelType.voice, ChannelType.public_thread]
COMMAND_KINDS = (
    ("one", "決まった返信", "いつも同じ内容を返す"),
    ("random", "ランダム", "書いた中から1つを選んで返す"),
    ("role", "役職", "使った人に役職を付け外しする"),
)
KIND_NAMES = {value: label for value, label, _description in COMMAND_KINDS}
ACTIVITY_TYPES = {
    0: "プレイ中", 1: "配信中", 2: "再生中", 3: "視聴中", 5: "競争中", 4: "カスタムステータス", -1: "不明"}
MESSAGE_KINDS = {"welcome": "参加したとき", "cu": "退出したとき"}
MESSAGE_TARGETS = {"sysch": "システムメッセージのチャンネル", "dm": "本人へのDM"}
LOCK_GROUPS = (
    ("音楽", ("music",)),
    ("ゲームとレベル", ("fortune", "game", "level", "level_manage", "mee6_levels")),
    ("情報と検索", ("information", "search")),
    ("設定", ("settings", "rolepanel", "authsetting", "delmsgs", "create_role_emoji", "shortcut")),
    ("そのほか", None),
)


def is_admin(interaction):
    return interaction.user.guild_permissions.administrator


def is_admin_or_creator(interaction):
    return is_admin(interaction) or interaction.user.id == ut.CREATOR_ID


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


def channel_select(callback, channel, types, *, can_clear=True):
    return ui.row(ui.select(
        callback, "チャンネルを選ぶ", discord.ui.ChannelSelect, channel_types=types, min_values=0 if can_clear else 1,
        default_values=[channel] if channel else []))


class Section:
    """/settings serverの1ページ。画面の部品には、権限と/comlockを確かめるguardedを通した関数を付ける"""
    label = ""
    description = ""
    names = ()
    is_for_admin = True

    def __init__(self, screen):
        self.screen = screen
        self.bot = screen.bot
        self.guild = screen.guild
        self.guilds = screen.bot.settings.guilds

    async def draw(self):
        raise NotImplementedError

    async def settings(self):
        return await self.guilds.get(self.guild.id)

    def edit(self, column):
        return self.guilds.edit(self.guild.id, column)

    def guarded(self, run, name, can_use=is_admin):
        async def callback(interaction, *values, **inputs):
            if not can_use(interaction):
                await ui.tell(interaction, NOT_ALLOWED)
            elif await self.screen.allow(interaction, name):
                await run(interaction, *values, **inputs)
        return callback

    async def done(self, interaction, text="変更しました。"):
        await self.screen.refresh(interaction, text)


class Basics(Section):
    label = "基本"
    description = "言語、ログやレベルアップ通知の送信先、機能の有効化"
    names = ("settings",)

    async def draw(self):
        row = await self.settings()
        log = self.guild.get_channel_or_thread(int(row["sendlog"] or 0))
        level = self.guild.get_channel_or_thread(int(row["levelupsendto"] or 0))
        card = Card("⚙️ サーバーの設定", self.bot.ec)
        card.description = "選ぶと、すぐに反映されます。"
        locales = self.bot.translate_handler.supported_locales
        card.rows += [
            ui.small("言語"),
            ui.row(ui.select(self.guarded(self._set_language, "guildlang"), "言語を選ぶ", options=[
                discord.SelectOption(label=LANGUAGES.get(lang, lang), value=lang, default=lang == row["lang"])
                for lang in locales])),
            ui.small("サーバーログの送信先(選択を外すと、送りません)"),
            channel_select(
                self.guarded(self._set_log, "sendlogto", is_admin_or_creator), log, [ChannelType.text, ChannelType.news]),
            ui.small("レベルアップ通知の送信先(選択を外すと、発言したチャンネルに送ります)"),
            channel_select(self.guarded(self._set_level_channel, "levelupsendto"), level, TEXT_CHANNELS),
            ui.small("機能(押すと、有効と無効が切り替わります)"),
            ui.row(*(self._switch(lock, label, lock not in row["lockcom"]) for lock, label in FEATURES)),
        ]
        return card.container()

    def _switch(self, lock, label, is_on):
        async def toggle(interaction):
            async with self.edit("lockcom") as locks:
                if lock in locks:
                    locks.remove(lock)
                else:
                    locks.append(lock)
                enabled = lock not in locks
            await self.done(interaction, f"「{label}」を{'有効' if enabled else '無効'}にしました。")
        return ui.button(
            f"{label}:{'有効' if is_on else '無効'}", self.guarded(toggle, "toggle_features"),
            ui.Style.success if is_on else ui.Style.secondary)

    async def _set_language(self, interaction, values):
        await self.guilds.update(self.guild.id, lang=values[0])
        await self.done(interaction)

    async def _set_level_channel(self, interaction, channels):
        await self.guilds.update(self.guild.id, levelupsendto=channels[0].id if channels else 0)
        await self.done(interaction)

    async def _set_log(self, interaction, channels):
        await interaction.response.defer()
        await self.guilds.update(self.guild.id, sendlog=channels[0].id if channels else None)
        if not channels:
            await self.done(interaction, "サーバーログの送信をやめました。")
        elif await self._send_test_log():
            await self.done(interaction, "変更しました。ニックネーム変更の通知が送られているか確認してください。")
        else:
            await self.done(
                interaction, "変更しました。私に自分のニックネームを変える権限がないため、確認用の通知は送っていません。")

    async def _send_test_log(self):
        me = self.guild.me
        nick = me.nick
        try:
            await me.edit(nick="ニックネーム変更テスト")
            await asyncio.sleep(1)
            await me.edit(nick=nick)
        except discord.Forbidden:
            return False
        await asyncio.sleep(1)
        return True


class ActionMessages(Section):
    label = "参加と退出のメッセージ"
    description = "メンバーが参加、退出したときに送る文章"
    names = ("set_action_msg", "settings")
    is_for_admin = False

    async def draw(self):
        saved = (await self.settings())["jltasks"]
        card = Card("👋 参加と退出のメッセージ", self.bot.ec)
        for when, label in MESSAGE_KINDS.items():
            task = saved.get(when) or {}
            if task.get("content"):
                card.add_field(f"{label}({MESSAGE_TARGETS.get(task.get('sendto'), '不明')})", f"\n{task['content']}")
            else:
                card.add_field(label, "送りません")
        if is_admin_or_creator(self.screen.ctx.interaction):
            card.rows.append(ui.row(*(
                ui.button(f"「{label}」を変える", self._guarded(self._opener(when)))
                for when, label in MESSAGE_KINDS.items())))
        return card.container()

    def _guarded(self, run):
        return self.guarded(run, "set_action_msg", lambda interaction: interaction.user.id == ut.CREATOR_ID or (
            interaction.channel.permissions_for(interaction.user).administrator))

    def _opener(self, when):
        async def ask(interaction):
            task = (await self.settings())["jltasks"].get(when) or {}
            sendto = task.get("sendto") or "sysch"

            async def save(interaction, content, sendto):
                async with self.edit("jltasks") as saved:
                    saved[when] = {"content": content or None, "sendto": sendto}
                await self.done(interaction)
            await interaction.response.send_modal(ui.Form(
                f"{MESSAGE_KINDS[when]}のメッセージ", self._guarded(save),
                content=ui.text_input(
                    "文章", description="{}と書いたところが、その人の名前になります。空にすると送りません。", is_long=True,
                    required=False, default=task.get("content"), max_length=MESSAGE_LIMIT),
                sendto=ui.pick_input("送信先", discord.ui.RadioGroup, options=[
                    discord.RadioGroupOption(label=label, value=value, default=value == sendto)
                    for value, label in MESSAGE_TARGETS.items()])))
        return ask


class CustomCommands(Section):
    label = "独自コマンド"
    description = "このサーバーだけの、返事をするコマンド"
    names = ("servercmd", "settings")
    is_for_admin = False

    def __init__(self, screen):
        super().__init__(screen)
        self.chosen = None

    @property
    def emojis(self):
        return [str(emoji) for emoji in self.guild.emojis]

    async def draw(self):
        saved = (await self.settings())["commands"]
        card = Card("💬 独自コマンド", self.bot.ec)
        command = saved.get(self.chosen)
        card.description = (
            f"{len(saved)}件あります。`/server_command`で使えます。" if saved else "まだありません。「追加する」で作れます。")
        if command:
            card.add_field("名前", plain(self.chosen))
            card.add_field("種類", KIND_NAMES.get(command["mode"], command["mode"]))
            card.add_field("説明", command["guide"])
            card.add_field("作った人", await self._author(command["createdBy"]))
            card.add_field("返信内容", self._reply_text(command))
        if self.emojis:
            card.add_fold("返信に使えるサーバー絵文字の番号", "返信内容に`{0[番号]}`と書くと、絵文字になります。\n" + ut.join_within(
                (f"{index}:{emoji} " for index, emoji in enumerate(self.emojis)), EMOJIS_LIMIT, "など"))
        card.rows += ui.select_rows(self._guarded(self._choose), "コマンドを選ぶ", [
            discord.SelectOption(
                label=ut.cut(name, 100), value=str(number), description=ut.cut(str(found["guide"]), 100) or None,
                default=name == self.chosen) for number, (name, found) in enumerate(saved.items())][:MAX_COMMANDS])
        buttons = [ui.button("追加する", self._guarded(self._ask_new), ui.Style.primary)]
        if command and can_manage_commands(self.screen.ctx.channel, self.screen.owner):
            buttons.append(ui.button("変更する", self._guarded(self._ask_change)))
            buttons.append(ui.More(ui.MenuAction("削除する", self._guarded(self._delete), is_risky=True)))
        card.rows.append(ui.row(*buttons))
        return card.container()

    def _guarded(self, run):
        return self.guarded(run, "servercmd", lambda _interaction: True)

    async def _author(self, author):
        return plain(str(await self.bot.find_user(author) or "(不明)")) if isinstance(author, int) else str(author)

    def _reply_text(self, command):
        if command["mode"] == "role":
            return f"<@&{command['rep']}>を付け外しする"
        return "\n".join(command["rep"]) if command["mode"] == "random" else command["rep"]

    async def _choose(self, interaction, values):
        names = list((await self.settings())["commands"])
        self.chosen = names[int(values[0])] if int(values[0]) < len(names) else None
        await self.screen.refresh(interaction)

    async def _ask_new(self, interaction):
        await interaction.response.send_modal(self._form(interaction, None, {}))

    async def _ask_change(self, interaction):
        command = (await self.settings())["commands"].get(self.chosen)
        if command is None:
            await self.screen.refresh(interaction, "そのコマンドは、もう消されています。")
            return
        is_role = command["mode"] == "role"
        reply = command["rep"]
        if command["mode"] == "random":
            reply = "\n".join(text.replace("\n", "\\n") for text in reply)
        await interaction.response.send_modal(self._form(interaction, self.chosen, {
            "kind": command["mode"], "guide": command["guide"], "reply": None if is_role else reply,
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
            "返信内容", description="ランダムは1行に1つ書く。返信の中で改行するときは\\nと書く",
            default=written.get("reply"), required=False, max_length=4000, is_long=True)
        if can_use_role:
            inputs["role"] = ui.pick_input(
                "付け外しする役職", discord.ui.RoleSelect, description="種類が役職のときだけ選ぶ", required=False,
                default_values=written.get("role", []))

        async def submit(interaction, role=(), **values):
            values.setdefault("name", name)
            await self._save(interaction, name, role=role, **values)
        return ui.Form("独自コマンドの変更" if name else "独自コマンドの追加", self._guarded(submit), **inputs)

    async def _save(self, interaction, old_name, name, kind, guide, reply, role):
        saved_reply = role[0].id if kind == "role" and role else self._replies(kind, reply)
        problem = self._problem(interaction.user, kind, saved_reply, role)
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
            text = await self.bot._(interaction.user, "need-manage")
        elif is_full:
            text = f"独自コマンドは、1つのサーバーに{MAX_COMMANDS}件までです。"
        else:
            self.chosen = name
            text = f"`{name}`を登録しました。"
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
            return "返信内容を書いてください。"
        if any(len(text) > MESSAGE_LIMIT for text in texts):
            return f"返信内容は、1つにつき{MESSAGE_LIMIT}文字までです。"
        return None

    async def _delete(self, interaction):
        if not can_manage_commands(interaction.channel, interaction.user):
            await ui.tell(interaction, await self.bot._(interaction.user, "need-manage"))
            return
        async with self.edit("commands") as saved:
            saved.pop(self.chosen, None)
        name, self.chosen = self.chosen, None
        await self.done(interaction, f"`{name}`を削除しました。")


class CommandLocks(Section):
    label = "コマンドの制限"
    description = "メンバーに使わせないコマンド"
    names = ("comlock",)
    is_for_admin = False

    async def _locks(self):
        return [name for name in (await self.settings())["lockcom"] if name not in FEATURE_LOCKS]

    async def draw(self):
        locks = await self._locks()
        card = Card("🔒 コマンドの制限", self.bot.ec)
        card.description = "選んだコマンドを、管理者以外が使えないようにします。"
        card.add_field("制限しているコマンド", ut.join_within(
            (f"`{name}` " for name in locks), 1000, "など") or None)
        if is_admin_or_creator(self.screen.ctx.interaction):
            card.rows += ui.select_rows(self._guarded(self._remove), "制限を解除する", [
                discord.SelectOption(label=ut.cut(name, 100), value=ut.cut(name, 100))
                for name in dict.fromkeys(locks)][:MAX_COMMANDS], is_multiple=True)
            card.rows.append(ui.row(ui.button("制限を足す", self._guarded(self._ask), ui.Style.primary)))
        return card.container()

    def _guarded(self, run):
        return self.guarded(run, "comlock", is_admin_or_creator)

    def _options(self, roots, names):
        """そのコマンドの下で、制限できる名前。グループの名前を選ぶと、中のコマンドを全部止める"""
        found = {}
        for command in self.bot.tree.walk_commands():
            root = (command.root_parent or command).name
            is_here = root in roots if roots else root not in names
            if is_here and root != "manage":
                found.setdefault(command.name, command.qualified_name)
        return [discord.SelectOption(label=f"/{path}", value=name) for name, path in sorted(
            found.items(), key=lambda item: item[1])][:ui.SELECT_LIMIT]

    async def _ask(self, interaction):
        names = {name for _label, roots in LOCK_GROUPS for name in roots or ()}
        groups = [(label, self._options(roots, names)) for label, roots in LOCK_GROUPS]
        await interaction.response.send_modal(ui.Form("制限するコマンド", self._guarded(self._add), **{
            f"group{number}": ui.pick_input(
                label, discord.ui.Select, required=False, min_values=0, max_values=len(options), options=options)
            for number, (label, options) in enumerate(groups) if options}))

    async def _add(self, interaction, **groups):
        chosen = [name for names in groups.values() for name in names]
        async with self.edit("lockcom") as locks:
            locks += [name for name in dict.fromkeys(chosen) if name not in locks]
        await self.done(interaction)

    async def _remove(self, interaction, values):
        async with self.edit("lockcom") as locks:
            locks[:] = [name for name in locks if ut.cut(name, 100) not in values]
        await self.done(interaction)


class Hashtags(Section):
    label = "ハッシュタグ"
    description = "メンションされた投稿を集めるチャンネル"
    names = ("hashtag",)

    async def draw(self):
        channels = (await self.settings())["hash"]
        card = Card("#️⃣ ハッシュタグ", self.bot.ec)
        card.description = "ここで選んだチャンネルをメンションした投稿が、そのチャンネルに転送されます。"
        card.add_field("使っているチャンネル", ut.join_within((f"<#{found}> " for found in channels), 1000, "など") or None)
        card.rows += [
            ui.small("選ぶと、使うかどうかが切り替わります"),
            channel_select(self.guarded(self._toggle, "hashtag"), None, TALK_CHANNELS, can_clear=False)]
        return card.container()

    async def _toggle(self, interaction, values):
        channel_id = values[0].id
        async with self.edit("hash") as channels:
            is_used = channel_id in channels
            if is_used:
                channels.remove(channel_id)
            else:
                channels.append(channel_id)
        await self.done(interaction, f"<#{channel_id}>を{'使わないように' if is_used else 'ハッシュタグとして使うように'}しました。")


class ActivityRoles(Section):
    label = "プレイ中などの役職"
    description = "ゲームのプレイ中や配信中に付ける役職"
    names = ("playing_roles",)

    def __init__(self, screen):
        super().__init__(screen)
        self.kind = 0

    @property
    def cog(self):
        return self.bot.get_cog("m10s_act_role")

    async def draw(self):
        roles = self.cog.guild_roles.get(self.guild.id, {})
        card = Card("🎮 プレイ中などの役職", self.bot.ec)
        card.description = "`/settings me`で受け取ることを選んだ人だけに、その状態の間だけ役職を付けます。"
        for kind, role_id in roles.items():
            card.add_field(ACTIVITY_TYPES.get(kind, str(kind)), f"<@&{role_id}>")
        role = self.guild.get_role(roles.get(self.kind, 0))
        card.rows += [
            ui.small("状態"),
            ui.row(ui.select(self.guarded(self._choose, "playing_roles"), "状態を選ぶ", options=[
                discord.SelectOption(label=label, value=str(kind), default=kind == self.kind)
                for kind, label in ACTIVITY_TYPES.items()])),
            ui.small("付ける役職(選択を外すと、付けません)"),
            ui.row(ui.select(
                self.guarded(self._set, "playing_roles"), "役職を選ぶ", discord.ui.RoleSelect, min_values=0,
                default_values=[role] if role else []))]
        return card.container()

    async def _choose(self, interaction, values):
        self.kind = int(values[0])
        await self.screen.refresh(interaction)

    async def _set(self, interaction, roles):
        if roles and not ut.can_give(interaction.user, roles[0]):
            await self.done(interaction, ut.CANNOT_GIVE)
            return
        await self.cog.set_role(self.guild.id, self.kind, roles[0].id if roles else None)
        await self.done(interaction)


class Follows(Section):
    label = "お知らせの受け取り"
    description = "思惟奈ちゃんのお知らせやトピックを受け取るチャンネル"
    names = ("rnotify", "rtopic")

    async def draw(self):
        card = Card("📢 お知らせの受け取り", self.bot.ec)
        card.description = "選んだチャンネルに、思惟奈ちゃんのサーバーの投稿が届くようになります。やめるときは、チャンネルの設定の「連携サービス」から外してください。"
        for name, label, source in (
                ("rnotify", "お知らせ", NEWS_CHANNEL), ("rtopic", "コマンドの使い方などの豆知識", TOPIC_CHANNEL)):
            card.rows += [ui.small(label), channel_select(
                self.guarded(self._follower(source), name), None, [ChannelType.text], can_clear=False)]
        return card.container()

    def _follower(self, source):
        async def follow(interaction, values):
            target = self.guild.get_channel(values[0].id)
            if not target or not target.permissions_for(self.guild.me).manage_webhooks:
                await self.done(interaction, "そのチャンネルでの「ウェブフックの管理」の権限が、私に必要です。")
                return
            await interaction.response.defer()
            await (await self.bot.find_channel(source)).follow(destination=target)
            await self.done(interaction, f"{target.mention}で受け取るようにしました。")
        return follow


SECTIONS = (Basics, ActionMessages, CustomCommands, CommandLocks, Hashtags, ActivityRoles, Follows)


class ServerSettings(ui.PageMenu):
    """/settings serverの画面。使えないページは出さない"""

    def __init__(self, ctx):
        self.ctx = ctx
        self.bot = ctx.bot
        self.guild = ctx.guild
        sections = [
            section(self) for section in SECTIONS
            if not section.is_for_admin or is_admin_or_creator(ctx.interaction)]
        super().__init__(ctx.author, [
            ui.Page(type(section).__name__, section.label, section.description, section.draw, section.names)
            for section in sections])
