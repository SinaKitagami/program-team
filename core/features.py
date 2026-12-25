async def load(db, written):
    """DBのfeaturesを{ユーザーかサーバーのID: [名前]}で返す。表が空なら、config.pyの内容を先に写す"""
    rows = await db.fetchall("SELECT target_id, feature FROM features ORDER BY target_id, feature")
    if not rows and any(written.values()):
        await db.executemany(
            "INSERT IGNORE INTO features (target_id, feature) VALUES (%s, %s)",
            [(target_id, feature) for target_id, features in written.items() for feature in features])
        rows = await db.fetchall("SELECT target_id, feature FROM features ORDER BY target_id, feature")
    found = {}
    for row in rows:
        found.setdefault(row["target_id"], []).append(row["feature"])
    return found


async def change(bot, target_id, feature, is_on):
    """featureを付けるか外し、すぐ効くようにする"""
    if is_on:
        await bot.cursor.execute(
            "INSERT IGNORE INTO features (target_id, feature) VALUES (%s, %s)", (target_id, feature))
        if feature not in bot.features_of(target_id):
            bot.features.setdefault(target_id, []).append(feature)
    else:
        await bot.cursor.execute(
            "DELETE FROM features WHERE target_id = %s AND feature = %s", (target_id, feature))
        if feature in bot.features_of(target_id):
            bot.features[target_id].remove(feature)
