import discord

from core import ui
from core import util as ut
from core.card import Card
from core.server_settings.base import Section, is_admin_or_creator
from core.server_settings.basics import FEATURE_LOCKS
from core.server_settings.custom_commands import MAX_COMMANDS

LOCK_GROUPS = (
    ("音楽", ("music",)),
    ("ゲームとレベル", ("fortune", "game", "level", "level_manage", "mee6_levels")),
    ("情報と検索", ("information", "search")),
    ("設定", ("settings", "rolepanel", "authsetting", "delmsgs", "create_role_emoji", "shortcut")),
    ("そのほか", None),
)


class CommandLocks(Section):
    label = "コマンドの制限"
    description = "メンバーに使わせないコマンド"
    names = ("comlock",)
    is_for_admin = False

    async def _locks(self):
        return [name for name in (await self.settings())["lockcom"] if name not in FEATURE_LOCKS]

    async def draw(self):
        self._shown = locks = list(dict.fromkeys(await self._locks()))
        card = Card("🔒 コマンドの制限", self.bot.ec)
        card.description = "選んだコマンドを、管理者以外が使えないようにします。"
        card.add_field("制限しているコマンド", ut.join_within(
            (f"`{name}` " for name in locks), 1000, "など") or None)
        if is_admin_or_creator(self.screen.ctx.interaction):
            card.rows += ui.select_rows(self._guarded(self._remove), "制限を解除する", [
                discord.SelectOption(label=ut.cut(name, 100).strip() or "(名前なし)", value=str(number))
                for number, name in enumerate(locks)][:MAX_COMMANDS], is_multiple=True)
            card.rows.append(ui.row(ui.button("制限を追加", self._guarded(self._ask), ui.Style.primary)))
        return card.container()

    def _guarded(self, run):
        return self.guarded(run, "comlock", is_admin_or_creator)

    def _options(self, roots, names):
        """そのコマンドの下で、制限できる名前。グループの名前を選ぶと、中のコマンドを全部止める"""
        found = {}
        for command in self.bot.tree.walk_commands():
            if ut.is_allowed not in getattr(command, "checks", (ut.is_allowed,)):
                continue
            root = (command.root_parent or command).name
            is_here = root in roots if roots else root not in names
            if is_here and root != "manage":
                found.setdefault(command.name, command.qualified_name)
        return [discord.SelectOption(label=f"/{path}", value=name) for name, path in sorted(
            found.items(), key=lambda item: item[1])][:ui.SELECT_LIMIT]

    async def _ask(self, interaction):
        names = {name for _label, roots in LOCK_GROUPS for name in roots or ()}
        groups = [(label, self._options(roots, names)) for label, roots in LOCK_GROUPS]
        await interaction.response.send_modal(ui.Form("制限するコマンド", self._guarded(self._add), **{
            f"group{number}": ui.pick_input(
                label, discord.ui.Select, required=False, min_values=0, max_values=len(options), options=options)
            for number, (label, options) in enumerate(groups) if options}))

    async def _add(self, interaction, **groups):
        chosen = [name for names in groups.values() for name in names]
        async with self.edit("lockcom") as locks:
            locks += [name for name in dict.fromkeys(chosen) if name not in locks]
        await self.done(interaction)

    async def _remove(self, interaction, values):
        names = {self._shown[int(value)] for value in values}
        async with self.edit("lockcom") as locks:
            locks[:] = [name for name in locks if name not in names]
        await self.done(interaction)
