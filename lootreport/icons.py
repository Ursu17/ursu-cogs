"""Official wiki icon catalog, loaded independently of imports."""
import asyncio
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

WIKI = "https://wiki.aetherbd.cc"
PAGES = ("/grind-spots/", "/currencies/", "/rare-materials/")

def trusted_icon(value):
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value)
        if (url.scheme == "https" and url.hostname in {"wiki.aetherbd.cc", "cdn.aetherbd.cc"}
                and not url.username and not url.password and url.port in (None, 443)):
            return value
    except ValueError:
        pass
    return None

class IconParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.icons = {}
        self.depth = 0
        self.name_depth = None
        self.name = []
        self.src = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "span" and not self.depth and "it" in classes:
            self.depth, self.name, self.src = 1, [], None
            return
        if self.depth and tag == "span":
            self.depth += 1
            if "nm" in classes:
                self.name_depth = self.depth
        if self.depth and tag == "img":
            self.src = trusted_icon(urljoin(WIKI + "/grind-spots/", attrs.get("src", "")))

    def handle_data(self, data):
        if self.name_depth is not None:
            self.name.append(data)

    def handle_endtag(self, tag):
        if tag != "span" or not self.depth:
            return
        if self.depth == self.name_depth:
            self.name_depth = None
        self.depth -= 1
        if not self.depth and self.src and self.name:
            self.icons["".join(self.name).strip().casefold()] = self.src

class ItemIcons:
    def __init__(self, http, api):
        self.http, self.api = http, api
        self.by_name, self.by_id = {}, {}
        self.refresh_at = 0
        self.lock = asyncio.Lock()
        self.task = None

    def start(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.refresh())

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def refresh(self):
        async with self.lock:
            if time.monotonic() < self.refresh_at:
                return
            success = False
            for path in PAGES:
                try:
                    async with self.http.get(WIKI + path, allow_redirects=False, timeout=8) as response:
                        if response.status != 200:
                            continue
                        chunks, size = [], 0
                        async for chunk in response.content.iter_chunked(65536):
                            size += len(chunk)
                            if size > 3 * 1024 * 1024:
                                raise ValueError("Icon catalog too large")
                            chunks.append(chunk)
                        parser = IconParser()
                        parser.feed(b"".join(chunks).decode("utf-8"))
                        self.by_name.update(parser.icons)
                        success = success or bool(parser.icons)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    continue
            self.refresh_at = time.monotonic() + (86400 if success else 300)

    def cached(self, rows):
        return {row["id"]: icon for row in rows
                if (icon := self.by_id.get(row["id"]) or self.by_name.get(row["name"].casefold()))}

    async def resolve(self, rows):
        known = self.cached(rows)
        if len(known) == len({row['id'] for row in rows}):
            return known
        self.start()
        if self.task:
            await asyncio.shield(self.task)
        known = self.cached(rows)
        for row in rows:
            if row["id"] in known or row["id"] in self.by_id:
                continue
            try:
                icon = await self.api.item_icon(row["id"])
                self.by_id[row["id"]] = trusted_icon(icon)
            except asyncio.CancelledError:
                raise
            except Exception:
                break
        if len(self.by_id) > 2000:
            self.by_id.clear()
        return self.cached(rows)
