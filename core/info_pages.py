import discord

import m10s_util as ut
from core import ui
from core.card import Card, plain
from core.music import find_player

LIST_LIMIT = 1024
PAGE_LIST_LIMIT = 3000
MAX_CATEGORIES = 25
CHANNELS_NOTICE = "多いため、一部のチャンネルだけを表示しています。"
CHANNEL_KINDS = {
    "テキスト": (discord.TextChannel,), "ボイス": (discord.VoiceChannel, discord.StageChannel),
    "フォーラム": (discord.ForumChannel,)}
STATUS_NAMES = {"online": "🟢 オンライン", "idle": "🌙 退席中", "dnd": "⛔ 取り込み中", "offline": "⚫ オフライン"}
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
NOTIFICATIONS = {
    discord.NotificationLevel.all_messages: "ginfo-allmsg",
    discord.NotificationLevel.only_mentions: "ginfo-omention",
}
SYSTEM_MESSAGES = {
    "join_notifications": "メンバー参加時のメッセージ",
    "join_notification_replies": "ウェルカムメッセージへのスタンプ返信の提案",
    "premium_subscriptions": "サーバーブースト時のメッセージ",
    "guild_reminder_notifications": "サーバー設定に役立つヒント",
}


def can_view(member, channel):
    return channel.permissions_for(member).view_channel


def code_list(names):
    return f"`{'`,`'.join(names)}`" if names else "(なし)"


class UserCard:
    """ユーザーの情報を1枚にまとめた画面"""

    def __init__(self, ctx, target, profile):
        """targetはサーバーのメンバーか、外部のユーザー。profileはDiscordから取り直したユーザー"""
        self.ctx = ctx
        self.bot = ctx.bot
        self.target = target
        self.profile = profile

    async def send(self):
        target, avatar = self.target, self.target.display_avatar.url
        card = Card(target.display_name, self.bot.ec, icon=avatar)
        tag = "" if target.discriminator == "0" else f"#{target.discriminator}"
        card.description = f"{plain(target.name)}{tag}・{target.mention}"
        if target.system:
            card.description += "\nDiscordの公式アカウントです。パスワードやトークンを聞くことはありません。"
        elif target.bot:
            card.description += "\nBotです。"
        flags = ut.m10s_badges(self.profile.public_flags.value).get_list()
        if flags:
            card.add_field("バッジ", "、".join(flags))
        if member := await self._online_member():
            card.add_field("オンライン状態", STATUS_NAMES.get(str(member.status), str(member.status)))
            card.add_field("使っている端末", self._devices(member))
        card.add_field("アカウント作成日", target.created_at)
        if isinstance(target, discord.Member):
            await self._add_member(card)
        card.add_field("思惟奈ちゃんとの共通サーバー", f"{len(target.mutual_guilds)}個")
        if self.profile.banner:
            card.images.append(self.profile.banner.replace(size=1024, format="png").url)
        card.add_link("アイコンを開く", avatar)
        card.footer = f"ID:{target.id}"
        if target.id == self.ctx.author.id and await self.bot.settings.users.get(target.id):
            await self._send_with_settings(card)
        else:
            await card.send(self.ctx)

    async def _online_member(self):
        """オンライン状態を見せてよいときだけ、その人のメンバーとしての情報を返す"""
        viewer, target = self.ctx.author, self.target
        if target.id != viewer.id and not (
                self.bot.shares_guild(target.id, viewer.id) and await self.bot.can_use_online(target)):
            return None
        if not await ut.is_open(self.bot, ut.with_aliases("online_status", "device_status"), viewer, self.ctx.guild):
            return None
        return next(filter(None, (guild.get_member(target.id) for guild in self.bot.guilds)), None)

    @staticmethod
    def _devices(member):
        devices = (("PC", member.desktop_status), ("スマホ", member.mobile_status), ("ブラウザー", member.web_status))
        return "、".join(name for name, status in devices if status is not discord.Status.offline) or None

    async def _add_member(self, card):
        member = self.target
        card.add_field("サーバー参加日", member.joined_at)
        if member.premium_since:
            card.add_field("ブースト開始日", member.premium_since)
        if voice := self._visible_voice():
            card.add_field("参加中のVC", self._voice_text(voice))
        roles = member.roles[:0:-1]
        card.add_fold(f"役職({len(roles)}個)", ut.join_within((f"{role.mention} " for role in roles), LIST_LIMIT, "など"))
        card.add_fold("権限", code_list(await ut.permission_names(self.ctx, member.guild_permissions)))

    async def _send_with_settings(self, card):
        """自分の情報のときは、自分だけに見える設定のボタンを付ける"""
        button = discord.ui.Button(label="思惟奈ちゃんでの設定(自分だけに表示)")
        button.callback = self._show_settings
        card.buttons.append(button)
        view = ui.OwnerLayout(self.ctx.author)
        view.add_item(card.container())
        view.message = await self.ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())

    async def _show_settings(self, interaction):
        row = await self.bot.cursor.fetchone(
            "SELECT gpoint, levcard, onnotif, lang, sinapartner, gnick, gcolor, gmod, galpha, gstar"
            " FROM users WHERE id = %s", (self.target.id,))
        card = Card("思惟奈ちゃんでの設定", self.bot.ec)
        card.add_field(await self.ctx._("cpro-gpoint"), row["gpoint"])
        card.add_field(await self.ctx._("cpro-levelcard"), row["levcard"])
        card.add_field(await self.ctx._("cpro-lang"), row["lang"])
        card.add_field("オンラインになったら通知を受け取る相手", ut.join_within(
            (f"<@{user_id}> " for user_id in ut.loads(row["onnotif"], [])), LIST_LIMIT, "など"))
        card.add_field("思惟奈ちゃんの認証済みアカウント", bool(row["sinapartner"]))
        card.add_field("グローバルチャットでの表示名", row["gnick"] and plain(row["gnick"]))
        card.add_field("グローバルチャットの色", None if row["gcolor"] is None else f"#{row['gcolor']:06x}")
        roles = [name for name, has in (
            ("モデレーター", row["gmod"]), ("テスター", row["galpha"]), ("スターユーザー", row["gstar"])) if has]
        card.add_field("グローバルチャットでの役割", "、".join(roles))
        view = discord.ui.LayoutView()
        view.add_item(card.container())
        await interaction.response.send_message(
            view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    def _visible_voice(self):
        """実行した人に見えるVCにいるときだけ返す"""
        voice, viewer = self.target.voice, self.ctx.author
        if voice is None or voice.channel is None:
            return None
        return voice if viewer == self.target or voice.channel.permissions_for(viewer).view_channel else None

    def _voice_text(self, voice):
        text = f"{voice.channel.mention}{'(AFK)' if voice.afk else ''} {self._voice_icons(voice)}"
        player = find_player(self.bot, self.target.id)
        if player and player.queue and player.guild == self.ctx.guild:
            text += f"\n🎵 {plain(player.queue[0].title)}"
        return text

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


class ServerPages:
    """サーバーの情報。概要を出し、詳しい一覧は選択メニューで切り替える。1つのページを1つのメソッドで作る"""

    def __init__(self, ctx):
        self.ctx = ctx
        self.bot = ctx.bot
        self.guild = ctx.guild

    async def send(self):
        await self.ctx.defer()
        menu = ui.PageMenu(self.ctx.author, self._pages())
        menu.require_access(self.ctx)
        await menu.open(self.ctx)

    def _pages(self):
        allowed = self.ctx.author.guild_permissions
        pages = [
            (True, "overview", "概要", "メンバー数や作成日など", self.overview),
            (True, "members", "メンバー", "メンバーの一覧", self.members),
            (True, "channels", "チャンネル", "カテゴリーごとのチャンネルの一覧", self.channels),
            (True, "roles", "役職と絵文字", "役職と絵文字の一覧", self.roles),
            (True, "settings", "サーバーの設定", "通知や安全設定、ブーストの特典など", self.settings),
            (allowed.manage_guild and "COMMUNITY" in self.guild.features, "community", "コミュニティ",
             "コミュニティの設定と、ようこそ画面", self.community),
            (allowed.manage_guild and allowed.create_instant_invite, "invites", "招待", "招待リンクとウィジェット",
             self.invites),
            (allowed.ban_members, "bans", "BANしたユーザー", "BANしたユーザーと理由の一覧", self.bans),
            (True, "profile", "思惟奈ちゃんの設定", "このサーバーでの思惟奈ちゃんの設定", self.profile),
        ]
        return [self._page(*page) for shown, *page in pages if shown]

    def _page(self, value, label, description, fill):
        async def render():
            title = self.guild.name if value == "overview" else f"{self.guild.name} - {label}"
            card = Card(title, self.bot.ec, icon=self.guild.icon.url if self.guild.icon else None)
            await fill(card)
            return card.container()
        return ui.Page(value, label, description, render)

    async def _name(self, channel):
        if channel is None:
            return "(なし)"
        return channel.mention if can_view(self.ctx.author, channel) else await self.ctx._("ginfo-cantview")

    async def _all_or_notice(self, lines):
        """長すぎる一覧は、途中まで出さずに案内だけにする"""
        text = "\n".join(lines)
        return text if len(text) <= LIST_LIMIT else await self.ctx._("ginfo-strlenover")

    async def overview(self, card):
        guild = self.guild
        bots = sum(member.bot for member in guild.members)
        visible = [channel for channel in guild.channels if can_view(self.ctx.author, channel)]
        counts = [
            (name, sum(isinstance(channel, kinds) for channel in visible)) for name, kinds in CHANNEL_KINDS.items()]
        if guild.description:
            card.description = plain(guild.description)
        card.add_field("所有者", f"<@{guild.owner_id}>")
        card.add_field("作成日", guild.created_at)
        card.add_field("メンバー", f"{guild.member_count}人(うちBot{bots}人)")
        card.add_field("チャンネル", "・".join(f"{name}{count}" for name, count in counts if count))
        card.add_field("役職", f"{len(guild.roles) - 1}個")
        card.add_field("絵文字", f"{len(guild.emojis)}個")
        card.add_field("ブースト", f"レベル{guild.premium_tier}({guild.premium_subscription_count}回)")
        if guild.vanity_url_code:
            card.add_field("カスタム招待リンク", f"https://discord.gg/{guild.vanity_url_code}")
        if guild.banner:
            card.images.append(guild.banner.replace(size=1024, static_format="png").url)
        card.footer = f"ID:{guild.id}"

    async def members(self, card):
        names = [f"👑{member}" if member.id == self.guild.owner_id else str(member) for member in self.guild.members]
        card.description = f"{len(names)}人```{await self._all_or_notice(names)}```"

    async def channels(self, card):
        card.description = "カテゴリーを押すと、中のチャンネルを表示します。"
        for category, channels in self.guild.by_category():
            names = [ut.channel_name(channel) for channel in channels if can_view(self.ctx.author, channel)]
            if not names and category and not can_view(self.ctx.author, category):
                continue
            text = f"```{ut.cut(chr(10).join(names), 1000)}```" if names else "(なし)"
            if card.fold_count == MAX_CATEGORIES or len(text) + len(CHANNELS_NOTICE) + len("-# ") > card.remaining:
                card.footer = CHANNELS_NOTICE
                return
            card.add_fold(ut.channel_name(category) if category else await self.ctx._("ginfo-nocate"), text)

    async def roles(self, card):
        roles = self.guild.roles[:0:-1]
        half = PAGE_LIST_LIMIT // 2
        card.add_fold(f"役職({len(roles)}個)", ut.join_within((f"{role.mention} " for role in roles), half, "など"))
        card.add_fold(f"絵文字({len(self.guild.emojis)}個)", ut.join_within(
            (f"{emoji} " for emoji in self.guild.emojis), half, "など"))

    async def settings(self, card):
        guild, flags = self.guild, self.guild.system_channel_flags
        messages = [label for name, label in SYSTEM_MESSAGES.items() if getattr(flags, name)]
        for title, keys, level in (
                ("ginfo-vlevel", VERIFICATION_KEYS, guild.verification_level),
                ("ginfo-filter", FILTER_KEYS, guild.explicit_content_filter),
                ("ginfo-defnotif", NOTIFICATIONS, guild.default_notifications)):
            if level in keys:
                card.add_field(await self.ctx._(title), await self.ctx._(keys[level]))
        card.add_field("AFKチャンネル", f"{await self._name(guild.afk_channel)}({guild.afk_timeout // 60}分で移動)"
                       if guild.afk_channel else None)
        card.add_field("システムメッセージの送信先", await self._name(guild.system_channel))
        card.add_field("システムメッセージの種類", "、".join(messages))
        card.add_field("ブーストの進み具合を表示", guild.premium_progress_bar_enabled)
        card.add_fold(await self.ctx._("ginfo-bst-add"), await self.ctx._(f"ginfo-blev{guild.premium_tier}"))
        card.add_fold("有効なDiscordの機能", f"```{ut.cut(','.join(guild.features) or '(なし)', 1000)}```")

    async def community(self, card):
        card.add_field("優先言語", self.guild.preferred_locale)
        card.add_field("ルールチャンネル", await self._name(self.guild.rules_channel))
        card.add_field("コミュニティの更新情報の送信先", await self._name(self.guild.public_updates_channel))
        try:
            screen = await self.guild.welcome_screen()
        except discord.NotFound:
            screen = None
        if screen is None or not screen.enabled:
            card.add_field("ようこそ画面", "無効")
            return
        lines = [screen.description or "(概要なし)"]
        for welcome in screen.welcome_channels:
            channel = welcome.channel
            name = await self._name(channel) if isinstance(channel, discord.abc.GuildChannel) else str(channel.id)
            lines.append(f"{welcome.emoji or ''}{name} {welcome.description}")
        card.add_fold("ようこそ画面", "\n".join(lines))

    async def invites(self, card):
        used, creator = await self.ctx._("ginfo-use-invite"), await self.ctx._("ginfo-created-invite")
        invites = await self.guild.invites()
        card.add_fold(f"招待リンク({len(invites)}個)", await self._all_or_notice([
            f"`{invite.code}` {used}:{invite.uses}{f'/{invite.max_uses}' if invite.max_uses else ''}・"
            f"{creator}:{plain(str(invite.inviter))}" for invite in invites]))
        if not self.guild.widget_enabled:
            card.add_field("ウィジェット", "無効")
            return
        widget = await self.guild.widget()
        card.add_field("ウィジェット", "有効")
        card.add_field("ウィジェットの招待リンク", widget.invite_url)
        card.add_link("ウィジェットのデータ(JSON)", widget.json_url)

    async def bans(self, card):
        bans = [f"{plain(str(ban.user))}(理由:{plain(ban.reason or 'なし')})" async for ban in self.guild.bans()]
        card.description = f"{len(bans)}人\n{await self._all_or_notice(bans)}"

    async def profile(self, card):
        row = await self.bot.cursor.fetchone(
            "SELECT reward, sendlog, lang FROM guilds WHERE id = %s", (self.guild.id,)) or {}
        rewards = ut.loads(row.get("reward"), {})
        channel = self.guild.get_channel(row["sendlog"]) if row.get("sendlog") else None
        lang = row.get("lang") or await self.bot.translate_handler.get_lang_by_guild(self.guild)
        card.add_field("言語", lang or "ja")
        card.add_field("ログの送信先", await self._name(channel))
        card.add_field("レベルに応じた役職", "\n" + ut.join_within(
            (f"レベル{level}:<@&{role_id}>\n" for level, role_id in sorted(
                rewards.items(), key=lambda reward: int(reward[0]))), LIST_LIMIT - 1, "など") if rewards else None)
