from .lootreport import LootReport

__red_end_user_data_statement__ = 'Stores full uploaded reports and uploader Discord IDs in MariaDB, with a durable local retry queue of up to 200 reports. Existing legacy sessions remain in Red Config. Website reports are visible to guild members and removable by administrators. Red personal-data export and deletion also include website records and pending uploads. API credentials use Red shared tokens.'

async def setup(bot):
    await bot.add_cog(LootReport(bot))
