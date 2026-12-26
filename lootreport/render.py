"""Bounded embed dictionaries, testable without Discord."""

import re

from .models import INFINITE_POTIONS, duration, money, totals


def safe(value, limit=120):
    value = str(value).replace("@", "＠").replace("\n", " ").replace("\r", " ")
    value = re.sub(r"([\\`*_~|<>\[\]])", r"\\\1", value)
    return value[:limit]


def field(name, value, inline=True):
    return {"name": str(name)[:256], "value": str(value)[:1024] or "—", "inline": inline}


def report_pages(session):
    t = totals(session)
    source = "JSON importat • identitate declarată" if session["source"] == "json" else "API AetherBD • familie solicitată"
    notes = ["Valori brute, fără taxe de piață. Ratele folosesc timpul total."]
    if t["partial"]:
        notes.append(f"Estimare incompletă: {t['unknown_loot']} tipuri de loot și {t['unknown_cost']} consumabile fără preț.")
    if not session["consumables_known"]:
        notes.append("Costurile consumabilelor nu sunt disponibile; rezultatul nu reprezintă profitul net complet.")
    if any(row["id"] in INFINITE_POTIONS for row in session["consumables"]):
        notes.append("Utilizările Ornette/Odore sunt excluse din costuri.")
    if any(row["price"] == "market_api_lowest" for row in session["items"] + session["consumables"]):
        notes.append("Unele prețuri lipsă sunt estimări la cel mai mic preț curent din API, nu prețuri istorice.")
    reported = session.get("reported_total")
    if reported is not None and abs(reported - t["gross"]) > 1:
        notes.append(f"Total declarat în export: {money(reported)}. Totalul afișat este recalculat din obiecte.")
    fields = [
        field("Durată totală", duration(session["seconds"])),
        field("Activ / inactiv", f"{duration(session['active_seconds'])} / {duration(session['idle_seconds'])}"),
        field("Loot evaluat", f"{money(t['gross'])} silver"),
        field("Loot evaluat / oră", f"{money(t['per_hour'])} silver"),
        field("Consumabile evaluate", money(t["cost"]) if session["consumables_known"] else "Necunoscute"),
        field("Sold estimat / oră", f"{money(t['net'])} / {money(t['net_per_hour'])}"),
    ]
    if session["kills"] is not None:
        fields.extend([
            field("Kills / oră", f"{session['kills']:,} / {session['kills'] * 3600 / session['seconds']:,.0f}"),
            field("Decese", session["deaths"]),
            field("AP / AAP / DP", " / ".join(str(session["gear"][k]) for k in ("ap", "aap", "dp"))),
            field("DPS combat / total", f"{money(session['damage']['combatDps'])} / {money(session['damage']['timerDps'])}"),
            field("Drop rate mediu", f"{session['drop_rate']:g}%"),
            field("Agris folosit", f"{session['agris_used']:,}"),
        ])
    fields.append(field("Calcul", "\n".join(notes), False))
    summary = {
        "title": "AetherBD • Loot Report",
        "description": f"**{safe(session['family'])}** • {safe(session['character'])} • {safe(session['class'])}\n"
                       f"{safe(session['zone'])} · {safe(session['zone_name'])}\n{safe(session['date'])}",
        "color": 0xD5A744,
        "fields": fields,
    }
    pages = [summary]
    for kind, title in (("items", "Loot"), ("consumables", "Consumabile")):
        rows = sorted(session[kind], key=lambda row: row["value"] or 0, reverse=True)
        for offset in range(0, len(rows), 10):
            lines = []
            for row in rows[offset:offset + 10]:
                value = money(row["value"]) if row["value"] is not None else "preț necunoscut"
                if kind == "consumables" and row["id"] in INFINITE_POTIONS:
                    value = "exclus: poțiune infinită"
                suffix = " · estimare API" if row["price"] == "market_api_lowest" else ""
                lines.append(f"**{row['count']:,}×** {safe(row['name'])}\n{value}{suffix}")
            pages.append({"title": f"{title} • {safe(session['family'])}", "description": "\n\n".join(lines), "color": 0xD5A744})
    for index, page in enumerate(pages, 1):
        page["footer"] = {"text": f"{source} • {session['id']} • {index}/{len(pages)}"}
    return pages
