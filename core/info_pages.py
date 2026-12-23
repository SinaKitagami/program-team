import discord

import m10s_util as ut
from core import ui
from core.card import Card
from core.music import find_player

TIMEOUT = 30
LIST_LIMIT = 1024
MAX_CATEGORIES = 25
CHANNELS_NOTICE = "多いため、一部のチャンネルだけを表示しています。"
VERIFICATION_KEYS = {
    discord.VerificationLevel.none: "ginfo-vlnone",
    discord.VerificationLevel.low: "ginfo-vl1",
    discord.VerificationLevel.medium: "ginfo-vl2",
    discord.VerificationLevel.high: "ginfo-vl3",
    discord.VerificationLevel.highest: "ginfo-vl4",
}
FILTER_KEYS = {
    discord.ContentFilter.disabled: "ginfo-fnone",
    discord.ContentFilter.no_role: "ginfo-f1",
    discord.ContentFilter.all_members: "ginfo-f2",
}
SYSTEM_MESSAGES = {
    "join_notifications": "メンバー参加時のメッセージ",
    "join_notification_replies": "ウェルカムメッセージへのスタンプ返信の提案",
    "premium_subscriptions": "サーバーブースト時のメッセージ",
    "guild_reminder_notifications": "サーバー設定に役立つヒント",
}


def yes_no(value):
    return "はい" if value else "いいえ"


def can_view(member, channel):
    return channel.permissions_for(member).view_channel


class InfoPages:
    """選択メニューで切り替える情報。1つの項目を1つのメソッドで作る"""
    title = ""

    def __init__(self, ctx):
        self.ctx = ctx
        self.bot = ctx.bot

    def _page(self, value, label, description, fill):
        async def render():
            name, icon = self.author()
            card = Card(self.title, self.bot.ec, author=name, icon=icon)
            await fill(card)
            return card.container()
        return ui.Page(value, label, description, render)

    async def pages(self):
        raise NotImplementedError

    def author(self):
        """見出しに出す名前と、アイコンのURL"""
        raise NotImplementedError

    async def send(self):
        view = ui.PageMenu(
            self.ctx.author, f"下から表示したい情報を選んでください。タイムアウトは{TIMEOUT}秒です。",
            "表示する項目をここから選択", await self.pages(), timeout=TIMEOUT)
        view.message = await self.ctx.send(view=view)


class UserPages(InfoPages):
    title = "ユーザー情報"

    def __init__(self, ctx, target, profile):
        """targetはサーバーのメンバーか、外部のユーザー。profileはDiscordから取り直したユーザー"""
        super().__init__(ctx)
        self.target = target
        self.profile = profile

    def author(self):
        return self.target.name, self.target.display_avatar.url

    async def pages(self):
        pages = [
            self._page("user_basic", "基本情報", "ユーザー名やディスクリミネーター等を表示します。", self.basic),
            self._page("avatar", "アバター", "ユーザーアバターを表示します。", self.avatar),
            self._page("badges", "ユーザーバッジ", "ユーザーのバッジ情報を表示します。", self.badges),
        ]
        if self.profile.banner:
            pages.append(self._page(
                "banner", "ユーザーバナー", "ユーザーの設定しているバナー画像を表示します。", self.banner))
        if self.target.id == self.ctx.author.id and await self.bot.settings.users.get(self.target.id):
            pages.append(self._page(
                "sina_info", "思惟奈ちゃんユーザープロファイル情報", "思惟奈ちゃん上での扱いなどを表示します。", self.sina_info))
        if isinstance(self.target, discord.Member):
            pages += [
                self._page(
                    "server_basic", "サーバー内基本情報", "サーバー内での基本的な情報を表示します。", self.server_basic),
                self._page("roles", "役職情報", "所有している役職/権限情報を表示します。", self.roles),
            ]
            if self._visible_voice():
                pages.append(self._page(
                    "voice", "ボイス情報", "ユーザーのボイス/ステージチャンネルでの状態を表示します。", self.voice))
        return pages

    async def basic(self, card):
        card.description = "基本情報ページ"
        if self.target.system:
            card.add_field(
                "Discord システムアカウント",
                "Discordがあなたのパスワードやアカウントトークンを要求することはありません！")
        if self.target.bot:
            card.add_field("Botアカウント", "(認証済みかどうかは、「ユーザーバッジ」ページを参照してください。)")
        card.add_field("ユーザー名", self.target.name)
        card.add_field("ユーザーのタグ", self.target.discriminator)
        card.add_field("アカウント作成日", ut.date_text(self.target.created_at))
        card.add_field("ユーザーID", str(self.target.id))
        mutual = len(self.target.mutual_guilds)
        card.add_field("思惟奈との共通サーバー数", f"{mutual}個" if mutual else "(なし)")

    async def avatar(self, card):
        card.description = "ユーザーアバターページ"
        card.add_field("アバターURL", self.target.display_avatar.url)
        card.images.append(self.target.display_avatar.url)

    async def badges(self, card):
        card.description = "ユーザーバッジページ"
        flags = ut.m10s_badges(self.profile.public_flags.value)
        card.add_field(await self.ctx._("aui-flags"), "\n".join(flags.get_list()))

    async def banner(self, card):
        url = self.profile.banner.replace(size=1024, format="png").url
        card.description = "ユーザーバナーページ"
        card.add_field("バナーURL", url)
        card.images.append(url)

    async def sina_info(self, card):
        row = await self.bot.cursor.fetchone(
            "SELECT gpoint, levcard, onnotif, lang, sinapartner, gnick, gcolor, gmod, galpha, gstar"
            " FROM users WHERE id = %s", (self.target.id,))
        card.description = "ユーザープロファイルページ"
        card.add_field(await self.ctx._("cpro-gpoint"), row["gpoint"])
        card.add_field(await self.ctx._("cpro-levelcard"), row["levcard"])
        card.add_field(await self.ctx._("cpro-renotif"), row["onnotif"])
        card.add_field(await self.ctx._("cpro-lang"), row["lang"])
        card.add_field(await self.ctx._("sina-v-ac"), row["sinapartner"])
        card.add_field("グローバルチャットニックネーム", row["gnick"])
        card.add_field("グローバルチャットカラー", row["gcolor"])
        card.add_field("グローバルチャットモデレーター", yes_no(row["gmod"]))
        card.add_field("グローバルチャットテスター", yes_no(row["galpha"]))
        card.add_field("グローバルチャットスターユーザー", yes_no(row["gstar"]))

    async def server_basic(self, card):
        if self.target.premium_since is not None:
            card.add_field("サーバーブースト情報", f"since {self.target.premium_since}")
        card.add_field("表示名", self.target.display_name)
        card.add_field("サーバー参加時間", ut.date_text(self.target.joined_at))

    async def roles(self, card):
        card.add_field("役職情報", ut.join_within((f"{role.mention}," for role in self.target.roles), 1024, "など"))
        names = await ut.permission_names(self.ctx, self.target.guild_permissions)
        card.add_fold("権限情報", f"`{'`,`'.join(names)}`")

    def _visible_voice(self):
        """実行した人に見えるVCにいるときだけ返す"""
        voice, viewer = self.target.voice, self.ctx.author
        if voice is None or voice.channel is None:
            return None
        return voice if viewer == self.target or voice.channel.permissions_for(viewer).view_channel else None

    def _voice_icons(self, voice):
        icons = [
            ("s_g_mute_sp", 653161518057127937) if voice.deaf else ("s_g_on_sp", 653161518082293770),
            ("s_g_mute_mic", 653161518086619137) if voice.mute else ("s_g_on_mic", 653161518086619137),
            ("s_u_mute_sp", 653161518258585620) if voice.self_deaf else ("s_u_on_sp", 653161517881098272),
            ("s_u_mute_mic", 653161519143714816) if voice.self_mute else ("s_u_on_mic", 653161518224900096),
        ]
        if voice.self_video:
            icons.append(("s_screen_share", 653161517960658945))
        elif voice.self_stream:
            icons.append(("s_Golive", 653161518250196992))
        return "".join(self.bot.create_emoji_str(name, emoji_id) for name, emoji_id in icons)

    async def voice(self, card):
        voice = self._visible_voice()
        if voice is None:
            card.description = "ボイスチャンネルから退出しました。"
            return
        card.description = f"{voice.channel.guild.name} - {voice.channel.name}{'(AFK)' if voice.afk else ''}"
        card.add_field("ステータス(status)", self._voice_icons(voice))
        player = find_player(self.bot, self.target.id)
        if player and player.queue and player.guild == self.ctx.guild:
            song = player.queue[0]
            card.add_field("ボイス/ステージチャンネルで思惟奈ちゃんを使って音楽を聞いています。", f"[{song.title}]({song.url} )")


class ServerPages(InfoPages):
    title = "サーバー情報"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.guild = ctx.guild

    def author(self):
        return self.guild.name, self.guild.icon.url if self.guild.icon else None

    async def pages(self):
        allowed = self.ctx.author.guild_permissions
        can_invite = allowed.manage_guild and allowed.create_instant_invite
        is_community = allowed.manage_guild and "COMMUNITY" in self.guild.features
        pages = [
            (True, "description", "概要", "サーバー概要を表示します。", self.overview),
            (True, "role", "ロール", "ロール一覧を表示します。", self.roles),
            (True, "emoji", "絵文字", "絵文字一覧を表示します。", self.emojis),
            (True, "channels", "チャンネル", "チャンネル一覧を表示します。", self.channels),
            (can_invite, "widget", "ウィジェット", "サーバーウィジェットを表示します。", self.widget),
            (True, "custom_invite", "カスタム招待リンク", "カスタム招待リンクを表示します。", self.custom_invite),
            (True, "safety_setting", "安全設定", "ユーザーの安全性にかかわる設定を表示します。", self.safety),
            (allowed.ban_members, "banned_user", "BANしたユーザー", "BANされているメンバー一覧を表示します。", self.bans),
            (is_community, "community", "コミュニティ設定", "コミュニティの設定を表示します。", self.community),
            (is_community, "welcome_screen", "ようこそ画面", "ようこそ画面の状態を表示します。", self.welcome_screen),
            (True, "boost_status", "サーバーブースト", "サーバーブーストと追加要素を表示します。", self.boost),
            (True, "members", "メンバー", "メンバー一覧状態を表示します。", self.members),
            (can_invite, "invites", "招待リンク", "作成されている招待リンク一覧を表示します。", self.invites),
            (True, "profile", "思惟奈ちゃんプロファイル", "思惟奈ちゃん内での情報を表示します。", self.profile),
            (True, "other", "その他", "その他、サーバーに関する情報を表示します。", self.other),
        ]
        return [self._page(*page) for shown, *page in pages if shown]

    async def _name(self, channel):
        if channel is None or can_view(self.ctx.author, channel):
            return str(channel)
        return await self.ctx._("ginfo-cantview")

    async def _all_or_notice(self, lines):
        """長すぎる一覧は、途中まで出さずに案内だけにする"""
        text = "\n".join(lines)
        return text if len(text) <= LIST_LIMIT else await self.ctx._("ginfo-strlenover")

    async def overview(self, card):
        flags = self.guild.system_channel_flags
        messages = [label for name, label in SYSTEM_MESSAGES.items() if getattr(flags, name)]
        card.add_field(
            "AFKチャンネル/タイムアウト時間",
            f"{await self._name(self.guild.afk_channel)}/{self.guild.afk_timeout}")
        card.add_field(
            "システムメッセージチャンネル設定",
            f"{await self._name(self.guild.system_channel)}/(`{'`,`'.join(messages) or '(なし)'}`)")
        card.add_field("デフォルト通知設定", self.guild.default_notifications)
        card.add_field("ブースト進捗バーの表示", self.guild.premium_progress_bar_enabled)

    async def roles(self, card):
        card.description = ut.join_within((f"\n{role.name}" for role in reversed(self.guild.roles)), 2000, "\n…")

    async def emojis(self, card):
        card.description = ut.join_within((f",{emoji}" for emoji in self.guild.emojis), 2000, "など")

    async def channels(self, card):
        for category, channels in self.guild.by_category():
            names = [channel.name for channel in channels if can_view(self.ctx.author, channel)]
            if not names and category and not can_view(self.ctx.author, category):
                continue
            text = f"```{ut.cut(chr(10).join(names), 1000)}```" if names else "(なし)"
            if card.fold_count == MAX_CATEGORIES or len(text) + len(CHANNELS_NOTICE) + len("-# ") > card.remaining:
                card.footer = CHANNELS_NOTICE
                return
            card.add_fold(category.name if category else await self.ctx._("ginfo-nocate"), text)

    async def widget(self, card):
        if not self.guild.widget_enabled:
            card.description = await self.ctx._("ginfo-ctuw")
            return
        widget = await self.guild.widget()
        card.add_field("json_url", widget.json_url)
        card.add_field("招待リンク", widget.invite_url)

    async def custom_invite(self, card):
        try:
            invite = await self.guild.vanity_invite()
        except discord.HTTPException:
            invite = None
        card.description = invite.code if invite else "このサーバーには、カスタム招待リンクがありません"

    async def safety(self, card):
        for title, keys, level in (
                ("ginfo-vlevel", VERIFICATION_KEYS, self.guild.verification_level),
                ("ginfo-filter", FILTER_KEYS, self.guild.explicit_content_filter)):
            if level in keys:
                card.add_field(await self.ctx._(title), await self.ctx._(keys[level]))

    async def bans(self, card):
        card.description = await self._all_or_notice(
            [f"{ban.user},reason:{ban.reason}" async for ban in self.guild.bans()])

    async def community(self, card):
        rules, updates = self.guild.rules_channel, self.guild.public_updates_channel
        card.description = self.guild.description or "概要なし"
        card.add_field("優先言語", self.guild.preferred_locale)
        card.add_field("ルールチャンネル", rules.mention if rules else "(なし)")
        card.add_field("コミュニティ更新情報チャンネル", updates.mention if updates else "(なし)")

    async def welcome_screen(self, card):
        try:
            screen = await self.guild.welcome_screen()
        except discord.NotFound:
            screen = None
        if screen is None or not screen.enabled:
            card.description = "ようこそ画面は無効です。"
            return
        card.description = screen.description or "概要なし"
        for welcome in screen.welcome_channels:
            channel = welcome.channel
            name = await self._name(channel) if isinstance(channel, discord.abc.GuildChannel) else str(channel.id)
            card.add_field(ut.cut(name, 256), f"{welcome.emoji or ''} {welcome.description}".strip())

    async def boost(self, card):
        tier = self.guild.premium_tier
        card.description = f"レベル:{tier}\n({self.guild.premium_subscription_count}ブースト)"
        card.add_field(await self.ctx._("ginfo-bst-add"), await self.ctx._(f"ginfo-blev{tier}"))

    async def members(self, card):
        names = [f"👑{member}" if member.id == self.guild.owner_id else str(member) for member in self.guild.members]
        card.description = f"member count:{len(names)}"
        card.add_fold("メンバー一覧", f"```{await self._all_or_notice(names)}```")

    async def invites(self, card):
        used, creator = await self.ctx._("ginfo-use-invite"), await self.ctx._("ginfo-created-invite")
        card.description = await self._all_or_notice([
            f"{invite.code},{used}:{invite.uses}/{invite.max_uses},{creator}:{invite.inviter}"
            for invite in await self.guild.invites()])

    async def profile(self, card):
        row = await self.bot.cursor.fetchone(
            "SELECT reward, sendlog, lang FROM guilds WHERE id = %s", (self.guild.id,))
        if row is None:
            lang = await self.bot.translate_handler.get_lang_by_guild(self.guild)
            row = {"reward": "{}", "sendlog": None, "lang": lang or "ja"}
        card.description = ut.cut(await self.ctx._(
            "ginfo-gprodesc", row["reward"], row["sendlog"], row["lang"]), 3500)

    async def other(self, card):
        card.add_field("owner", f"<@{self.guild.owner_id}>")
        card.add_fold("features", f"```{ut.cut(','.join(self.guild.features), 1000)}```")
