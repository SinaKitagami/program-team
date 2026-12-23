import pytest

import harness


def test_base_cogs(bot):
    assert {f"cogs.{name}" for name in harness.BASE_COGS} <= set(bot.extensions)


@pytest.mark.parametrize("name", harness.cog_names())
async def test_load_cog(offline, name):
    await offline.load_cog(name)


async def test_slash_commands_can_be_registered(offline):
    for name in harness.cog_names():
        await offline.load_cog(name)
    tree = offline.bot.tree
    assert tree.get_commands()
    for command in tree.walk_commands():
        assert command.description, command.qualified_name
    for command in tree.get_commands():
        command.to_dict(tree)


async def test_database(bot):
    row = await bot.cursor.fetchone("SELECT COUNT(*) AS count FROM users")
    assert row["count"] == 0
