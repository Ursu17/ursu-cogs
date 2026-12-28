"""Validation and calculations, independent of Discord and Red."""

import hashlib
import json
import math
from datetime import datetime

MAX_BYTES = 512 * 1024
MAX_ITEMS = 300
MAX_SESSIONS = 500
INFINITE_POTIONS = frozenset({40770, 40771})


class ReportError(ValueError):
    pass


def number(value, field, *, integer=False, default=None):
    if value is None and default is not None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ReportError(f"{field}: este necesară o valoare numerică.")
    if value < 0 or value > 10**20 or not math.isfinite(value):
        raise ReportError(f"{field}: valoare în afara limitelor.")
    if integer and int(value) != value:
        raise ReportError(f"{field}: este necesar un număr întreg.")
    return int(value) if integer else value


def label(value, field, default="—"):
    if value is None:
        return default
    if not isinstance(value, str) or len(value) > 200:
        raise ReportError(f"{field}: text invalid sau prea lung.")
    return value.strip() or default


def obj(value, field):
    if not isinstance(value, dict):
        raise ReportError(f"{field}: trebuie să fie un obiect JSON.")
    return value


def parse_json(raw):
    if isinstance(raw, bytes):
        if len(raw) > MAX_BYTES:
            raise ReportError("Fișierul depășește 512 KiB.")
        try:
            raw = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ReportError("Fișierul trebuie să fie JSON în UTF-8.") from exc
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise ReportError("Raportul depășește 512 KiB.")
    raw = raw.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw[3:-3].strip()
        if raw.lower().startswith("json"):
            raw = raw[4:].lstrip()
    try:
        return obj(json.loads(raw), "raport")
    except (ValueError, RecursionError) as exc:
        raise ReportError("JSON invalid. Atașează exportul complet ca fișier .json.") from exc


def looks_like_report(raw):
    """Recognize report-shaped text without treating ordinary .txt files as imports."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            return False
    raw = raw.lstrip("\ufeff \t\r\n")
    return raw.startswith(("{", "```")) and '"report"' in raw and "AetherBD Loot Report" in raw


def items_from(raw, *, api=False):
    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        raise ReportError(f"Lista de obiecte trebuie să conțină cel mult {MAX_ITEMS} intrări.")
    result = []
    for row in raw:
        row = obj(row, "obiect")
        key = number(row.get("id" if api else "itemKey"), "item ID", integer=True)
        count = number(row.get("count"), "count", integer=True)
        price = label(row.get("price"), "price", "none") if not api else "none"
        unit = row.get("unitPrice") if not api else None
        value = row.get("value") if not api else None
        if unit is not None:
            unit = number(unit, "unitPrice")
        if value is not None:
            value = number(value, "value")
        elif unit is not None:
            value = number(unit * count, "item value")
        else:
            value, unit = 0, 0
        result.append({
            "id": key, "name": label(row.get("name"), "item name", str(key)),
            "count": count,
            # The public loot endpoint does not expose enhancement levels.
            "enchant": None if api else number(row.get("enchant", 0), "enchant", integer=True),
            "value": value, "unit_price": unit, "price": price,
            "price_known": row.get("unitPrice") is not None or row.get("value") is not None,
            "price_estimated": bool(row.get("priceEstimated")),
        })
    return result


def fingerprint(parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()[:20]


# Explicitly recognized node aliases. Never fabricate a numeric AetherBD zone ID.
CITY_ZONE_KEY = "city-of-the-dead"
CITY_ZONE_NAME = "City of the Dead"
ALIAS_ZONE_KEYS = frozenset({CITY_ZONE_KEY, "aphrodon-temple", "aetherion-castle"})
CITY_ZONE_ALIASES = frozenset({"tremorin hill", "city of the dead", "city of death"})


def resolve_zone(raw):
    node = raw.get("zone")
    name = raw.get("zoneName")
    if not isinstance(node, str) or not node.strip():
        raise ReportError("Raport fara zona valida.")
    node = label(node, "zone")
    if name is not None and not isinstance(name, str):
        raise ReportError("zoneName: text invalid.")
    name = label(name, "zoneName", "")
    zone_id = raw.get("zoneId")
    if zone_id is not None:
        zone_id = number(zone_id, "zoneId", integer=True)
    # Prefer the game's explicit name when present. Only fill missing information
    # for a recognized alias, rather than accepting arbitrary unknown zones.
    alias = name.casefold() if name else node.casefold()
    if alias in {"azure battlefield", "aetherion castle"}:
        return zone_id, "Aetherion Castle", "aetherion-castle"
    if alias in {"ishtaria fields", "aphrodon temple"}:
        return zone_id, "Aphrodon Temple", "aphrodon-temple"
    if alias in CITY_ZONE_ALIASES:
        return zone_id, CITY_ZONE_NAME, CITY_ZONE_KEY
    if not name or zone_id is None:
        raise ReportError("Raport fara identificator sau nume de zona recunoscut.")
    return zone_id, name, str(zone_id)


def normalize_report(raw):
    raw = obj(raw, "raport")
    # Separate server enrichment preserves the original exported item fields.
    if isinstance(raw.get('_marketPrices'), dict):
        import copy
        raw = copy.deepcopy(raw)
        for section in ('loot', 'consumables'):
            for row in raw.get(section, {}).get('items', []):
                quote = raw['_marketPrices'].get(str(row.get('itemKey')))
                if (isinstance(quote, dict) and row.get('enchant', 0) == 0
                        and row.get('unitPrice') is None and row.get('value') is None):
                    unit = number(quote.get('price'), 'market price')
                    row.update(unitPrice=unit, value=unit * row['count'], priceEstimated=True)
    if raw.get("report") != "AetherBD Loot Report":
        raise ReportError("Acest JSON nu este un AetherBD Loot Report.")
    version = number(raw.get("version"), "version", integer=True)
    if version < 1:
        raise ReportError("Report version must be a positive integer.")
    if raw.get("running") is not False:
        raise ReportError("Oprește sesiunea în joc și exportă raportul final (running: false).")
    char = obj(raw.get("character"), "character")
    loot = obj(raw.get("loot"), "loot")
    consumables = obj(raw.get("consumables", {}), "consumables")
    seconds = number(raw.get("seconds"), "seconds", integer=True)
    if seconds < 1:
        raise ReportError("Durata sesiunii trebuie să fie mai mare de zero.")
    family = label(char.get("family"), "family")
    character = label(char.get("name"), "character.name")
    date = label(raw.get("date"), "date")
    stamp = number(raw.get("serverUtc64"), "serverUtc64", integer=True)
    session = {
        "id": fingerprint(["json", family.casefold(), character.casefold(), stamp, seconds]),
        "source": "json", "family": family, "character": character,
        "class": label(char.get("class"), "class"), "date": date,
        "zone": label(raw.get("zone"), "zone"),
        "zone_name": label(raw.get("zoneName"), "zoneName"),
        "seconds": seconds,
        "active_seconds": number(raw.get("activeSeconds"), "activeSeconds", integer=True, default=0),
        "idle_seconds": number(raw.get("idleSeconds"), "idleSeconds", integer=True, default=0),
        "kills": number(raw.get("kills"), "kills", integer=True, default=0),
        "deaths": number(raw.get("deaths"), "deaths", integer=True, default=0),
        "items": items_from(loot.get("items")),
        "consumables": items_from(consumables.get("items", [])),
        "consumables_known": "items" in consumables,
        "reported_total": number(loot.get("total"), "loot.total", default=0),
        "reported_cost": number(consumables.get("totalCost"), "totalCost", default=0),
        "gear": {k: number(char.get(k), k, integer=True, default=0) for k in ("ap", "aap", "dp")},
    }
    if session["active_seconds"] > seconds or session["idle_seconds"] > seconds:
        raise ReportError("Timpul activ/inactiv nu poate depăși durata totală.")
    damage = obj(raw.get("damage", {}), "damage")
    session["zone_id"], session["zone_name"], session["zone_key"] = resolve_zone(raw)
    for key in ("combatDps", "timerDps"):
        if number(damage.get(key), key, default=0) <= 0:
            raise ReportError("Raport fără DPS pozitiv.")
    if not any(row["count"] > 0 for row in session["items"]):
        raise ReportError("Raport fără loot.")
    drops = obj(raw.get("dropRate", {}), "dropRate")
    agris = obj(raw.get("agris", {}), "agris")
    session["damage"] = {key: number(damage.get(key), key, default=0) for key in ("total", "combatDps", "timerDps")}
    session["drop_rate"] = number(drops.get("avg", drops.get("total")), "dropRate", default=0)
    session["agris_used"] = number(agris.get("used"), "agris.used", integer=True, default=0)
    return session


def normalize_api_session(raw, family):
    raw = obj(raw, "API session")
    seconds = number(raw.get("durationSeconds"), "durationSeconds", integer=True)
    if seconds < 1:
        raise ReportError("Sesiunea API are o durată invalidă.")
    started = label(raw.get("startedAt"), "startedAt")
    ended = label(raw.get("endedAt"), "endedAt")
    try:
        start = datetime.fromisoformat(started.replace("Z", "+00:00"))
        end = datetime.fromisoformat(ended.replace("Z", "+00:00"))
        if start.tzinfo is None or end.tzinfo is None or end < start:
            raise ValueError
    except ValueError as exc:
        raise ReportError("API: intervalul sesiunii este invalid.") from exc
    return {
        "id": fingerprint(["api", family.casefold(), started, ended]),
        "source": "api", "family": label(family, "family"), "character": "—",
        "class": "—", "date": ended, "zone": "Not provided by API", "zone_name": "—",
        "seconds": seconds, "active_seconds": None, "idle_seconds": None,
        "kills": None, "deaths": None, "items": items_from(raw.get("items"), api=True),
        "consumables": [], "consumables_known": False,
        "reported_total": None, "reported_cost": None, "gear": {},
        "damage": {}, "drop_rate": None, "agris_used": None,
    }


def included_consumable(row):
    """Only explicitly requested categories; never infer spending from Silver."""
    key = row.get('itemKey', row.get('id'))
    if key in INFINITE_POTIONS or key == 1:
        return False
    name = str(row.get('name', '')).casefold()
    if name.strip() == 'silver':
        return False
    categories = ('meal', 'food', 'stew', 'sandwich', 'soup', 'steak', 'gratin',
                  'stir-fried', 'stir fried', 'roast', 'salad', 'bread', 'pie',
                  'pasta', 'dumpling', 'pudding', 'omelet', 'kebab', 'couscous',
                  'perfume', 'draught')
    if any(word in name for word in categories):
        return True
    if "adventurer's luck" in name and ('[camp]' in name or '[scroll]' in name):
        return True
    # Generic "buff" is ambiguous: only explicitly furniture-labelled entries.
    return 'blessing of mystic beast' in name and name.rstrip().endswith('all ap')


def totals(session, excluded=INFINITE_POTIONS):
    loot = session["items"]
    costs = [row for row in session["consumables"] if row["id"] not in excluded and included_consumable(row)]
    gross = sum(row["value"] for row in loot if row["value"] is not None)
    cost = sum(row["value"] for row in costs if row["value"] is not None)
    unknown_loot = sum(not row.get("price_known", row["value"] is not None) and row["count"] > 0 for row in loot)
    unknown_cost = sum(not row.get("price_known", row["value"] is not None) and row["count"] > 0 for row in costs)
    return {
        "gross": gross, "cost": cost, "net": gross - cost,
        "per_hour": gross * 3600 / session["seconds"],
        "net_per_hour": (gross - cost) * 3600 / session["seconds"],
        "unknown_loot": unknown_loot, "unknown_cost": unknown_cost,
        "partial": bool(unknown_loot or unknown_cost or not session["consumables_known"]),
        "excluded": sum(row["value"] or 0 for row in session["consumables"] if row["id"] in excluded or not included_consumable(row)),
    }


def aggregate(sessions):
    seconds = sum(s["seconds"] for s in sessions)
    calculated = [totals(s) for s in sessions]
    gross = sum(t["gross"] for t in calculated)
    net = sum(t["net"] for t in calculated)
    return {"count": len(sessions), "seconds": seconds, "gross": gross, "net": net,
            "per_hour": gross * 3600 / seconds if seconds else 0,
            "net_per_hour": net * 3600 / seconds if seconds else 0,
            "partial": sum(t["partial"] for t in calculated)}


def money(value):
    for size, suffix in ((10**12, "T"), (10**9, "B"), (10**6, "M"), (10**3, "K")):
        if abs(value) >= size:
            return f"{value / size:,.1f}".rstrip("0").rstrip(".") + suffix
    return f"{value:,.1f}".rstrip("0").rstrip(".")


def duration(seconds):
    if seconds is None:
        return "—"
    hours, seconds = divmod(int(seconds), 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"
