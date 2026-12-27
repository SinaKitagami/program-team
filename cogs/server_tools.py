import re

import discord
from discord import app_commands
from discord.ext import commands

from core import ids, pictures, slash, ui
from core.errors import explain

NOTICE_SECONDS = 15
EMOJI_NAME = re.compile(r"[a-zA-Z0-9_]{2,32}")
SEARCHED_MESSAGES = 1000
MESSAGE_KINDS = {"bot": "Botの投稿だけ", "files": "添付ファイルのある投稿だけ"}


def is_target(message, member, kind):
    """一括削除で消す投稿か"""
    if member and message.author.id != member.id:
        return False
    if kind == "bot":
        return message.author.bot or message.webhook_id is not None
    return kind != "files" or bool(message.attachments)


def can_delete(interaction):
    """使う人と思惟奈ちゃんの両方が、このチャンネルの投稿を削除できるか確かめる"""
    channel, user = interaction.channel, interaction.user
    if not channel.permissions_for(user).manage_messages and user.id != ids.CREATOR:
        raise app_commands.MissingPermissions(["manage_messages"])
    if not channel.permissions_for(interaction.guild.me).manage_messages:
        raise app_commands.BotMissingPermissions(["manage_messages"])
    return True


async def purge(channel, count, member, kind):
    """新しいものから消す。絞るときは、新しい1000件の中から探す"""
    if member is None and kind not in MESSAGE_KINDS:
        return await channel.purge(limit=count)
    found = 0

    def check(message):
        nonlocal found
        is_chosen = found < count and is_target(message, member, kind)
        found += is_chosen
        return is_chosen
    return await channel.purge(limit=SEARCHED_MESSAGES, check=check)


class ServerTools(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(
        name="create_role_emoji",
        description="画像から、指定した役職の人だけが使える絵文字を追加します。")
    @app_commands.describe(
        name="絵文字の名前", image="絵文字にする画像(大きいときは自動で縮めます)",
        roles="絵文字を使える役職(メンションかIDを空白で区切る。省略するとだれでも使える)")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app_commands.default_permissions(manage_emojis=True)
    @slash.guild_only()
    @app_commands.checks.has_permissions(manage_emojis=True)
    @app_commands.checks.bot_has_permissions(manage_emojis=True, create_expressions=True)
    async def cemojiorole(
            self, ctx, name: str | None, image: discord.Attachment | None, *, roles: str | None = None):
        if name is None or image is None:
            chosen = [ctx.guild.get_role(int(number)) for number in re.findall(r"\d{1,20}", roles or "")]
            inputs = {
                "name": ui.text_input(
                    "絵文字の名前", description="半角の英数字と_で2文字以上", default=name and name[:32], max_length=32),
                "roles": ui.pick_input(
                    "使える役職", discord.ui.RoleSelect, description="選ばないと、だれでも使えます", required=False,
                    max_values=ui.SELECT_LIMIT, default_values=[role for role in chosen if role][:ui.SELECT_LIMIT])}
            if image is None:
                inputs["image"] = ui.file_input("画像", "image")
            await ctx.ask(
                "絵文字を追加する", read={"roles": lambda _, picked: " ".join(role.mention for role in picked)},
                given={"image": image} if image else None, **inputs)
            return
        if not EMOJI_NAME.fullmatch(name):
            await ctx.fail("絵文字の名前は、半角の英数字と_で、2文字以上32文字以下にしてください。")
            return
        allowed = []
        for word in (roles or "").split():
            match = re.fullmatch(r"<@&(\d+)>|(\d+)", word)
            role = match and ctx.guild.get_role(int(match[1] or match[2]))
            if role is None:
                await ctx.fail(f"「{discord.utils.escape_markdown(word)}」という役職が見つかりません。")
                return
            allowed.append(role)
        await ctx.defer()
        try:
            data = await pictures.process(image, pictures.fit_emoji)
            emoji = await ctx.guild.create_custom_emoji(name=name, image=data, roles=allowed)
        except pictures.TooLargeError:
            await ctx.fail("画像が大きすぎるため、絵文字の大きさに縮められませんでした。")
            return
        except ValueError:
            await ctx.fail(pictures.UNREADABLE)
            return
        except discord.HTTPException as error:
            if explain(error):
                raise
            await ctx.fail(f"絵文字を追加できませんでした。({error.text})")
            return
        await ctx.send(f"{emoji} `{emoji.name}`を追加しました。")

    @slash.command(description="このチャンネルのメッセージを一括で削除します。")
    @app_commands.describe(
        msgcount="削除する件数", member="この人の投稿だけを削除する",
        kind="削除する投稿の種類。人や種類で絞るときは、新しい1000件の中から探します")
    @app_commands.rename(msgcount="count")
    @app_commands.choices(kind=[app_commands.Choice(name=label, value=value) for value, label in MESSAGE_KINDS.items()])
    @slash.cooldown(15, key=lambda interaction: interaction.guild_id)
    @app_commands.check(can_delete)
    @slash.guild_only()
    async def delmsgs(
            self, ctx, msgcount: int | None, member: discord.User | None = None, kind: str | None = None):
        can_delete(ctx.interaction)
        if msgcount is None:
            await ctx.ask(
                "メッセージを一括で削除する", read={"msgcount": slash.number(int)},
                msgcount=ui.text_input(
                    "削除する件数", description="このチャンネルの新しいものから削除し、元に戻せません", placeholder="例:10",
                    max_length=5),
                member=ui.pick_input(
                    "この人の投稿だけ", discord.ui.UserSelect, description="選ばないと、全員の投稿を削除します",
                    required=False, default_values=[member] if member else []),
                kind=ui.pick_input("投稿の種類", discord.ui.RadioGroup, options=[
                    discord.RadioGroupOption(label=label, value=value, default=value == (kind or "all"))
                    for value, label in {"all": "すべて", **MESSAGE_KINDS}.items()]))
            return
        if msgcount < 1:
            await ctx.fail("削除する件数は、1以上で指定してください。")
            return
        await ctx.defer(ephemeral=True)
        work, is_done = await ui.wait_for_reply(purge(ctx.channel, msgcount, member, kind))
        if not is_done:
            await ctx.send("件数が多いか、古い投稿が多いため、まだ削除しています。このまま続けます。", ephemeral=True)
        deleted = await work
        if not is_done:
            return
        await ctx.send(f"{len(deleted)}件のメッセージを削除しました。", ephemeral=True, delete_after=NOTICE_SECONDS)


async def setup(bot):
    await bot.add_cog(ServerTools(bot))
