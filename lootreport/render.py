"""English summary and native Discord item cards."""
import re
from .models import duration, money, totals

ITEMS_PER_PAGE = 6

def safe(value, limit=120):
    value = str(value).replace("@", "＠").replace("\n", " ").replace("\r", " ")
    return re.sub(r"([\\`*_~|<>\[\]])", r"\\\1", value)[:limit]

def field(name, value, inline=True):
    return {"name": str(name)[:256], "value": str(value)[:1024] or "—", "inline": inline}

def report_pages(session):
    t = totals(session)
    summary = {
        "title": "AetherBD • Loot Report",
        "description": f"**{safe(session['family'])}** • {safe(session['character'])} • {safe(session['class'])}\n"
                       f"{safe(session['zone'])} · {safe(session['zone_name'])}\n{safe(session['date'])}",
        "color": 0xD5A744,
        "footer": {"text": f"Report • {session['id']}"},
        "fields": [
            field("Total time", duration(session["seconds"])),
            field("Active / idle", f"{duration(session['active_seconds'])} / {duration(session['idle_seconds'])}"),
            field("Total loot", f"{money(t['gross'])} silver"),
            field("Loot / hour", f"{money(t['per_hour'])} silver"),
            field("Consumables", f"{money(t['cost'])} silver"),
            field("Profit / hour", f"{money(t['net'])} / {money(t['net_per_hour'])}"),
        ],
    }
    if session["kills"] is not None:
        summary["fields"].extend([
            field("Kills / hour", f"{session['kills']:,} / {session['kills'] * 3600 / session['seconds']:,.0f}"),
            field("Deaths", session["deaths"]),
            field("AP / AAP / DP", " / ".join(str(session["gear"][k]) for k in ("ap", "aap", "dp"))),
            field("DPS combat / total", f"{money(session['damage']['combatDps'])} / {money(session['damage']['timerDps'])}"),
            field("Average drop rate", f"{session['drop_rate']:g}%"),
            field("Agris used", f"{session['agris_used']:,}"),
        ])
    pages = [summary]
    rows = sorted(session["items"], key=lambda row: row["value"] or 0, reverse=True)
    for offset in range(0, len(rows), ITEMS_PER_PAGE):
        pages.append({"title": "Drops", "_items": rows[offset:offset + ITEMS_PER_PAGE],
                      "footer": {"text": f"Report • {session['id']}"}, "color": 0xD5A744})
    return pages

def page_embeds(page, icons=None):
    if "_items" not in page:
        return [page]
    icons = icons or {}
    embeds = []
    for index, row in enumerate(page["_items"]):
        value = row["value"] or 0
        unit = row.get("unit_price")
        if unit is None:
            unit = value / row["count"] if row["count"] else 0
        card = {"color": page["color"],
                "fields": [field("Quantity", f"{row['count']:,}"),
                           field("Unit price", money(unit)), field("Value", money(value))]}
        if index == 0:
            card["title"] = "Drops"
        if icons.get(row["id"]):
            card["thumbnail"] = {"url": icons[row["id"]]}
        else:
            card["description"] = f"📦 `{row['id']}`"
        embeds.append(card)
    embeds[-1]["footer"] = page["footer"]
    return embeds
