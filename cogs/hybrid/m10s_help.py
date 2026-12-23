# -*- coding: utf-8 -*-

import discord
from discord.ext import commands

import json

from discord import app_commands


import m10s_util as ut




class bot_help(commands.Cog):

    def __init__(self, bot):
        self.bot = bot
        bot.remove_command('help')

    @commands.hybrid_command(description="Botのヘルプを表示します。")
    @app_commands.describe(rcmd="詳細表示するコマンド")
    @commands.bot_has_permissions(embed_links=True, external_emojis=True, add_reactions=True)
    @app_commands.checks.bot_has_permissions(embed_links=True, external_emojis=True, add_reactions=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def help(self, ctx, rcmd:str=None):
        e = discord.Embed(title="思惟奈ちゃんの使い方", description="基本的に、`/`を入力すると出てくる候補にあるコマンドのうち、思惟奈ちゃんのアイコンが表示されている物がすべてです。", color=self.bot.ec)
        e.add_field(name="グローバルチャットのバッジ", value="🌠:チーム☆思惟奈ちゃんメンバー\n💠:認証済みアカウント\n🔗パートナーサーバーオーナー\n🔧:グローバルチャットモデレーター\n🌟:スターユーザー(アカウント作成日制限を受けないユーザー)\n🔔:アルファテスター(一部機能の先行体験)\n🎫:有料支援者バッジ")
        e.add_field(name="思惟奈ちゃんサポートサーバー", value="https://discord.gg/VuutxFDens", inline=False)
        e.add_field(name="思惟奈ちゃんを支援する", value="https://linktr.ee/sina_chan", inline=False)
        await ctx.send(embed =e)

    @commands.command(hidden=True)
    @commands.is_owner()
    async def help_generate(self, ctx):
        self.bot.tmp_helps = {}

        def check_c(c):
            if isinstance(c, commands.HybridGroup):
                self.bot.tmp_helps[c.qualified_name] = {
                    "type":1,
                    "title":f"{c.name}について",
                    "description":c.description,
                    "call":{
                        "main":f"{c.name}",
                        "aliases":f"`{'`,`'.join(c.aliases) or 'なし'}`",
                        "args":[f"引数:{v}" for k,v in c.clean_params.items()]
                    },
                    "group":c.full_parent_name,
                    "only_prefix":False
                    }
                for sc in c.commands:
                    check_c(sc)
            elif isinstance(c, commands.Group):
                for sc in c.commands:
                    check_c(sc)
            elif isinstance(c, commands.HybridCommand):
                self.bot.tmp_helps[c.qualified_name]={
                    "type":0,
                    "title":f"{c.name}について",
                    "description":c.description,
                    "call":{
                        "main":f"{c.name}",
                        "aliases":f"`{'`,`'.join(c.aliases) or 'なし'}`",
                        "args":[f"引数:{v}" for k,v in c.clean_params.items()]
                    },
                    "group":c.full_parent_name,
                    "only_prefix":False
                    }
            elif isinstance(c, commands.Command):
                self.bot.tmp_helps[c.qualified_name]={"type":0,"title":f"{c.name}について","description":c.description,"call":{"main":f"{c.name}","aliases":f"`{'`,`'.join(c.aliases) or 'なし'}`","args":[f"引数:{v}" for k,v in c.clean_params.items()]},"group":c.full_parent_name,"only_prefix":True}

        for c in self.bot.commands:
            check_c(c)
        with open("nhelp.json",mode="w") as f:
            json.dump(self.bot.tmp_helps,f)
            
async def setup(bot):
    await bot.add_cog(bot_help(bot))