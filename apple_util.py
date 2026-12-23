import datetime
import discord

# AppleUtil - utility tool made by apple502j.


class AppleUtil(object):
    def __init__(self, bot):
        self.bot = bot

    @staticmethod
    def has_all_perms(member, channel, *perms):
        """Check if someone has all permissions. channel may be None for global permissions."""
        if not isinstance(member, discord.Member):
            raise TypeError(
                "has_all_perms take a Member as its first argument")
        if channel:
            perm = channel.permissions_for(member)
        else:
            perm = member.guild_permissions
        for p in perms:
            if not getattr(perm, p, False):
                return False
        return True

    async def get_as_json(self, url, **options):
        async with self.bot.session.get(url, **options) as resp:
            resp.raise_for_status()
            return await resp.json()

    @staticmethod
    def within(dt, minutes):
        return (datetime.datetime.now(datetime.timezone.utc) - dt) < datetime.timedelta(minutes=minutes)


def setup(bot):
    pass
