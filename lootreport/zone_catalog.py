"""Shared, curated BDO/AetherBD zone evidence. No guessed numeric zone IDs.
Source: wiki.aetherbd.cc/grind-spots and edania-zone-research.md, 2026-12-29.
Deploy this identical file beside both site and cog models.
"""
import unicodedata

def clean(value):
    value = value if isinstance(value, str) else ''
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', value.casefold().replace('’', "'")) if not unicodedata.combining(c)).split())

# key, canonical name, verified geographical aliases, trash name, verified trash IDs
DATA = [
 ('city-of-the-dead','City of the Dead',['Tremorin Hill','City of Death'],'Mark of the Black Sands',[65329]),
 ('aetherion-castle','Aetherion Castle',['Azure Battlefield'],'Chilled Soul Piece',[767244]),
 ('nymphamare-castle','Nymphamaré Castle',[],'Contaminated Coral Piece',[]),
 ('orbita-castle','Orbita Castle',[],'Lightlost Core',[]),
 ('tenebraum-castle','Tenebraum Castle',[],'Ancient Soldier Fragment',[]),
 ('zephyros-castle','Zephyros Castle',[],'Hardened Lava Chunk',[]),
 ('aphrodon-temple','Aphrodon Temple',['Ishtaria Fields'],'Branch of Abundance',[980127]),
 ('hermesia-inner-castle','Hermesia Inner Castle',['Hermesia Castle','Hermesia Outer Castle','Anemoi Mountains'],'Black Crystal Fragment',[]),
 ('magaia-temple','Magaia Temple',['Age of Men','Stages of Sins',"Heavens' Revelation"],"Elion Follower's Helmet",[]),
 ('aresion-temple','Aresion Temple',['Stonehawk Watch'],'Scorched Belt Ornament',[]),
 ('scales-of-judgment','Scales of Judgment',[],"Elion Follower's Mark",[]),
 ('118','Event Horizon',['The Final Orbit','Guiding Accretion','Ergosphere'],'Broken Gloves of the Void',[980132]),
 ('113','Gavinya Coastal Cliff',[],'Sulfur Golem Fragment',[767350]),
 ('floodlands-orbita','Dark Energy Floodlands (Orbita)',[],None,[]),
 ('floodlands-zephyros','Dark Energy Floodlands (Zephyros)',[],None,[]),
 ('floodlands-red-spot','Dark Energy Floodlands (Great Red Spot)',[],None,[]),
]
NAMES = {key:name for key,name,*_ in DATA}
ALIASES = {clean(alias):key for key,name,aliases,*_ in DATA for alias in [name]+aliases}
TRASH_NAMES = {clean(trash):key for key,_,_,trash,_ in DATA if trash}
TRASH_IDS = {i:key for key,_,_,_,ids in DATA for i in ids}
MONSTER_IDS = {i:key for key,ids in {
 'aetherion-castle':[28377,28378,28379,28148,27591,28147,28380],
 'aphrodon-temple':[28658,28657,28659,28656,28957,28950,29513,29514,28655],
 '118':[28725,28723,28728,28720,28718,28715,28717,28719,28721,28724,28716],
 '113':[28759,28760,28758,29596,28761],
 'city-of-the-dead':[21017,21018,21015,21019,21016],
}.items() for i in ids}
FLOOD_TRASH = {clean('Tainted Armor Fragment'),clean('Faded Dark Energy')}

class ZoneConflict(ValueError):
    pass

def positive(row, field):
    value=row.get(field,0)
    return isinstance(value,(int,float)) and not isinstance(value,bool) and value>0

def rows(value):
    return value if isinstance(value, list) else []

def resolve(raw, zone_id, name, node):
    explicit = ALIASES.get(clean(name)) if name else None
    known_id = str(zone_id) if str(zone_id) in ('118','113') else None
    location = ALIASES.get(clean(node))
    trash=set(); monsters=set(); geography=set(); flood=False
    loot = raw.get('loot')
    for row in rows(loot.get('items') if isinstance(loot, dict) else None):
        if not isinstance(row,dict) or not positive(row,'count'): continue
        by_id=TRASH_IDS.get(row.get('itemKey')) if isinstance(row.get('itemKey'), int) else None; by_name=TRASH_NAMES.get(clean(row.get('name')))
        if by_id and by_name and by_id!=by_name: raise ZoneConflict('Conflicting trash identity.')
        if by_id or by_name: trash.add(by_id or by_name)
        flood |= clean(row.get('name')) in FLOOD_TRASH
    for row in rows(raw.get('monsters')):
        if isinstance(row,dict) and positive(row,'kills'):
            candidate=MONSTER_IDS.get(row.get('id')) if isinstance(row.get('id'), int) else None
            if candidate: monsters.add(candidate)
    for row in rows(raw.get('zones')):
        if isinstance(row,dict) and positive(row,'kills'):
            candidate=ALIASES.get(clean(row.get('name')))
            if candidate: geography.add(candidate)
    # Magaia and Scales share enemies and a geographic area: their exact trash
    # distinguishes them when explicit zone metadata does not contradict it.
    candidates=trash | monsters
    if explicit: candidates.add(explicit)
    if known_id: candidates.add(known_id)
    for candidate in geography | ({location} if location else set()):
        if candidate=='magaia-temple' and trash=={'scales-of-judgment'} and not explicit:
            continue
        candidates.add(candidate)
    if len(candidates)>1: raise ZoneConflict('Report contains conflicting or multiple grind zones.')
    if flood and candidates and not next(iter(candidates)).startswith('floodlands-'):
        raise ZoneConflict('Dark Energy Floodlands loot conflicts with the reported spot.')
    if candidates:
        key=next(iter(candidates))
        if name and not explicit:
            raise ZoneConflict('Unrecognized explicit zone name conflicts with inferred spot.')
        return zone_id,NAMES[key],key
    if name and zone_id is not None:
        return zone_id,name,str(zone_id)
    raise ZoneConflict('Cannot identify the grind spot from zone, trash or monsters.')
