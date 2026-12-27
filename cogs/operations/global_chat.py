import asyncio

import discord

from core import ui
from core import util as ut
from core.card import Card, plain
from core.errors import REQUEST_ERRORS
from core.operations import Field, Role, forget, has_settings, numbers, operation, switch, target_id

CATEGORY = "グローバルチャット"
PEOPLE = "ユーザー"
BULK_INTERVAL = 5
DISCONNECT_INTERVAL = 0.5
BANS_PER_PAGE = 10
REASON_LIMIT = 200
POST_IDS_LIMIT = 2500
USER = target_id("user_id", "ユーザーのID")


@operation(
    "gchatban", "使用禁止の設定", USER, switch("banned", "使用を禁止する"),
    Field("reason", "理由", default="なし"), category=PEOPLE, role=Role.MODERATOR)
async def ban(ctx, user_id, banned, reason):
    try:
        user = await ctx.bot.fetch_user(user_id)
    except discord.NotFound:
        await ctx.fail("そのIDのユーザーは見つかりませんでした。")
        return
    if "cu:on_msg" in ctx.bot.features_of(user_id):
        await ctx.fail("投稿に反応しない設定(cu:on_msg)の人のため、変えられません。")
        return
    created = await ctx.bot.settings.create_user(user)
    await ctx.bot.settings.users.update(user_id, gban=int(banned), gbanhist=reason)
    await ctx.send(
        f"{'プロファイルを作成し、' if created else ''}グローバルチャットの使用{'を禁止しました' if banned else 'の禁止を解除しました'}。")


@operation(
    "globaltester", "テスト機能の設定", USER, switch("enabled", "テスト機能を使えるようにする"), category=PEOPLE,
    role=Role.MODERATOR)
async def set_tester(ctx, user_id, enabled):
    if not await has_settings(ctx, user_id):
        return
    await ctx.bot.settings.users.update(user_id, galpha=int(enabled))
    await ctx.send(f"テスト機能を使え{'るように' if enabled else 'ないように'}しました。")


@operation(
    "globalstar", "スターユーザーの設定", USER, switch("enabled", "スターユーザーにする"), category=PEOPLE,
    role=Role.MODERATOR)
async def set_star(ctx, user_id, enabled):
    if not await has_settings(ctx, user_id):
        return
    await ctx.bot.settings.users.update(user_id, gstar=int(enabled))
    await ctx.send("スターユーザーにしました。" if enabled else "スターユーザーから外しました。")


@operation(
    "globalmod", "モデレーターの設定", USER, switch("enabled", "モデレーターにする"), category=PEOPLE, role=Role.OWNER)
async def set_moderator(ctx, user_id, enabled):
    if not await has_settings(ctx, user_id):
        return
    await ctx.bot.settings.users.update(user_id, gmod=int(enabled))
    await ctx.send("モデレーターにしました。" if enabled else "モデレーターから外しました。")


@operation(
    "globaldel", "投稿の削除", target_id("post_id", "投稿のID"), category=CATEGORY, role=Role.MODERATOR, cooldown=30,
    is_risky=True)
async def delete_post(ctx, post_id):
    post = await ctx.bot.global_chat.find_post(post_id)
    if post is None:
        await ctx.fail("その投稿の記録が見つかりませんでした。")
        return
    await ctx.bot.global_chat.delete(post)
    await ctx.send("削除しました。")


@operation(
    "bulk_globaldel", "投稿の一括削除",
    Field(
        "post_ids", "投稿のID", numbers, long=True, limit=POST_IDS_LIMIT, description="空白か改行で区切る", logged=True),
    category=CATEGORY, role=Role.MODERATOR, cooldown=60, is_risky=True)
async def delete_posts(ctx, post_ids):
    deleted = 0
    for post_id in post_ids:
        post = await ctx.bot.global_chat.find_post(post_id)
        if post:
            if deleted:
                await asyncio.sleep(BULK_INTERVAL)
            await ctx.bot.global_chat.delete(post)
            deleted += 1
    await ctx.send(f"{deleted}件を削除しました。")


@operation("viewgban", "使用禁止の一覧", category=PEOPLE, role=Role.MODERATOR)
async def show_banned(ctx):
    rows = await ctx.bot.cursor.fetchall("SELECT id, gnick, gbanhist FROM users WHERE gban = 1")

    async def render(page):
        first = page * BANS_PER_PAGE
        card = Card(f"使用禁止のユーザー({len(rows)}人)", ctx.bot.ec)
        card.description = "\n".join([
            f"**{plain(str(await _name(ctx.bot, row['id'])))}**(表示名:{plain(row['gnick'] or 'なし')})\n"
            f"理由:{plain(ut.cut(row['gbanhist'] or 'なし', REASON_LIMIT))}\n-# ID:{row['id']}"
            for row in rows[first:first + BANS_PER_PAGE]]) or "(なし)"
        return card.container()

    await ui.send_pages(ctx, -(-len(rows) // BANS_PER_PAGE), render)


async def _name(bot, user_id):
    try:
        return await bot.find_user(user_id) or "(不明)"
    except REQUEST_ERRORS:
        return "(不明)"


@operation(
    "cuglobal", "チャンネルの強制切断",
    Field("channel_ids", "チャンネルのID", numbers, long=True, description="空白か改行で区切る", logged=True),
    category=CATEGORY, role=Role.MODERATOR, is_risky=True)
async def disconnect(ctx, channel_ids):
    failed = []
    for channel_id in channel_ids:
        await asyncio.sleep(DISCONNECT_INTERVAL)
        try:
            await ctx.bot.global_chat.disconnect(channel_id)
        except REQUEST_ERRORS:
            ctx.bot.logger.exception("%sのグローバルチャットを切断できなかった", channel_id)
            failed.append(f"<#{channel_id}>")
    await ctx.send(
        f"{len(channel_ids) - len(failed)}個のチャンネルを切断しました。"
        + (f"\n切断できなかったチャンネル:{' '.join(failed)}" if failed else ""))


async def setup(_bot):
    """読み込むだけで、上の操作が/manageに並ぶ"""


async def teardown(_bot):
    forget(__name__)
