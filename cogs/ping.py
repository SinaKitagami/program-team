import datetime

from discord.ext import commands, tasks

from core import ids, ui


class Ping(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.report_ping.start()

    async def cog_unload(self):
        self.report_ping.cancel()

    @tasks.loop(minutes=30)
    async def report_ping(self):
        try:
            await self._report_ping()
        except Exception:
            self.bot.logger.exception("応答時間を送れなかった")

    async def _report_ping(self):
        channel = await self.bot.find_channel(ids.PING)
        time_before_send = datetime.datetime.now(datetime.timezone.utc).timestamp()
        msg = await channel.send(view=ui.note("..."))
        time_after_send = datetime.datetime.now(datetime.timezone.utc).timestamp()
        ba = abs(time_after_send - time_before_send)
        await msg.edit(view=ui.note(f"LA: {self.bot.latency:.3}\nBA: {ba:.3}"))

    @report_ping.before_loop
    async def before_report_loop(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Ping(bot))
