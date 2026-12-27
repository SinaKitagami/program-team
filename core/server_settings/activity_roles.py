import discord

from core import ui
from core import util as ut
from core.card import Card
from core.server_settings.base import Section

ACTIVITY_TYPES = {
    0: "プレイ中", 1: "配信中", 2: "再生中", 3: "視聴中", 5: "競争中", 4: "カスタムステータス", -1: "不明"}


class ActivityRoles(Section):
    label = "プレイ中などの役職"
    description = "ゲームのプレイ中や配信中に付与する役職"
    names = ("playing_roles",)

    def __init__(self, screen):
        super().__init__(screen)
        self.kind = 0

    @property
    def cog(self):
        return self.bot.get_cog("ActivityRoles")

    async def draw(self):
        roles = self.cog.guild_roles.get(self.guild.id, {})
        card = Card("🎮 プレイ中などの役職", self.bot.ec)
        card.description = f"{self.bot.mention_name('settings me')}で受け取ることを選んだ人だけに、その状態の間だけ役職を付与します。"
        for kind, role_id in roles.items():
            card.add_field(ACTIVITY_TYPES.get(kind, str(kind)), f"<@&{role_id}>")
        role = self.guild.get_role(roles.get(self.kind, 0))
        card.rows += [
            ui.small("状態"),
            ui.row(ui.select(self.guarded(self._choose, "playing_roles"), "状態を選ぶ", options=[
                discord.SelectOption(
                    label=label, value=str(kind), description=self._role_name(roles.get(kind)),
                    default=kind == self.kind)
                for kind, label in ACTIVITY_TYPES.items()])),
            ui.small("付与する役職(選択を外すと、付与しません)"),
            ui.row(ui.select(
                self.guarded(self._set, "playing_roles"), "役職を選ぶ", discord.ui.RoleSelect, min_values=0,
                default_values=[role] if role else []))]
        if role is None and self.kind in roles:
            card.rows.append(ui.row(ui.button("削除された役職の設定を外す", self.guarded(self._clear, "playing_roles"))))
        return card.container()

    def _role_name(self, role_id):
        """選択肢に添える、今の役職の名前。設定していなければNone"""
        if role_id is None:
            return None
        role = self.guild.get_role(role_id)
        return ut.cut(role.name, 100) if role else "(削除された役職)"

    async def _choose(self, interaction, values):
        self.kind = int(values[0])
        await self.screen.refresh(interaction)

    async def _clear(self, interaction):
        await self._set(interaction, [])

    async def _set(self, interaction, roles):
        if roles and not ut.can_give(interaction.user, roles[0]):
            await self.done(interaction, ut.CANNOT_GIVE)
            return
        await self.cog.set_role(self.guild.id, self.kind, roles[0].id if roles else None)
        await self.done(interaction, f"変更しました。\n{ut.unassignable(roles)}".strip())
