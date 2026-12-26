from .lootreport import LootReport

__red_end_user_data_statement__ = (
    "Stores Discord user IDs, source message IDs, declared game family/character names, "
    "and normalized loot session statistics per server (up to 500 sessions). "
    "Users can delete their history with lootreport forget; Red data deletion is supported. "
    "API credentials use Red's shared API token storage."
)


async def setup(bot):
    await bot.add_cog(LootReport(bot))
