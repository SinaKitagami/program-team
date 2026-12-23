from discord import app_commands
from discord.ext import commands

from core import slash
from core.card import Card

TOS_URL = "https://home.sina-chan.com/legal/tos"
POLICY_URL = "https://home.sina-chan.com/legal/bot-privacy-policy"
DELETE_URL = "https://forms.gle/4oaNGqFAMog2iuEL9"
CORRECT_URL = "https://support.center.sina-chan.com/servicedesk/customer/portal/1/group/15/create/17"


class m10s_tos_guide(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(name="tos_guide", description="Botの利用規約/Guide on the bot's terms of service", runnable=False)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.allowed_installs(guilds=True, users=True)
    async def tos_guide(self, ctx):
        card = Card("Botの利用規約/Terms of Service", self.bot.ec)
        card.description = (
            "本Botの利用規約は、下のボタンからご覧いただけます。\n"
            "-# The bot's terms of service (Japanese) can be found from the button below.")
        card.add_link("利用規約/Terms of Service", TOS_URL)
        await card.send(ctx, ephemeral=True)

    @slash.command(name="how_to_remove_my_data", description="Botの保持しているデータを削除する方法/Guide on how to remove your data from the bot", runnable=False)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.allowed_installs(guilds=True, users=True)
    async def how_to_remove_my_data(self, ctx):
        card = Card("データを削除する方法/How to remove your data", self.bot.ec)
        card.description = (
            "本Botは、サービスの提供のために必要なデータを保持しています。保持している内容は、プライバシーポリシーをご覧ください。\n"
            "データの削除や訂正の申請は、下のボタンからできます。\n"
            "-# The bot retains data necessary for providing its services. Please refer to the privacy policy (Japanese) "
            "for details. You can request the deletion or correction of your data from the buttons below.")
        card.add_field("申請に必要なあなたのユーザーID/Your user ID required for the request", f"```{ctx.author.id}```")
        card.add_link("プライバシーポリシー/Privacy policy", POLICY_URL)
        card.add_link("削除の申請/Deletion", DELETE_URL)
        card.add_link("訂正の申請/Correction", CORRECT_URL)
        await card.send(ctx, ephemeral=True)


async def setup(bot):
    await bot.add_cog(m10s_tos_guide(bot))
