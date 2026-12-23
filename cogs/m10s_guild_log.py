import io

import discord
from discord.ext import commands

import m10s_util as ut

GUILD_LOG = 693048937304555529
FIELD_LIMIT = 1024
NO_CONTENT = "(本文なし)"
UNKNOWN = "不明"
SKIPPED_EDITOR = 462885760043843584
SKIPPED_NAME_GUILD = 461789442743468073


def counts(guild):
    """サーバーの人数とチャンネル数の欄"""
    bots = sum(member.bot for member in guild.members)
    return {
        "メンバー数": f"{len(guild.members) - bots}ユーザー、{bots}bot",
        "チャンネル数": f"テキスト:{len(guild.text_channels)}\nボイス:{len(guild.voice_channels)}\n"
                  f"カテゴリー{len(guild.categories)}",
        "サーバーオーナー": f"{guild.owner.mention}({guild.owner}({guild.owner.id}))" if guild.owner else UNKNOWN,
    }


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


class m10s_guild_log(commands.Cog):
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
        return channel if channel and channel.guild.id == guild.id else None

    async def _log(self, guild, title, fields, *, description=None, timestamp=None, footer=None, text=None):
        """fieldsは見出しと内容の組。textは添付するファイルの中身"""
        channel = await self._find_log(guild)
        if channel is None:
            return
        embed = discord.Embed(
            title=title, description=description, color=self.bot.ec, timestamp=timestamp or discord.utils.utcnow())
        for name, value in fields.items():
            embed.add_field(name=name, value=ut.cut(str(value), FIELD_LIMIT))
        if footer:
            embed.set_footer(text=footer)
        options = {}
        if text is not None:
            options["file"] = discord.File(io.BytesIO(text.encode()), "bulk_message_delete.txt")
        try:
            await channel.send(embed=embed, **options)
        except discord.HTTPException:
            pass

    async def _greet(self, member, when, name):
        """参加や退出のときに送る文。{}と{0}は名前に置き換える"""
        settings = await self.bot.settings.guilds.get(member.guild.id)
        task = settings and settings["jltasks"].get(when)
        if not task or not task.get("content"):
            return
        target = member.guild.system_channel if task["sendto"] == "sysch" else member
        if target:
            try:
                await target.send(
                    task["content"].replace("{}", name).replace("{0}", name),
                    allowed_mentions=discord.AllowedMentions(everyone=False, roles=True))
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.nick != after.nick:
            fields = {
                "変更内容": "ニックネーム",
                "変更前": discord.utils.escape_markdown(before.nick or before.name),
                "変更後": discord.utils.escape_markdown(after.nick or after.name),
            }
            await self._log_member(after, fields)
        elif before.pending != after.pending:
            state = "が再度要求されます。" if after.pending else "を完了しました。"
            await self._log_member(after, {"メンバースクリーニングの状態変更": f"メンバースクリーニング{state}"})
        elif before.roles != after.roles:
            removed = [role.name for role in before.roles if role not in after.roles]
            added = [role.name for role in after.roles if role not in before.roles]
            for change, names in (("役職除去", removed), ("役職付与", added)):
                if names:
                    await self._log_member(after, {"変更内容": change, "役職": "、".join(names)})

    async def _log_member(self, member, fields):
        await self._log(member.guild, "メンバーの更新", fields, description=f"変更メンバー:{member}")

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if self._is_off(member.guild):
            return
        await self._greet(member, "welcome", member.mention)
        await self._log(
            member.guild, "メンバーの参加", {"参加メンバー": member.mention, "そのユーザーのid": member.id},
            description=f"{len(member.guild.members)}人目のメンバー", timestamp=member.created_at,
            footer=f"アカウント作成日時(そのままの値:{ut.date_text(member.created_at)},タイムスタンプ化:")

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        if self._is_off(member.guild):
            return
        await self._greet(member, "cu", str(member))
        await self._log(member.guild, "メンバーの退出", {
            "退出メンバー": member, "役職": [role.name for role in member.roles]})

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        await self._log(guild, "ユーザーのban", {"ユーザー名": user})

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        await self._log(guild, "ユーザーのban解除", {"ユーザー名": user})

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel):
        await self._log(channel.guild, "Webhooksの更新", {"チャンネル": channel.mention})

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await self._log(role.guild, "役職の作成", {"役職名": role.name})

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self._log(role.guild, "役職の削除", {"役職名": role.name})

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self._log(channel.guild, "チャンネル作成", {"チャンネル名": channel.mention})

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self._log(channel.guild, "チャンネル削除", {"チャンネル名": ut.channel_name(channel)})

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        if ut.is_hidden(before) or ut.is_hidden(after):
            return
        if before.name != after.name:
            if after.guild.id == SKIPPED_NAME_GUILD:
                return
            fields = {"変更内容": "チャンネル名", "変更前": before.name, "変更後": after.name}
        elif before.position != after.position:
            return
        elif before.changed_roles != after.changed_roles:
            fields = {"変更内容": "権限の上書き", "確認:": "チャンネル設定を見てください。"}
        elif isinstance(before, discord.TextChannel) and before.topic != after.topic:
            fields = {"変更内容": "チャンネルトピック", "変更前": before.topic, "変更後": after.topic}
        else:
            return
        await self._log(after.guild, "チャンネル更新", fields, description=after.mention)

    @commands.Cog.listener()
    async def on_guild_update(self, before, after):
        if before.name != after.name:
            fields = {"変更内容": "サーバー名", "変更前": before.name, "変更後": after.name}
        elif before.icon != after.icon:
            fields = {"変更内容": "サーバーアイコン"}
        elif before.owner_id != after.owner_id:
            fields = {
                "変更内容": "サーバー所有者の変更",
                "変更前": after.get_member(before.owner_id) or UNKNOWN,
                "変更後": after.owner or UNKNOWN,
            }
        else:
            return
        await self._log(after, "サーバーの更新", fields)

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if not after.guild or before.content == after.content or before.author.id == SKIPPED_EDITOR:
            return
        await self._log(after.guild, "メッセージの編集", {
            "編集前": before.content or NO_CONTENT,
            "編集後": after.content or NO_CONTENT,
            "メッセージ送信者": after.author.mention,
            "メッセージチャンネル": after.channel.mention,
            "メッセージのURL": after.jump_url,
        })

    @commands.Cog.listener()
    async def on_message_delete(self, message):
        if not message.guild or message.author.bot:
            return
        await self._log(message.guild, "メッセージ削除", {
            "メッセージ": message.content or NO_CONTENT,
            "メッセージ送信者": message.author.mention,
            "メッセージチャンネル": message.channel.mention,
            "メッセージのid": message.id,
        })

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages):
        await self._log(messages[0].guild, "メッセージ一括削除", {"件数": len(messages)}, text=bulk_delete_text(messages))

    @commands.Cog.listener()
    async def on_reaction_clear(self, message, reactions):
        if message.guild:
            await self._log(message.guild, "リアクションの一斉除去", {
                "リアクション": [str(reaction) for reaction in reactions],
                "除去されたメッセージ": message.content or NO_CONTENT,
            })

    @staticmethod
    def _invite_fields(invite, **details):
        channel = f"<#{invite.channel.id}>" if invite.channel else UNKNOWN
        return {"作成ユーザー": invite.inviter or UNKNOWN, **details, "チャンネル": channel, "コード": invite.code}

    @commands.Cog.listener()
    async def on_invite_create(self, invite):
        await self._log(invite.guild, "サーバー招待の作成", self._invite_fields(
            invite, 使用可能回数=invite.max_uses, 使用可能時間=invite.max_age))

    @commands.Cog.listener()
    async def on_invite_delete(self, invite):
        await self._log(invite.guild, "サーバー招待の削除", self._invite_fields(invite))

    async def _report(self, title, description, fields):
        """運営用のチャンネルに、Botの参加と退出を知らせる"""
        embed = discord.Embed(title=title, description=description, color=self.bot.ec)
        for name, value in fields.items():
            embed.add_field(name=name, value=value)
        channel = await self.bot.find_channel(GUILD_LOG)
        await channel.send(embed=embed)

    @commands.Cog.listener()
    async def on_guild_join(self, guild):
        try:
            await self._report(
                f"思惟奈ちゃんが{guild.name}に参加したよ！({len(self.bot.guilds)}サーバー)", f"id:{guild.id}",
                {"サーバー作成日時": ut.date_text(guild.created_at), **counts(guild)})
        finally:
            await self._welcome(guild)

    async def _welcome(self, guild):
        if self._is_off(guild):
            return
        if "block:invite" in self.bot.features_of(guild.id):
            await guild.leave()
            return
        embed = discord.Embed(
            title="思惟奈ちゃんの導入ありがとうございます！",
            description="思惟奈ちゃんのコマンドは、原則スラッシュコマンドで使用できます。\n"
                        "まずは`/`と入力して、使ってみましょう！",
            color=self.bot.ec)
        for channel in filter(None, (guild.system_channel, *guild.text_channels)):
            try:
                await channel.send(embed=embed)
                return
            except discord.HTTPException:
                continue

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        joined = {"サーバー参加日時": ut.date_text(guild.me.joined_at)} if guild.me and guild.me.joined_at else {}
        await self._report(
            f"思惟奈ちゃんが{guild.name}から退出しました。({len(self.bot.guilds)}サーバー)",
            f"原因としてサーバーからのkick/banまたはサーバーの削除などの可能性があります。\nid:{guild.id}",
            {"サーバー作成日時": ut.date_text(guild.created_at), **joined, **counts(guild)})


async def setup(bot):
    await bot.add_cog(m10s_guild_log(bot))
