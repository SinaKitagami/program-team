from core import ui
from core.server_settings.activity_roles import ActivityRoles
from core.server_settings.base import is_admin_or_creator
from core.server_settings.basics import Basics
from core.server_settings.custom_commands import CustomCommands
from core.server_settings.follows import Follows
from core.server_settings.greetings import ActionMessages
from core.server_settings.hashtags import Hashtags
from core.server_settings.locks import CommandLocks

SECTIONS = (Basics, ActionMessages, CustomCommands, CommandLocks, Hashtags, ActivityRoles, Follows)


class ServerSettings(ui.PageMenu):
    """/settings serverの画面。使えないページは出さない"""

    def __init__(self, ctx):
        self.ctx = ctx
        self.bot = ctx.bot
        self.guild = ctx.guild
        sections = [
            section(self) for section in SECTIONS
            if not section.is_for_admin or is_admin_or_creator(ctx.interaction)]
        super().__init__(ctx.author, [
            ui.Page(type(section).__name__, section.label, section.description, section.draw, section.names)
            for section in sections])
