import discord
from datetime import datetime, timezone
from redbot.core import commands, Config
from redbot.core.i18n import Translator, cog_i18n

_ = Translator("JoinLeave", __file__)

@cog_i18n(_)
class JoinLeave(commands.Cog):
    """Join/Leave events"""


    MESSAGES = {
        "ro": {
            "joined": "{name} a intrat pe serverul de Discord",
            "left": "{name} a părăsit serverul de Discord",
            "members": "Membri:",
            "created": "Cont creat la:",
            "age": "{date} (acum {days} zile)",
            "new": "⚠️ Cont nou!",
            "new_details": "Contul are doar {days} zile.",
            "roles": "Roluri:",
            "no_roles": "Niciun rol",
            "id": "ID utilizator: {id}",
            "saved": "Limba mesajelor JoinLeave este acum română.",
            "invalid": "Limbă invalidă. Folosește `ro` sau `en`.",
        },
        "en": {
            "joined": "{name} joined the Discord server",
            "left": "{name} left the Discord server",
            "members": "Members:",
            "created": "Account created on:",
            "age": "{date} ({days} days ago)",
            "new": "⚠️ New account!",
            "new_details": "The account is only {days} days old.",
            "roles": "Roles:",
            "no_roles": "No roles",
            "id": "User ID: {id}",
            "saved": "JoinLeave messages are now in English.",
            "invalid": "Invalid language. Use `ro` or `en`.",
        },
    }

    @classmethod
    def messages(cls, language):
        return cls.MESSAGES.get(language, cls.MESSAGES["ro"])

    def __init__(self, bot):
        self.bot = bot
        self.config = Config.get_conf(self, identifier=1234567890)
        default_guild = {
            "welcome_channel": None,
            "farewell_channel": None,
            "language": "ro",
        }
        self.config.register_guild(**default_guild)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        data = await self.config.guild(member.guild).all()
        text = self.messages(data.get("language", "ro"))
        channel_id = data["welcome_channel"]
        if channel_id is None:
            return
        channel = member.guild.get_channel(channel_id)
        if not channel:
            return
        timestamp = datetime.now(timezone.utc)
        created_at = member.created_at.astimezone(timezone.utc)
        days_since_creation = (timestamp - created_at).days
        user_created = member.created_at.strftime("%Y-%m-%d, %H:%M")
        created_on = text["age"].format(date=user_created, days=days_since_creation)
        embed = discord.Embed(
            description=f"{member.mention} ({member.name})",
            timestamp=member.joined_at or timestamp,
            color=discord.Color.green())
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_author(name=text["joined"].format(name=member.name), icon_url=member.display_avatar.url)
        embed.add_field(name=text["members"], value=str(member.guild.member_count), inline=True)
        embed.add_field(name=text["created"], value=created_on)
        if days_since_creation < 7:
            embed.add_field(name="⚠️ Cont nou!", value=text["new_details"].format(days=days_since_creation), inline=False)
        embed.set_footer(text=text["id"].format(id=member.id))
        await channel.send(embed=embed)

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        data = await self.config.guild(member.guild).all()
        text = self.messages(data.get("language", "ro"))
        channel_id = data["farewell_channel"]
        if channel_id is None:
            return
        channel = member.guild.get_channel(channel_id)
        if not channel:
            return
        timestamp = datetime.now(timezone.utc)
        created_at = member.created_at.astimezone(timezone.utc)
        days_since_creation = (timestamp - created_at).days
        user_created = member.created_at.strftime("%Y-%m-%d, %H:%M")
        created_on = text["age"].format(date=user_created, days=days_since_creation)
        roles = [r.mention for r in member.roles if r != member.guild.default_role]
        if roles:
            roles_value = ""
            for mention in roles:
                if len(roles_value) + len(mention) + 2 > 1024:
                    roles_value += "..."
                    break
                roles_value += mention + ", "
            roles_value = roles_value.rstrip(", ")
        else:
            roles_value = text["no_roles"]
        embed = discord.Embed(
            description=f"{member.mention} ({member.name})",
            timestamp=datetime.now(timezone.utc),
            color=discord.Color.red())
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_author(name=f"{member.name} a părăsit serverul de discord", icon_url=member.display_avatar.url)
        embed.add_field(name=text["members"], value=str(member.guild.member_count), inline=True)
        embed.add_field(name=text["created"], value=created_on)
        embed.add_field(name=text["roles"], value=roles_value, inline=False)
        embed.set_footer(text=text["id"].format(id=member.id))
        await channel.send(embed=embed)

    @commands.group()
    @commands.guild_only()
    async def joinleave(self, ctx):
        """Comenzi pentru evenimentele de intrare/ieșire"""
        pass

    @joinleave.command(name="language", aliases=["lang", "limba"])
    @commands.has_permissions(administrator=True)
    async def set_language(self, ctx, language: str = None):
        """Set ro/en, or omit the language to toggle Romanian/English."""
        settings = self.config.guild(ctx.guild)
        current = await settings.language()
        if language is None:
            language = "en" if current == "ro" else "ro"
        else:
            language = language.strip().lower()
        if language not in self.MESSAGES:
            await ctx.send(self.messages(current)["invalid"])
            return
        await settings.language.set(language)
        await ctx.send(self.messages(language)["saved"])

    @joinleave.command(name="setchannel")
    @commands.has_permissions(administrator=True)
    async def set_channel(self, ctx, event: str, channel: discord.TextChannel):
        """Configurează canalul pentru evenimentul specificat (intrare/ieșire)"""
        if event.lower() not in ["in", "out"]:
            await ctx.send(_("Tipul canalului este invalid. Folosește \"in\" sau \"out\"."))
            return

        event = event.lower()
        settings = self.config.guild(ctx.guild)

        if event == "in":
            await settings.welcome_channel.set(channel.id)
            await ctx.send(_("Canalul pentru evenimentul de intrare a fost configurat."))
        elif event == "out":
            await settings.farewell_channel.set(channel.id)
            await ctx.send(_("Canalul pentru evenimentul de ieșire a fost configurat."))


    @joinleave.command(name="resetchannel")
    @commands.has_permissions(administrator=True)
    async def reset_channel(self, ctx, event: str):
        """Resetează canalul pentru evenimentul specificat (intrare/ieșire)"""
        if event.lower() not in ["in", "out"]:
            await ctx.send(_("Tipul canalului este invalid. Folosește \"in\" sau \"out\"."))
            return

        event = event.lower()
        settings = self.config.guild(ctx.guild)

        if event == "in":
            await settings.welcome_channel.set(None)
            await ctx.send(_("Canalul pentru evenimentul de intrare a fost resetat."))
        elif event == "out":
            await settings.farewell_channel.set(None)
            await ctx.send(_("Canalul pentru evenimentul de ieșire a fost resetat."))

