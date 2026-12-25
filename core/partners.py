import time

SELECT = "SELECT user_id, introduction FROM partners ORDER BY position, user_id"
ADD = "INSERT IGNORE INTO partners (user_id, introduction, position) VALUES (%s, %s, %s)"
COPIED = -1


def written(config):
    """config.pyに書いてあるパートナー。項目が無ければ空"""
    texts = iter(getattr(config, "partners", ()))
    return {user_id: next(texts, "") for user_id in getattr(config, "partner_ids", ())}


async def load(db, first):
    """DBのパートナーを{ユーザーのID: 紹介}で返す。最初の1回だけ、config.pyの内容を先に写す"""
    rows = await db.fetchall(SELECT)
    if not rows:
        await db.executemany(ADD, [
            (COPIED, "", 0), *((user_id, text, number) for number, (user_id, text) in enumerate(first.items(), 1))])
        rows = await db.fetchall(SELECT)
    return {row["user_id"]: row["introduction"] for row in rows if row["user_id"] != COPIED}


async def save(bot, user_id, text):
    """パートナーを足すか、紹介を変える。並び順は足した順"""
    await bot.cursor.execute(
        "INSERT INTO partners (user_id, introduction, position) VALUES (%s, %s, %s)"
        " ON DUPLICATE KEY UPDATE introduction = VALUES(introduction)", (user_id, text, int(time.time())))
    bot.partners[user_id] = text


async def remove(bot, user_id):
    """パートナーでなければFalse"""
    await bot.cursor.execute("DELETE FROM partners WHERE user_id = %s", (user_id,))
    return bot.partners.pop(user_id, None) is not None
