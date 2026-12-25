from discord.ext import commands

from core.errors import REQUEST_ERRORS

REASON = "アクティビティロール"


class ActivityRoles(commands.Cog):
    """プレイ中などの状態に応じて役職を付ける。状態は頻繁に変わるので、設定は起動時に全部読んでおく"""

    def __init__(self, bot):
        self.bot = bot
        self.optin_users = set()
        self.guild_roles = {}

    async def cog_load(self):
        try:
            users = await self.bot.cursor.fetchall("SELECT id FROM actrole_optin WHERE is_enable = 1")
            roles = await self.bot.cursor.fetchall("SELECT guild_id, activity_type, role_id FROM activity_roles")
        except Exception:
            self.bot.logger.exception("アクティビティロールの設定を読めなかった")
            return
        self.optin_users = {row["id"] for row in users}
        for row in roles:
            self.guild_roles.setdefault(row["guild_id"], {})[row["activity_type"]] = row["role_id"]

    async def set_optin(self, user_id, is_enabled):
        """その人が、役職の付け外しを受け付けるか"""
        await self.bot.cursor.execute(
            "INSERT INTO actrole_optin (id, is_enable) VALUES (%s, %s) ON DUPLICATE KEY UPDATE is_enable = %s",
            (user_id, is_enabled, is_enabled))
        if is_enabled:
            self.optin_users.add(user_id)
        else:
            self.optin_users.discard(user_id)

    async def set_role(self, guild_id, activity_type, role_id):
        """role_idがNoneなら、その状態では役職を付けない"""
        roles = self.guild_roles.setdefault(guild_id, {})
        if role_id:
            await self.bot.cursor.execute(
                "INSERT INTO activity_roles (guild_id, activity_type, role_id) VALUES (%s, %s, %s)"
                " ON DUPLICATE KEY UPDATE role_id = %s", (guild_id, activity_type, role_id, role_id))
            roles[activity_type] = role_id
        else:
            await self.bot.cursor.execute(
                "DELETE FROM activity_roles WHERE guild_id = %s AND activity_type = %s", (guild_id, activity_type))
            roles.pop(activity_type, None)

    @commands.Cog.listener()
    async def on_presence_update(self, before, after):
        roles = self.guild_roles.get(after.guild.id)
        if after.bot or after.id not in self.optin_users or not roles:
            return
        types = {activity.type.value for activity in after.activities}
        if types == {activity.type.value for activity in before.activities}:
            return
        wanted = {roles[activity_type] for activity_type in types if activity_type in roles}
        current = {role.id for role in after.roles}
        extra = [role for role in after.roles if role.id in roles.values() and role.id not in wanted]
        missing = [role for role in map(after.guild.get_role, wanted - current) if role]
        try:
            if extra:
                await after.remove_roles(*extra, reason=REASON)
            if missing:
                await after.add_roles(*missing, reason=REASON)
        except REQUEST_ERRORS:
            self.bot.logger.warning("%sのアクティビティロールを付け替えられなかった", after.guild.id)


async def setup(bot):
    await bot.add_cog(ActivityRoles(bot))
