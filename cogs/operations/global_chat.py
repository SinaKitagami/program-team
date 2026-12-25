import asyncio

import discord

import m10s_util as ut
from core.errors import REQUEST_ERRORS
from core.operations import Field, Role, forget, has_settings, numbers, operation, switch, target_id

CATEGORY = "グローバルチャット"
PEOPLE = "ユーザー"
BULK_INTERVAL = 5
DISCONNECT_INTERVAL = 0.5
TEXT_LIMIT = 3500
POST_IDS_LIMIT = 2500
USER = target_id("user_id", "ユーザーのID")


@operation(
    "gchatban", "使用禁止の設定", USER, switch("banned", "使用を禁止する"),
    Field("reason", "理由", default="なし"), category=PEOPLE, role=Role.MODERATOR)
async def ban(ctx, user_id, banned, reason):
    try:
        user = await ctx.bot.fetch_user(user_id)
    except discord.NotFound:
        await ctx.fail("そのIDをもつユーザーがいません！")
        return
    if "cu:on_msg" in ctx.bot.features_of(user_id):
        await ctx.fail("このユーザーは、メッセージ早期リターンメンバーです。")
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
        await ctx.fail("削除するコンテンツが見つかりませんでした。")
        return
    await ctx.bot.global_chat.delete(post)
    await ctx.send("削除が完了しました。")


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
    lines = [
        f"ユーザー名:{await _name(ctx.bot, row['id'])},表示名:{row['gnick']},id:{row['id']},理由:{row['gbanhist']}"
        for row in rows]
    text = ut.cut("\n".join(lines), TEXT_LIMIT)
    await ctx.send(f"### 使用禁止のユーザー({len(rows)}名)\n```{text}```")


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
