import io
import re

import discord
from discord.ext import commands

import m10s_util as ut
from core import ids, ui
from core.card import Card, plain
from core.errors import REQUEST_ERRORS

BULK_FILE = "bulk_message_delete.txt"
NO_CONTENT = "(本文なし)"
EMOJI_LINES_LIMIT = 1000
ROLES_LIMIT = 1000
UNKNOWN = "不明"
WORDS = re.compile(r"\{(|0|mention|server|count)\}")


def fill(text, member, name):
    """参加と退出のメッセージの{}などを、名前などに置き換える"""
    words = {
        "": name, "0": name, "mention": member.mention, "server": plain(member.guild.name),
        "count": str(member.guild.member_count)}
    return WORDS.sub(lambda found: words[found[1]], text)


def is_secret(thread):
    """招待された人だけのスレッドか、Botに見えないチャンネルのスレッドか"""
    return thread.type is discord.ChannelType.private_thread or (
        thread.parent is not None and ut.is_hidden(thread.parent))


def counts(guild):
    """サーバーの人数とチャンネル数の欄"""
    bots, owner = sum(member.bot for member in guild.members), guild.owner
    return {
        "メンバー数": f"{len(guild.members) - bots}ユーザー、{bots}bot",
        "チャンネル数": f"テキスト:{len(guild.text_channels)}\nボイス:{len(guild.voice_channels)}\n"
                  f"カテゴリー:{len(guild.categories)}",
        "サーバーオーナー": f"{owner.mention}({plain(str(owner))}({owner.id}))" if owner else UNKNOWN,
    }


def with_name(target):
    """押せる名前と、抜けたり消されたりした後でも読める名前"""
    return f"{target.mention}({plain(str(target))})"


def role_list(roles):
    """押せる役職名。その後に消された役職も読めるように、名前も付ける。多くて収まらないときは名前だけにする"""
    text = " ".join(with_name(role) for role in roles)
    return text if len(text) <= ROLES_LIMIT else plain("、".join(role.name for role in roles))


def message_lines(message, prefix=("author(送信者):", "content(メッセージ内容):", "message id(メッセージid):")):
    author, content, message_id = prefix
    return [
        f"{author}{message.author.display_name}({message.author}/{message.author.id})",
        f"{content}{message.system_content}",
        f"{message_id}{message.id}",
        f"created_at(送信日時):{ut.date_text(message.created_at)}",
    ]


def bulk_delete_text(messages):
    channel = messages[0].channel
    lines = ["一括削除ログ", f"チャンネル:{channel}({channel.id})", "------"]
    for message in messages:
        lines += message_lines(message)
        reference = message.reference
        if message.type == discord.MessageType.reply and reference:
            if reference.cached_message:
                lines += message_lines(reference.cached_message, (
                    "返信メッセージ:(送信者)-", "返信メッセージ:(メッセージ内容)-", "返信メッセージ:(メッセージid)-"))
            else:
                lines.append(
                    "返信メッセージ:(guild_id/channel_id/message_id)-"
                    f"{reference.guild_id}/{reference.channel_id}/{reference.message_id}")
        lines.append("------")
    return "\n".join(lines) + "\n"


def period_text(seconds):
    """招待を使える時間。0は無期限"""
    if not seconds:
        return "無期限"
    parts = ((seconds // 86400, "日"), (seconds // 3600 % 24, "時間"), (seconds // 60 % 60, "分"))
    return "".join(f"{count}{unit}" for count, unit in parts if count) or f"{seconds}秒"


class GuildLog(commands.Cog):
    """サーバーで起きたことを、サーバーが決めたチャンネルに知らせる"""

    def __init__(self, bot):
        self.bot = bot

    def _is_off(self, guild):
        return "cu:auto_sends" in self.bot.features_of(guild.id)

    async def _find_log(self, guild):
        if self._is_off(guild):
            return None
        settings = await self.bot.settings.guilds.get(guild.id)
        channel = settings and settings["sendlog"] and self.bot.get_channel(settings["sendlog"])
        if not channel or channel.guild.id != guild.id:
            return None
        allowed = channel.permissions_for(guild.me)
        return channel if allowed.view_channel and allowed.send_messages else None

    async def log(self, guild, title, fields, *, user=None, url=None, description=None, text=None):
        """fieldsは見出しと内容の組。userは右上にアイコンを出す人、urlは飛び先のメッセージ、textは添付するファイルの中身"""
        channel = await self._find_log(guild)
        if channel is None:
            return
        card = self._card(title, description, fields, ut.icon_url(user) if user else None).stamp()
        card.add_link("メッセージに飛ぶ", url)
        options = {}
        if text is not None:
            options["file"] = discord.File(io.BytesIO(text.encode()), BULK_FILE)
            card.rows.append(discord.ui.File(f"attachment://{BULK_FILE}"))
        try:
            await card.send(channel, **options)
        except REQUEST_ERRORS:
            pass

    def _card(self, title, description, fields, icon=None):
        card = Card(title, self.bot.ec, icon=icon)
        card.description = description
        for name, value in fields.items():
            card.add_field(name, value)
        return card

    async def _greet(self, member, when, name):
        """参加や退出のときに送る文"""
        settings = await self.bot.settings.guilds.get(member.guild.id)
        task = settings and settings["jltasks"].get(when)
        if not task or not task.get("content"):
            return
        if task.get("channel"):
            target = member.guild.get_channel(task["channel"])
        else:
            target = member.guild.system_channel if task["sendto"] == "sysch" else member
        if target:
            try:
                await target.send(
                    view=ui.note(ut.cut(fill(task["content"], member, name), ui.TEXT_LIMIT)),
                    allowed_mentions=discord.AllowedMentions(everyone=False, roles=True))
            except REQUEST_ERRORS:
                pass

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.nick != after.nick:
            fields = {
                "変更内容": "ニックネーム",
                "変更前": plain(before.nick or before.name),
                "変更後": plain(after.nick or after.name),
            }
            await self._log_member(after, fields)
        if before.pending != after.pending:
            state = "が再度要求されます。" if after.pending else "を完了しました。"
            await self._log_member(after, {"メンバースクリーニングの状態変更": f"メンバースクリーニング{state}"})
        if before.roles != after.roles:
            removed = [role for role in before.roles if role not in after.roles]
            added = [role for role in after.roles if role not in before.roles]
            for change, roles in (("役職除去", removed), ("役職付与", added)):
                if roles:
                    await self._log_member(after, {"変更内容": change, "役職": role_list(roles)})

        if after.is_timed_out() and before.timed_out_until != after.timed_out_until:
            await self._log_member(after, {"変更内容": "タイムアウト", "終わる日時": after.timed_out_until})
        elif before.is_timed_out() and not after.is_timed_out():
            await self._log_member(after, {"変更内容": "タイムアウトの解除"})

    async def _log_member(self, member, fields):
        await self.log(member.guild, "メンバーの更新", fields, user=member, description=f"変更メンバー:{with_name(member)}")

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if self._is_off(member.guild):
            return
        await self._greet(member, "welcome", member.mention)
        await self.log(
            member.guild, "メンバーの参加", {
                "参加メンバー": member.mention, "そのユーザーのid": member.id, "アカウント作成日時": member.created_at},
            user=member, description=f"{len(member.guild.members)}人目のメンバー")

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        if self._is_off(member.guild):
            return
        await self._greet(member, "cu", str(member))
        await self.log(member.guild, "メンバーの退出", {
            "退出メンバー": plain(str(member)), "役職": role_list(member.roles[1:])},
            user=member)

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        await self.log(guild, "ユーザーのban", {"ユーザー名": plain(str(user)), "そのユーザーのid": user.id}, user=user)

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        await self.log(guild, "ユーザーのban解除", {"ユーザー名": plain(str(user)), "そのユーザーのid": user.id}, user=user)

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel):
        await self.log(channel.guild, "Webhooksの更新", {"チャンネル": channel.mention})

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await self.log(role.guild, "役職の作成", {"役職名": with_name(role)})

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self.log(role.guild, "役職の削除", {"役職名": plain(role.name)})

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self.log(channel.guild, "チャンネル作成", {"チャンネル名": channel.mention})

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.log(channel.guild, "チャンネル削除", {"チャンネル名": plain(ut.channel_name(channel))})

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        if ut.is_hidden(before) or ut.is_hidden(after):
            return
        changes = []
        if before.name != after.name and after.guild.id != ids.SKIPPED_NAME_GUILD:
            changes.append({"変更内容": "チャンネル名", "変更前": plain(before.name), "変更後": plain(after.name)})
        if before.changed_roles != after.changed_roles:
            changes.append({"変更内容": "権限の上書き", "確認:": "チャンネル設定を見てください。"})
        if isinstance(before, discord.TextChannel) and before.topic != after.topic:
            changes.append({"変更内容": "チャンネルトピック", "変更前": before.topic, "変更後": after.topic})
        for fields in changes:
            await self.log(after.guild, "チャンネル更新", fields, description=after.mention)

    @commands.Cog.listener()
    async def on_thread_create(self, thread):
        if not is_secret(thread):
            await self.log(thread.guild, "スレッドの作成", {
                "スレッド": thread.mention, "チャンネル": f"<#{thread.parent_id}>", "作成者": f"<@{thread.owner_id}>"})

    @commands.Cog.listener()
    async def on_raw_thread_delete(self, event):
        guild = self.bot.get_guild(event.guild_id)
        parent = guild and guild.get_channel(event.parent_id)
        if guild is None or event.thread_type is discord.ChannelType.private_thread or (
                parent and ut.is_hidden(parent)):
            return
        await self.log(guild, "スレッドの削除", {
            "スレッド名": plain(event.thread.name) if event.thread else UNKNOWN, "チャンネル": f"<#{event.parent_id}>"})

    @commands.Cog.listener()
    async def on_thread_update(self, before, after):
        if before.name != after.name and not is_secret(after):
            await self.log(after.guild, "スレッドの更新", {
                "変更内容": "スレッド名", "変更前": plain(before.name), "変更後": plain(after.name)},
                description=after.mention)

    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild, before, after):
        old, new = ({emoji.id: emoji for emoji in emojis} for emojis in (before, after))
        fields = {
            "追加": [f"{emoji} `{emoji.name}`" for emoji in after if emoji.id not in old],
            "削除": [f"`{emoji.name}`" for emoji in before if emoji.id not in new],
            "名前の変更": [
                f"{emoji} `{old[emoji.id].name}`から`{emoji.name}`" for emoji in after
                if emoji.id in old and old[emoji.id].name != emoji.name]}
        changes = {name: ut.join_within((f"{line}\n" for line in lines), EMOJI_LINES_LIMIT, "など")
                   for name, lines in fields.items() if lines}
        if changes:
            await self.log(guild, "絵文字の更新", changes)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if before.channel == after.channel:
            return
        settings = await self.bot.settings.guilds.get(member.guild.id)
        if not settings or not settings["log_voice"]:
            return
        if before.channel is None:
            title, fields = "ボイスチャンネルへの参加", {"チャンネル": after.channel.mention}
        elif after.channel is None:
            title, fields = "ボイスチャンネルからの退出", {"チャンネル": before.channel.mention}
        else:
            title, fields = "ボイスチャンネルの移動", {
                "移動前": before.channel.mention, "移動後": after.channel.mention}
        await self.log(member.guild, title, {"メンバー": member.mention, **fields}, user=member)

    @commands.Cog.listener()
    async def on_guild_update(self, before, after):
        changes = []
        if before.name != after.name:
            changes.append({"変更内容": "サーバー名", "変更前": plain(before.name), "変更後": plain(after.name)})
        if before.icon != after.icon:
            changes.append({"変更内容": "サーバーアイコン"})
        if before.owner_id != after.owner_id:
            changes.append({
                "変更内容": "サーバー所有者の変更",
                "変更前": with_name(old) if (old := after.get_member(before.owner_id)) else UNKNOWN,
                "変更後": with_name(after.owner) if after.owner else UNKNOWN,
            })
        for fields in changes:
            await self.log(after, "サーバーの更新", fields)

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if not after.guild or before.content == after.content or before.author.id == ids.SKIPPED_EDITOR:
            return
        await self.log(after.guild, "メッセージの編集", {
            "編集前": before.content or NO_CONTENT,
            "編集後": after.content or NO_CONTENT,
            "メッセージ送信者": after.author.mention,
            "メッセージチャンネル": after.channel.mention,
        }, user=after.author, url=after.jump_url)

    @commands.Cog.listener()
    async def on_message_delete(self, message):
        if not message.guild or message.author.bot:
            return
        files = {"添付ファイル": plain("、".join(file.filename for file in message.attachments))} if message.attachments else {}
        await self.log(message.guild, "メッセージ削除", {
            "メッセージ": message.content or NO_CONTENT,
            **files,
            "メッセージ送信者": message.author.mention,
            "メッセージチャンネル": message.channel.mention,
            "メッセージのid": message.id,
        }, user=message.author)

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages):
        await self.log(messages[0].guild, "メッセージ一括削除", {
            "チャンネル": messages[0].channel.mention, "件数": len(messages)}, text=bulk_delete_text(messages))

    @commands.Cog.listener()
    async def on_reaction_clear(self, message, reactions):
        if message.guild:
            await self.log(message.guild, "リアクションの一斉除去", {
                "リアクション": " ".join(str(reaction) for reaction in reactions),
                "除去されたメッセージ": message.content or NO_CONTENT,
            }, url=message.jump_url)

    @staticmethod
    def _invite_fields(invite, **details):
        channel = f"<#{invite.channel.id}>" if invite.channel else UNKNOWN
        inviter = with_name(invite.inviter) if invite.inviter else UNKNOWN
        return {"作成ユーザー": inviter, **details, "チャンネル": channel, "コード": invite.code}

    @commands.Cog.listener()
    async def on_invite_create(self, invite):
        await self.log(invite.guild, "サーバー招待の作成", self._invite_fields(
            invite, 使用可能回数=f"{invite.max_uses}回" if invite.max_uses else "無制限", 使用可能時間=period_text(invite.max_age)))

    @commands.Cog.listener()
    async def on_invite_delete(self, invite):
        await self.log(invite.guild, "サーバー招待の削除", self._invite_fields(invite))

    async def _report(self, title, description, fields, guild):
        """運営用のチャンネルに、Botの参加と退出を知らせる"""
        icon = guild.icon.replace(static_format="png").url if guild.icon else None
        await self._card(title, description, fields, icon).stamp().send(await self.bot.find_channel(ids.GUILD_LOG))

    @commands.Cog.listener()
    async def on_guild_join(self, guild):
        try:
            await self._report(
                f"思惟奈ちゃんが{guild.name}に参加したよ！({len(self.bot.guilds)}サーバー)", f"id:{guild.id}",
                {"サーバー作成日時": guild.created_at, **counts(guild)}, guild)
        finally:
            await self._welcome(guild)

    async def _welcome(self, guild):
        if self._is_off(guild):
            return
        if "block:invite" in self.bot.features_of(guild.id):
            await guild.leave()
            return
        card = Card("思惟奈ちゃんの導入ありがとうございます！", self.bot.ec, icon=ut.icon_url(self.bot.user))
        card.description = (
            "思惟奈ちゃんのコマンドは、原則スラッシュコマンドで使用できます。\n"
            "まずは`/`と入力して、使ってみましょう！\n"
            f"使い方の案内は{self.bot.mention_name('help')}、このサーバーの設定は{self.bot.mention_name('settings server')}で開けます。")
        card.add_link("サポートサーバー", ids.SUPPORT_SERVER)
        for channel in filter(None, (guild.system_channel, *guild.text_channels)):
            allowed = channel.permissions_for(guild.me)
            if not (allowed.view_channel and allowed.send_messages):
                continue
            try:
                await card.send(channel)
                return
            except REQUEST_ERRORS:
                continue

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        joined = {"サーバー参加日時": guild.me.joined_at} if guild.me and guild.me.joined_at else {}
        await self._report(
            f"思惟奈ちゃんが{guild.name}から退出しました。({len(self.bot.guilds)}サーバー)",
            f"原因としてサーバーからのkick/banまたはサーバーの削除などの可能性があります。\nid:{guild.id}",
            {"サーバー作成日時": guild.created_at, **joined, **counts(guild)}, guild)


async def setup(bot):
    await bot.add_cog(GuildLog(bot))
