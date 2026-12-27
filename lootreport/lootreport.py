from __future__ import annotations

import asyncio
import io
import json
import logging
import re
from urllib.parse import urlsplit

import aiohttp
import discord
from redbot.core import Config, commands

from .models import MAX_BYTES, ReportError, normalize_report, parse_json, looks_like_report
from .report_card import render_report_png

log = logging.getLogger("red.ursu.lootreport")
GUILD_ID = 1284265811648970824
SITE = "https://anomaly.twilightparadox.com"
INTERNAL = "http://127.0.0.1:8787"


class SiteError(Exception):
    pass


class LootReport(commands.Cog):
    """Automatic AetherBD reports with a private Discord-authenticated website."""

    def __init__(self, bot):
        self.bot = bot
        self.config = Config.get_conf(self, identifier=817204692617, force_registration=True)
        self.config.register_guild(channel_id=None, sessions=[], pending=[])
        self.http = None
        self.retry_task = None
        self.import_lock = asyncio.Lock()

    async def cog_load(self):
        self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8))
        self.retry_task = asyncio.create_task(self.retry_pending())

    async def cog_unload(self):
        if self.retry_task:
            self.retry_task.cancel()
            await asyncio.gather(self.retry_task, return_exceptions=True)
        if self.http:
            await self.http.close()

    async def site_request(self, method, path, *, payload=None, params=None):
        token = (await self.bot.get_shared_api_tokens("anomaly")).get("api_key")
        if not token:
            raise SiteError("The Anomaly website key is not configured.")
        try:
            async with self.http.request(method, INTERNAL + path, json=payload, params=params,
                                         headers={"Authorization": "Bearer " + token}, allow_redirects=False) as response:
                if response.status not in (200, 201):
                    raise SiteError("Website request failed (HTTP %s)." % response.status)
                return await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            raise SiteError("Website unavailable; the report remains queued.") from exc

    async def send_report(self, destination, session, url):
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc != 'anomaly.twilightparadox.com' or not re.fullmatch('/reports/[a-f0-9]{32}', parsed.path):
            raise SiteError('Invalid report URL returned by website.')
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="View full report", style=discord.ButtonStyle.link, url=url))
        png = await asyncio.to_thread(render_report_png, session)
        attachment = discord.File(io.BytesIO(png), filename=f"report-{session['id']}.png")
        return await destination.send(file=attachment, view=view,
                                      allowed_mentions=discord.AllowedMentions.none())

    async def process_pending(self, guild):
        # Caller holds import_lock. Queue writes are durable before the source message is deleted.
        queue = await self.config.guild(guild).pending()
        for entry in list(queue):
            channel = guild.get_channel(entry['channel_id'])
            if channel is None:
                continue
            perms = channel.permissions_for(guild.me)
            if not (perms.send_messages and perms.attach_files):
                continue
            session = normalize_report(entry['report'])
            result = await self.site_request('POST', '/api/reports', payload={
                'guild_id': str(guild.id), 'user_id': str(entry['user_id']), 'report': entry['report']})
            if not result.get('published') and not entry.get('posted'):
                await self.send_report(channel, session, result['url'])
                entry['posted'] = True
                await self.config.guild(guild).pending.set(queue)
            await self.site_request('POST', '/api/published', payload={'guild_id': str(guild.id), 'report_id': session['id']})
            queue.remove(entry)
            await self.config.guild(guild).pending.set(queue)

    async def import_json(self, message, raw):
        if message.guild.id != GUILD_ID:
            return
        report = parse_json(raw)
        session = normalize_report(report)
        if len(json.dumps(report).encode()) > MAX_BYTES:
            raise ReportError('Report too large after JSON normalization.')
        async with self.import_lock:
            queue = await self.config.guild(message.guild).pending()
            if not any(row['report_id'] == session['id'] for row in queue):
                if len(queue) >= 200:
                    raise SiteError('Report queue full; check the website service.')
                queue.append({'report_id': session['id'], 'report': report, 'user_id': message.author.id,
                              'channel_id': message.channel.id, 'posted': False})
                await self.config.guild(message.guild).pending.set(queue)
            await self.process_pending(message.guild)

    async def retry_pending(self):
        await self.bot.wait_until_red_ready()
        while True:
            try:
                guild = self.bot.get_guild(GUILD_ID)
                if guild:
                    async with self.import_lock:
                        if await self.config.guild(guild).pending():
                            await self.process_pending(guild)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning('Anomaly pending reports could not be delivered; retrying in 30 seconds.')
            await asyncio.sleep(30)

    async def red_delete_data_for_user(self, *, requester, user_id):
        async with self.import_lock:
            await self.site_request('DELETE', f'/api/users/{user_id}', params={'guild_id': str(GUILD_ID)})
            for guild_id, settings in (await self.config.all_guilds()).items():
                for field in ('sessions', 'pending'):
                    filtered = [s for s in settings.get(field, []) if s['user_id'] != user_id]
                    await getattr(self.config.guild_from_id(guild_id), field).set(filtered)

    async def red_get_data_for_user(self, *, user_id):
        async with self.import_lock:
            reports = await self.site_request('GET', f'/api/users/{user_id}', params={'guild_id': str(GUILD_ID)})
            data = {'website': reports, 'local': {}}
            for guild_id, settings in (await self.config.all_guilds()).items():
                own = [s for field in ('sessions', 'pending') for s in settings.get(field, []) if s['user_id'] == user_id]
                if own:
                    data['local'][str(guild_id)] = own
        return {'lootreport.json': io.BytesIO(json.dumps(data, ensure_ascii=False, indent=2).encode())}

    async def delete_invalid(self, message):
        """Remove a rejected report silently; never post error/status replies."""
        try:
            await message.delete()
        except discord.NotFound:
            pass
        except discord.HTTPException:
            log.warning("LootReport: could not delete rejected report; check Manage Messages.")

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild is None:
            return
        if await self.bot.cog_disabled_in_guild(self, message.guild):
            return
        if message.channel.id != await self.config.guild(message.guild).channel_id():
            return
        # Preserve our PNG reports and legacy embeds; other bots remain forbidden.
        if message.author.id == self.bot.user.id and not message.webhook_id:
            if any(re.fullmatch(r"report-[a-f0-9]{20}\.png", a.filename) for a in message.attachments):
                return
            if any(embed.title == "AetherBD • Loot Report" for embed in message.embeds):
                return
        if message.author.bot or message.webhook_id:
            await self.delete_invalid(message)
            return
        if not await self.bot.allowed_by_whitelist_blacklist(message.author):
            await self.delete_invalid(message)
            return
        context = await self.bot.get_context(message)
        if context.prefix is not None:
            await self.delete_invalid(message)
            return
        attachments = [a for a in message.attachments if a.filename.lower().endswith((".json", ".txt"))]
        candidate = message.content.lstrip()
        if not attachments and not looks_like_report(candidate):
            await self.delete_invalid(message)
            return
        try:
            if getattr(message, "stickers", None) or len(message.attachments) != len(attachments):
                raise ReportError("Canalul acceptă doar rapoarte.")
            if len(attachments) > 1:
                raise ReportError("Trimite un singur fișier .json sau .txt per mesaj.")
            if attachments:
                if attachments[0].size > MAX_BYTES:
                    raise ReportError("Fișierul depășește 512 KiB.")
                raw = await attachments[0].read()
                if attachments[0].filename.lower().endswith(".txt") and not looks_like_report(raw):
                    return
            else:
                raw = candidate
            await self.import_json(message, raw)
        except ReportError:
            pass
        except SiteError as exc:
            log.warning("LootReport: %s", exc)
        except discord.HTTPException:
            log.warning("LootReport: Discord rejected a file read or report response.")
        except Exception:
            log.exception("LootReport import failed")
        finally:
            # Every submitted report is removed, whether posted or rejected.
            await self.delete_invalid(message)

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        # Ignore embed-only updates; recheck edited text/files so valid posts
        # cannot later be replaced with chat or unrelated attachments.
        if before.content != after.content or before.attachments != after.attachments:
            await self.on_message(after)


    async def cog_before_invoke(self, ctx):
        if ctx.guild and ctx.channel.id == await self.config.guild(ctx.guild).channel_id():
            raise commands.CheckFailure('Use configuration commands outside the reports channel.')

    async def cog_command_error(self, ctx, error):
        if ctx.guild and ctx.channel.id == await self.config.guild(ctx.guild).channel_id():
            return
        await ctx.send('Unable to run this command. Check permissions and command arguments.')

    @commands.group(name="lootreport", aliases=["lr"], invoke_without_command=True)
    @commands.guild_only()
    async def lootreport(self, ctx):
        """Automatic report uploads. Run configuration commands outside the report channel."""
        await ctx.send_help()

    @lootreport.command(name="channel")
    @commands.admin_or_permissions(administrator=True)
    async def set_channel(self, ctx, channel: discord.TextChannel):
        """Select the reports-only channel."""
        if ctx.guild.id != GUILD_ID:
            await ctx.send("This website is configured for a different Discord server.")
            return
        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.attach_files and perms.manage_messages):
            await ctx.send("I need View Channel, Send Messages, Attach Files and Manage Messages.")
            return
        await self.config.guild(ctx.guild).channel_id.set(channel.id)
        await ctx.send(f"Reports channel: {channel.mention}")

    @lootreport.command(name="disable")
    @commands.admin_or_permissions(administrator=True)
    async def disable(self, ctx):
        """Stop accepting new reports. Existing queued reports still retry."""
        await self.config.guild(ctx.guild).channel_id.set(None)
        await ctx.send("New automatic imports disabled. Pending reports will still be delivered.")

    @lootreport.command(name="settings")
    @commands.admin_or_permissions(administrator=True)
    async def settings(self, ctx):
        """Check website connectivity and pending uploads."""
        settings = await self.config.guild(ctx.guild).all()
        try:
            await self.site_request('GET', '/api/status')
            status = 'connected'
        except SiteError:
            status = 'unavailable or key missing'
        await ctx.send(f"Website: {status}\nPending uploads: {len(settings['pending'])}\n{SITE}")

    @lootreport.command(name="history", aliases=["stats", "serverstats"])
    async def history(self, ctx):
        """Open report history and statistics on the website."""
        await ctx.send(SITE, allowed_mentions=discord.AllowedMentions.none())

    @lootreport.command(name="delete")
    async def delete(self, ctx):
        """Administrators delete reports from the website after Discord sign-in."""
        if ctx.author.guild_permissions.administrator:
            await ctx.send(f"Open the report and use Delete report: {SITE}")
