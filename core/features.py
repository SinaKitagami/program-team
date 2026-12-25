SELECT = "SELECT target_id, feature FROM features ORDER BY target_id, feature"
ADD = "INSERT IGNORE INTO features (target_id, feature) VALUES (%s, %s)"
COPIED = (-1, "copied")


async def load(db, written):
    """DBのfeaturesを{ユーザーかサーバーのID: [名前]}で返す。最初の1回だけ、config.pyの内容を先に写す"""
    rows = await db.fetchall(SELECT)
    if not rows:
        await db.executemany(ADD, [
            COPIED, *((target_id, feature) for target_id, names in written.items() for feature in names)])
        rows = await db.fetchall(SELECT)
    found = {}
    for row in rows:
        if row["target_id"] != COPIED[0]:
            found.setdefault(row["target_id"], []).append(row["feature"])
    return found


async def change(bot, target_id, feature, is_on):
    """featureを付けるか外し、すぐ効くようにする"""
    if is_on:
        await bot.cursor.execute(ADD, (target_id, feature))
        if feature not in bot.features_of(target_id):
            bot.features.setdefault(target_id, []).append(feature)
    else:
        await bot.cursor.execute(
            "DELETE FROM features WHERE target_id = %s AND feature = %s", (target_id, feature))
        if feature in bot.features_of(target_id):
            bot.features[target_id].remove(feature)
