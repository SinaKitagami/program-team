import discord

from core import ids, ui
from core.card import Card
from core.server_settings.base import MESSAGE_LIMIT, TEXT_CHANNELS, Section, is_admin_or_creator

MESSAGE_KINDS = {"welcome": "参加したとき", "cu": "退出したとき"}
CHANNEL = "channel"
MESSAGE_TARGETS = {"sysch": "システムメッセージのチャンネル", CHANNEL: "下で選ぶチャンネル", "dm": "本人へのDM"}
WORDS_GUIDE = (
    "{}は名前、{mention}はメンション、{server}はサーバー名、{count}は人数に置き換わります。空にすると送りません。")


def target_of(task):
    """送信先の種類。チャンネルを選んだものは、前の版でも送れるようにsyschと一緒に保存してある"""
    return CHANNEL if task.get("channel") else task.get("sendto") or "sysch"


def target_text(task):
    kind = target_of(task)
    return f"<#{task['channel']}>" if kind == CHANNEL else MESSAGE_TARGETS.get(kind, "不明")


class ActionMessages(Section):
    label = "参加と退出のメッセージ"
    description = "メンバーが参加、退出したときに送る文章"
    names = ("set_action_msg", "settings")
    is_for_admin = False

    async def draw(self):
        saved = (await self.settings())["jltasks"]
        card = Card("👋 参加と退出のメッセージ", self.bot.ec)
        for when, label in MESSAGE_KINDS.items():
            task = saved.get(when) or {}
            if task.get("content"):
                card.add_field(label, f"\n{task['content']}\n-# 送信先:{target_text(task)}")
            else:
                card.add_field(label, "送りません")
        if is_admin_or_creator(self.screen.ctx.interaction):
            card.rows.append(ui.row(*(
                ui.button(f"「{label}」を変える", self._guarded(self._opener(when)))
                for when, label in MESSAGE_KINDS.items())))
        return card.container()

    def _guarded(self, run):
        return self.guarded(run, "set_action_msg", lambda interaction: interaction.user.id == ids.CREATOR or (
            interaction.channel.permissions_for(interaction.user).administrator))

    def _opener(self, when):
        async def ask(interaction):
            task = (await self.settings())["jltasks"].get(when) or {}
            await open_form(
                interaction, task.get("content"), target_of(task), self.guild.get_channel(task.get("channel") or 0))

        async def open_form(interaction, written, target, current=None):
            async def save(interaction, content, sendto, channel):
                if channel and channel[0].id != getattr(current, "id", None) and sendto == target:
                    sendto = CHANNEL
                made = {"content": content or None, "sendto": sendto}
                if sendto == CHANNEL:
                    if not channel:
                        await ui.ask_again(
                            interaction, "送信先のチャンネルを選んでください。",
                            lambda pressed: open_form(pressed, content, sendto))
                        return
                    made.update(sendto="sysch", channel=channel[0].id)
                async with self.edit("jltasks") as saved:
                    saved[when] = made
                await self.done(interaction)
            await interaction.response.send_modal(ui.Form(
                f"{MESSAGE_KINDS[when]}のメッセージ", self._guarded(save),
                content=ui.text_input(
                    "文章", description=WORDS_GUIDE, is_long=True,
                    required=False, default=written, max_length=MESSAGE_LIMIT),
                sendto=ui.pick_input("送信先", discord.ui.RadioGroup, options=[
                    discord.RadioGroupOption(label=label, value=value, default=value == target)
                    for value, label in MESSAGE_TARGETS.items()]),
                channel=ui.pick_input(
                    "送信先のチャンネル", discord.ui.ChannelSelect, required=False, channel_types=TEXT_CHANNELS,
                    default_values=[current] if current else [])))
        return ask
