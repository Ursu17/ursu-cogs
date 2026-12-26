from __future__ import annotations

import asyncio
import io
import json
import logging
from datetime import datetime, timezone

import aiohttp
import discord
from redbot.core import Config, commands

from .api import AetherAPI, APIError
from .models import (
    MAX_BYTES, MAX_SESSIONS, INFINITE_POTIONS, ReportError, aggregate,
    duration, money, normalize_api_session, normalize_report, parse_json,
)
from .render import report_pages, safe

log = logging.getLogger("red.ursu.lootreport")


class ReportView(discord.ui.View):
    def __init__(self, pages, author_id):
        super().__init__(timeout=180)
        self.pages = pages
        self.author_id = author_id
        self.index = 0
        self.update_buttons()

    def update_buttons(self):
        self.previous.disabled = self.index == 0
        self.next_page.disabled = self.index == len(self.pages) - 1

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Folosește `lootreport show ID` pentru a naviga propria copie a raportului.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Înapoi", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction, button):
        self.index = max(0, self.index - 1)
        self.update_buttons()
        await interaction.response.edit_message(embed=discord.Embed.from_dict(self.pages[self.index]), view=self)

    @discord.ui.button(label="Înainte", style=discord.ButtonStyle.primary)
    async def next_page(self, interaction, button):
        self.index = min(len(self.pages) - 1, self.index + 1)
        self.update_buttons()
        await interaction.response.edit_message(embed=discord.Embed.from_dict(self.pages[self.index]), view=self)


class LootReport(commands.Cog):
    """Rapoarte AetherBD, istoric și statistici pentru server."""

    def __init__(self, bot):
        self.bot = bot
        self.config = Config.get_conf(self, identifier=817204692617, force_registration=True)
        self.config.register_guild(channel_id=None, enrich_prices=True, sessions=[])
        self.http = None
        self.api = None
        self.data_lock = asyncio.Lock()
        self.import_lock = asyncio.Lock()
        self.views = set()

    async def cog_load(self):
        self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))
        self.api = AetherAPI(self.api_key, self.http)

    async def cog_unload(self):
        for view in self.views:
            view.stop()
        if self.http:
            await self.http.close()

    async def api_key(self):
        return (await self.bot.get_shared_api_tokens("aetherbd")).get("api_key")

    @commands.Cog.listener()
    async def on_red_api_tokens_update(self, service_name, api_tokens):
        if service_name == "aetherbd" and self.api:
            self.api.invalidate()

    async def red_delete_data_for_user(self, *, requester, user_id):
        async with self.data_lock:
            for guild_id, settings in (await self.config.all_guilds()).items():
                sessions = settings["sessions"]
                filtered = [s for s in sessions if s["user_id"] != user_id]
                if len(filtered) != len(sessions):
                    await self.config.guild_from_id(guild_id).sessions.set(filtered)

    async def red_get_data_for_user(self, *, user_id):
        data = {}
        async with self.data_lock:
            for guild_id, settings in (await self.config.all_guilds()).items():
                own = [s for s in settings["sessions"] if s["user_id"] == user_id]
                if own:
                    data[str(guild_id)] = own
        if not data:
            return {}
        return {"lootreport.json": io.BytesIO(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))}

    async def send_report(self, destination, session, author_id):
        pages = report_pages(session)
        self.views = {view for view in self.views if not view.is_finished()}
        view = ReportView(pages, author_id)
        self.views.add(view)
        await destination.send(embed=discord.Embed.from_dict(pages[0]), view=view, allowed_mentions=discord.AllowedMentions.none())

    async def enrich(self, session, guild):
        if not await self.config.guild(guild).enrich_prices() or not await self.api_key():
            return None
        checked = {}
        for row in session["items"] + session["consumables"]:
            if row["value"] is not None or row["id"] in INFINITE_POTIONS or row["enchant"] != 0:
                continue
            if row["id"] not in checked:
                if len(checked) >= 15:
                    return "Au fost căutate maximum 15 prețuri lipsă; restul rămân necunoscute."
                try:
                    checked[row["id"]] = await self.api.lowest_price(row["id"])
                except (APIError, aiohttp.ClientError) as exc:
                    return str(exc) if isinstance(exc, APIError) else "API indisponibil; prețurile lipsă rămân necunoscute."
            price = checked[row["id"]]
            if price is not None:
                row.update(unit_price=price, value=price * row["count"], price="market_api_lowest")
        return None

    async def store(self, session, guild, author, message_id):
        async with self.data_lock:
            async with self.config.guild(guild).sessions() as sessions:
                if any(s["id"] == session["id"] for s in sessions):
                    return False
                session.update(user_id=author.id, message_id=message_id,
                               channel_id=await self.config.guild(guild).channel_id(),
                               imported_at=datetime.now(timezone.utc).isoformat())
                sessions.append(session)
                del sessions[:-MAX_SESSIONS]
        return True

    async def visible_sessions(self, ctx):
        """Keep private report channels private when commands run elsewhere."""
        result = []
        for session in await self.config.guild(ctx.guild).sessions():
            channel = ctx.guild.get_channel(session.get("channel_id"))
            if session["user_id"] == ctx.author.id or (
                channel is not None and channel.permissions_for(ctx.author).view_channel
            ):
                result.append(session)
        return result

    async def import_json(self, message, raw):
        if self.import_lock.locked():
            await message.channel.send("Procesez deja un raport. Reîncearcă în câteva secunde.")
            return
        async with self.import_lock:
            session = normalize_report(parse_json(raw))
            stored = await self.config.guild(message.guild).sessions()
            if any(s["id"] == session["id"] for s in stored):
                await message.channel.send(f"Raportul este deja salvat: `{session['id']}`.")
                return
            note = await self.enrich(session, message.guild)
            if await self.store(session, message.guild, message.author, message.id):
                await self.send_report(message.channel, session, message.author.id)
                if note:
                    await message.channel.send(note, allowed_mentions=discord.AllowedMentions.none())
            else:
                await message.channel.send("Raportul este deja salvat.")

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild is None or message.author.bot or message.webhook_id:
            return
        if await self.bot.cog_disabled_in_guild(self, message.guild):
            return
        if not await self.bot.allowed_by_whitelist_blacklist(message.author):
            return
        if message.channel.id != await self.config.guild(message.guild).channel_id():
            return
        # Commands are handled once by the command dispatcher, never by this listener.
        context = await self.bot.get_context(message)
        if context.prefix is not None:
            return
        attachments = [a for a in message.attachments if a.filename.lower().endswith(".json")]
        candidate = message.content.lstrip()
        looks_like_report = candidate.startswith(("{", "```")) and '"report"' in candidate and "AetherBD Loot Report" in candidate
        if not attachments and not looks_like_report:
            return
        perms = message.channel.permissions_for(message.guild.me)
        if not perms.send_messages:
            return
        try:
            if not perms.embed_links:
                await message.channel.send("Am nevoie de permisiunea Embed Links pentru rapoarte.")
                return
            if len(attachments) > 1:
                raise ReportError("Trimite un singur fișier .json per mesaj.")
            if attachments:
                if attachments[0].size > MAX_BYTES:
                    raise ReportError("Fișierul depășește 512 KiB.")
                raw = await attachments[0].read()
            else:
                raw = candidate
            await self.import_json(message, raw)
        except (ReportError, APIError) as exc:
            await message.channel.send(str(exc), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("LootReport: Discord rejected a file read or report response.")
        except Exception:
            log.exception("LootReport import failed")
            await message.channel.send("Importul nu a putut fi finalizat. Verifică istoricul înainte de a retrimite raportul.")

    @commands.group(name="lootreport", aliases=["lr"], invoke_without_command=True)
    @commands.guild_only()
    async def lootreport(self, ctx):
        """Import automat în canalul ales; istoric, rapoarte și statistici."""
        await ctx.send_help()

    @lootreport.command(name="channel")
    @commands.admin_or_permissions(manage_guild=True)
    async def set_channel(self, ctx, channel: discord.TextChannel):
        """Alege canalul în care botul citește rapoarte JSON."""
        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            await ctx.send("Am nevoie de View Channel, Send Messages și Embed Links în acel canal.")
            return
        await self.config.guild(ctx.guild).channel_id.set(channel.id)
        await ctx.send(f"Rapoartele JSON vor fi importate din {channel.mention}. Se păstrează ultimele {MAX_SESSIONS} de sesiuni ale serverului.")

    @lootreport.command(name="disable")
    @commands.admin_or_permissions(manage_guild=True)
    async def disable(self, ctx):
        """Oprește importul automat, fără să șteargă istoricul."""
        await self.config.guild(ctx.guild).channel_id.set(None)
        await ctx.send("Importul automat a fost oprit.")

    @lootreport.command(name="prices")
    @commands.admin_or_permissions(manage_guild=True)
    async def prices(self, ctx, enabled: bool):
        """Activează/dezactivează estimările API pentru prețurile lipsă din importurile noi."""
        await self.config.guild(ctx.guild).enrich_prices.set(enabled)
        await ctx.send("Estimările API pentru prețuri lipsă sunt " + ("activate." if enabled else "dezactivate."))

    @lootreport.command(name="settings")
    @commands.admin_or_permissions(manage_guild=True)
    async def settings(self, ctx):
        """Afișează canalul, starea API și numărul sesiunilor salvate."""
        data = await self.config.guild(ctx.guild).all()
        channel = ctx.guild.get_channel(data["channel_id"]) if data["channel_id"] else None
        await ctx.send(f"Canal: {channel.mention if channel else 'dezactivat/inexistent'}\n"
                       f"Cheie API: {'configurată' if await self.api_key() else 'lipsește'}\n"
                       f"Estimări prețuri API: {'da' if data['enrich_prices'] else 'nu'}\n"
                       f"Sesiuni: {len(data['sessions'])}/{MAX_SESSIONS}")

    @lootreport.command(name="import")
    @commands.bot_has_permissions(embed_links=True)
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def manual_import(self, ctx, *, report: str = ""):
        """Importă un JSON atașat sau text; doar în canalul de rapoarte configurat."""
        if ctx.channel.id != await self.config.guild(ctx.guild).channel_id():
            await ctx.send("Folosește canalul de rapoarte configurat de administratori.")
            return
        try:
            if ctx.message.attachments:
                if len(ctx.message.attachments) != 1:
                    raise ReportError("Atașează un singur fișier JSON.")
                attachment = ctx.message.attachments[0]
                if attachment.size > MAX_BYTES:
                    raise ReportError("Fișierul depășește 512 KiB.")
                report = await attachment.read()
            if not report:
                raise ReportError("Atașează un fișier .json sau adaugă textul JSON după comandă.")
            await self.import_json(ctx.message, report)
        except (ReportError, APIError) as exc:
            await ctx.send(str(exc), allowed_mentions=discord.AllowedMentions.none())

    @lootreport.command(name="api")
    @commands.bot_has_permissions(embed_links=True)
    @commands.cooldown(1, 30, commands.BucketType.user)
    async def api_report(self, ctx, *, family: str):
        """Afișează ultima sesiune publicată de API: [p]lr api Ursu. Nu o salvează automat."""
        family = family.strip()
        if not 1 <= len(family) <= 64:
            await ctx.send("Numele familiei trebuie să aibă între 1 și 64 de caractere.")
            return
        try:
            async with ctx.typing():
                raw = await self.api.latest(family)
                session = normalize_api_session(raw, family)
                await self.send_report(ctx, session, ctx.author.id)
            await ctx.send("Previzualizare API; nu a fost adăugată în statistici. API-ul nu furnizează zona, personajul, prețurile sau consumabilele. Istoricul salvează exporturile JSON complete, pentru a evita dublarea acelorași sesiuni din două surse.")
        except (APIError, ReportError) as exc:
            await ctx.send(str(exc), allowed_mentions=discord.AllowedMentions.none())
        except aiohttp.ClientError:
            await ctx.send("Nu mă pot conecta momentan la API-ul AetherBD.")

    @lootreport.command(name="history")
    async def history(self, ctx, member: discord.Member = None, page: int = 1):
        """Ultimele sesiuni ale unui membru (implicit: ale tale), 5 pe pagină."""
        member = member or ctx.author
        sessions = [s for s in await self.visible_sessions(ctx) if s["user_id"] == member.id]
        sessions.reverse()
        pages = max(1, (len(sessions) + 4) // 5)
        if page < 1 or page > pages:
            await ctx.send(f"Pagina trebuie să fie între 1 și {pages}.")
            return
        rows = sessions[(page - 1) * 5:page * 5]
        if not rows:
            await ctx.send("Nu există sesiuni salvate pentru acest membru.")
            return
        lines = [f"**{safe(member.display_name)}** • pagina {page}/{pages}"]
        for s in rows:
            lines.append(f"`{s['id']}` · {safe(s['date'], 30)}\n{safe(s['zone'], 70)} · {duration(s['seconds'])}")
        await ctx.send("\n\n".join(lines), allowed_mentions=discord.AllowedMentions.none())

    @lootreport.command(name="show")
    @commands.bot_has_permissions(embed_links=True)
    async def show(self, ctx, report_id: str):
        """Deschide un raport salvat, folosind ID-ul din istoric."""
        sessions = await self.visible_sessions(ctx)
        session = next((s for s in sessions if s["id"] == report_id), None)
        if session is None:
            await ctx.send("Raportul nu există în istoricul acestui server.")
            return
        await self.send_report(ctx, session, ctx.author.id)

    @lootreport.command(name="stats")
    async def stats(self, ctx, member: discord.Member = None):
        """Statistici pentru un membru; implicit, ale tale. Rate ponderate după durată."""
        member = member or ctx.author
        sessions = [s for s in await self.visible_sessions(ctx) if s["user_id"] == member.id]
        await self.send_stats(ctx, sessions, safe(member.display_name))

    @lootreport.command(name="serverstats")
    async def serverstats(self, ctx):
        """Statistici agregate pentru sesiunile păstrate pe acest server."""
        await self.send_stats(ctx, await self.visible_sessions(ctx), "Server (sesiuni accesibile)")

    async def send_stats(self, ctx, sessions, title):
        t = aggregate(sessions)
        await ctx.send(f"**{title} — Loot Report**\n"
                       f"Sesiuni păstrate: **{t['count']}** · timp total **{duration(t['seconds'])}**\n"
                       f"Loot evaluat: **{money(t['gross'])}** · **{money(t['per_hour'])}/oră**\n"
                       f"Sold după costurile cunoscute: **{money(t['net'])}** · **{money(t['net_per_hour'])}/oră**\n"
                       f"Sesiuni cu evaluare incompletă: **{t['partial']}**. Fără taxe de piață; poțiunile infinite sunt excluse.\n"
                       "Sursa: rapoarte importate de utilizatori, neverificate de API.",
                       allowed_mentions=discord.AllowedMentions.none())

    @lootreport.command(name="delete")
    async def delete(self, ctx, report_id: str):
        """Șterge o sesiune proprie; administratorii pot șterge orice sesiune a serverului."""
        is_admin = await self.bot.is_admin(ctx.author) or ctx.author.guild_permissions.manage_guild or await self.bot.is_owner(ctx.author)
        async with self.data_lock:
            async with self.config.guild(ctx.guild).sessions() as sessions:
                target = next((s for s in sessions if s["id"] == report_id), None)
                if target is None:
                    result = "Raportul nu există."
                elif target["user_id"] != ctx.author.id and not is_admin:
                    result = "Poți șterge doar propriile sesiuni."
                else:
                    sessions.remove(target)
                    result = "Sesiunea a fost ștearsă din istoric. Mesajele deja publicate în Discord rămân în canal."
        await ctx.send(result)

    @lootreport.command(name="forget")
    async def forget(self, ctx, confirm: bool = False):
        """Șterge propriul istoric pe acest server: [p]lr forget true."""
        if not confirm:
            await ctx.send(f"Pentru ștergerea propriului istoric pe acest server: `{ctx.clean_prefix}lr forget true`.")
            return
        async with self.data_lock:
            async with self.config.guild(ctx.guild).sessions() as sessions:
                sessions[:] = [s for s in sessions if s["user_id"] != ctx.author.id]
        await ctx.send("Istoricul tău de pe acest server a fost șters. Mesajele publicate în Discord nu sunt șterse.")
