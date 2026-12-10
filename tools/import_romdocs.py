#!/usr/bin/env python3
"""Builds guide packs from ROMDocs by veturian (https://veturian.github.io/pokemon/, github.com/veturian/pokemon).

  git clone --depth 1 https://github.com/veturian/pokemon.git data-src/romdocs   # once; later: git -C data-src/romdocs pull
  python3 -I tools/import_romdocs.py crystal-inheritance [more slugs...]    # or --all
  python3 -I tools/make_pack.py data-src/packs/crystal-inheritance data-src/packs-out

Each guide is one <slug>/index.html with its data in JSON constants (DATA encounters, DX Pokédex, MV moves, EDGES
evolutions, ITEMS, IM/PL/SPR sprites...). This writes data-src/packs/<slug>/: dex.db in the app's layout (the tables
of PokeMMO's assets/dex.db, with the columns and tables below added), sprites/ and items/. Every guide keeps its own
wording; nothing is renamed to PokeMMO's. The folder is rebuilt from scratch on every run.

Added for guides:  pokemon.num (the guide's dex number), pokemon.info (the rest of its entry, as JSON);
location.detail (the rod), .note (a static encounter's note), .needs (the HM), .kind (Land route, City / Town...);
tables move, evolution, item, item_category. pack.json says which tabs and filters the guide has (GUIDE below).

Sprites: sprites/<id>.png front, <id>b back, <id>s and <id>bs shiny (the guide's palette swap, done here).

The pack version is the date of the guide's latest entry in ROMDocs' updates.json, then FORMAT, so pulling ROMDocs
and running this again only offers installed copies an update when the guide or this script changed.
"""
import base64, json, os, re, shutil, sqlite3, struct, sys, zlib

import info_doc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data-src", "romdocs")
OUT = os.path.join(ROOT, "data-src", "packs")
APP_DB = os.path.join(ROOT, "assets", "dex.db")  # its schema is the layout the app reads
FORMAT = 9  # bump when this script's output changes, so every pack gets a new version. 9: Atlas maps keep "rom"
# Atlases drawn from a guide's ROM where ROMDocs' page has none (tools/import_romatlas.py): <slug>.json. Such a guide's
# version goes up by ROMATLAS_REV (bump it when those Atlases change) and its credit says where the maps come from.
ROMATLAS = os.path.join(ROOT, "data-src", "romatlas")
ROMATLAS_REV = 3
# What a guide's page leaves empty, read from its ROM (tools/import_romgaps.py): <slug>.json, taken by with_gaps()
ROMGAPS = os.path.join(ROOT, "data-src", "romgaps")
CREDIT = "Encounters, Pokédex data and sprites from ROMDocs by veturian (veturian.github.io/pokemon), used as published there."
PARTS = ["Morning", "Day", "Evening", "Night"]  # Evening: Silver Mirror
KIND = {"land": "Land route", "water": "Sea route", "city": "City / Town", "cave": "Cave / Dungeon"}  # the guide's own labels
# Follow (the app's Follow in the Atlas, beside RetroArch): where a Game Boy game keeps the map you're on, its wMapGroup
# (wCurMap on Game Boy). Crystal's engine reads the map as "ld a, [wMapGroup] / ld b, a / ld a, [wMapNumber] / ld c, a"
# (FA lo hi 47 FA lo+1 hi 4F) all over its code, so the commonest address in that pattern is wMapGroup; it gives the
# .sym's answer for pret's Crystal, Prism, Orange, Lavender, Polished Crystal 3.2.3 and Crystal Legacy V1.3.1 (builds
# byte-identical to the ROMs players have). Game Boy ones: the .sym, or (Yellow Rediscovered) read on the Thor while
# standing in the player's room, map 38. Checked 2026-12-09. An unlisted Game Boy guide gets Crystal's and Yellow's.
FOLLOW_AT = {
    "polished-crystal": 0xDCAC, "crystal-legacy": 0xDCC0, "prism": 0xDCB5, "orange": 0xDBA2, "lavender": 0xDCA3,
    "crystal-clear": 0xDA3A, "mystic-crystal": 0xDC83, "silver-mirror": 0xDCCF, "crystal-inheritance": 0xDCA2,
    "yellow-legacy": 0xD3AB, "static-yellow": 0xD35D, "yellow-rediscovered": 0xD371,
    # Game Boy Advance: gSaveBlock1Ptr, where Follow's search would miss it. Emerald Rogue's run points SaveBlock1's
    # other map references at its hub, which its Atlas leaves out. Its SetSaveBlocksPointers' literal pool (0x13E0E8)
    # holds gSaveBlock2Ptr, gSaveBlock1Ptr, gPokemonStoragePtr at 0x3003618, 0x3003614, 0x300361C, as Emerald's
    # (0x76C0C) holds 0x3005D90, 0x3005D8C, 0x3005D94
    "emerald-rogue": 0x03003614,
}
# The item finder: where a Game Boy game keeps the flags its hidden items set (wEventFlags on Crystal's engine,
# wObtainedHiddenItemsFlags on Yellow's), from the .sym files above, Orange's own comments (byte $D952) and, for the
# ROM-only hacks, "ld hl, wEventFlags / call FlagAction / ret" (EventFlagAction; it gives Crystal Legacy's .sym answer).
# Not found: Crystal Clear, Crystal Inheritance (the finder then can't tell picked-up items). Yellow Rediscovered's is
# read from its ROM (tools/import_gb1rom.py: hidden_flags).
FLAGS_AT = {
    "polished-crystal": 0xDA5A, "crystal-legacy": 0xDA7D, "prism": 0xDA72, "orange": 0xD952, "lavender": 0xDA58,
    "mystic-crystal": 0xDA2D, "silver-mirror": 0xDA8E, "yellow-legacy": 0xD6EF, "static-yellow": 0xD6EF,
}
# The guide's console, as the app labels it ("GBA · 6.6 MB" in Add a guide, "GBA" in Options): Game Boy Color for the
# guides tools/site_guides.py lists as Game Boy and Game Boy Color, Game Boy for Yellow Rediscovered (a .gb ROM), every
# other guide is for a Game Boy Advance game. A reader can say otherwise (PLATFORM).
def platform(slug):
    from site_guides import GB
    return "gb" if slug == "yellow-rediscovered" else "gbc" if slug in GB else "gba"


# What each guide shows, decided one guide at a time with Jace. Unlisted guides get the default below.
GUIDE = {
    # its encounter tables switch between two modes; the Pokédex is the same in both. rev 1: Route 28 and Silver Cave
    # moved to Johto's overview
    # rev 2: trainer portraits in its Atlas (tools/import_gbcatlas.py)
    "silver-mirror": {"rev": 2, "modes": {"title": "Encounter mode", "swap": {"DATA": "DATA_G"}, "versions": [
        ["", "Classic", "Wild encounters as Classic mode has them"],
        ["g", "Alternate Gen 2", "Wild encounters as Alternate Gen 2 mode has them"]]}},
    # the page flags its gyms and Oak's lab for their town's Surf and fishing tables: no Gen 3 gym has a wild header
    # (pret's FireRed has none) and the guide lists none (a hack that adds one names it, Phoenix Red's Cerulean City Gym)
    # rev 2: its rooms' own maps, drawn from the ROM (tools/import_romgaps.py: add_maps)
    "aesthetic-red": {"rev": 2, "no_wild": ["10-16", "7-5", "12-0", "11-3", "9-6", "5-1", "4-3"]},
    # their Atlases redrawn with each primary tileset's own split (import_frrom.prim_split): Kanto's FireRed tilesets
    # among Emerald's came out in stripes and magenta
    "brisk-emerald": {"rev": 3}, "heart-and-soul": {"rev": 1},  # Brisk rev 2: wild held items from its ROM (with_gaps)
    # Brisk rev 3: its item balls and hidden items on the Atlas (pokeemerald-expansion's, import_frrom.map_facts)
    # rev 1: wild held items from their ROMs (with_gaps)
    "bills-secret-garden-dx": {"rev": 1}, "classic": {"rev": 1}, "crestfall": {"rev": 2},  # Crestfall rev 2: item balls, hidden items
    "crystal-inheritance": {"rev": 1},  # rev 1: trainer portraits in its Atlas, wild held items (with_gaps)
    "elysium": {"rev": 1},  # rev 1: items, tutor moves, held items and move effects from its ROMs (with_gaps)
    "ceruleum": {"rev": 2},  # rev 1: its 29 Pokémon missing from ROMDocs' Pokédex, move descriptions, held items (with_gaps)
    # rev 2: pokeemerald-expansion's item balls on the Atlas
    "emerald-adventure": {"rev": 2},  # rev 1: its item balls on the Atlas; 2: the Atlas names forms as the Pokédex does
    "rowe": {"rev": 2},  # rev 1: its item balls on the Atlas; 2: the Atlas names forms as the Pokédex does
    "lazarus": {"rev": 2},  # rev 1: its rooms' own maps, drawn from the ROM (tools/import_romgaps.py: add_maps); 2: their item balls
    # the contest is held in the National Park, which has no map of its own for it here: the park shows both
    # Mystic Crystal's towers and dungeons have no drawn insides, only a pin on their town's map (Jace, 2026-12-02: put
    # their tables there); each town lists its own area too, to keep its tables
    # rev 2: its towers' and dungeons' own maps, drawn from the ROM (tools/import_romgaps.py: add_maps); 3: its rooms'
    "mystic-crystal": {"rev": 3, "areas": {
        "National Park": ["3-15"], "Bug Catching Contest": ["3-15"],
        "Ecruteak City": ["4-9"], "Tin Tower": ["4-9"], "Burned Tower": ["4-9"],
        "Violet City": ["10-5"], "Sprout Tower": ["10-5"],
        "Cinnabar Island": ["6-8"], "Pokémon Mansion": ["6-8"],
        "Fir City": ["33-10"], "Reforged Tower": ["33-10"],
        "Soul Basement": ["18-4"],  # Lavender Town has no tables of its own; the Soul House pin
        "Route 10": ["7-14"], "Power Plant Ruins": ["7-14"],  # its Power Plant pin
        "Palace Outside": ["30-2"], "Forbidden Palace": ["30-2"], "Palace Ruins": ["30-2"]}},
    # every species' EV yield is 0 in its ROM (tools/import_emdecomp.py): no EV filter
    "run-and-bun": {"filters": ["method", "time", "type"]},
    "elite-redux": {"filters": ["method", "time", "type"]},  # EV yields are 0 in its ROM, as Run and Bun's (tools/import_emdecomp.py)
}
DEFAULT = {"filters": ["method", "time", "type", "ev"]}  # the filters ROMDocs' guides have; time only with times of day
TYPE_ORDER = ["normal", "fire", "water", "grass", "electric", "ice", "fighting", "poison", "ground", "flying", "psychic",
              "bug", "rock", "ghost", "dragon", "dark", "steel", "fairy"]


class Skip(Exception):
    """A guide this script can't import as it is; it needs its own handling."""


def consts(html):
    """const(name) -> the JSON value of `const NAME = ...` (or let/var), or None if the page has no such constant."""
    dec = json.JSONDecoder()

    def const(name):
        # `const NAME =`, or a later name in one declaration: `const DATA_C=DATA,DATA_G=[...]`
        m = re.search(r"\b(?:const|let|var)\s+" + name + r"\s*=\s*", html) or re.search(r"\b(?:const|let|var)\s+\w+\s*=\s*\w+\s*,\s*" + name + r"\s*=\s*", html)
        if not m:
            return None
        try:
            return dec.raw_decode(html, m.end())[0]
        except json.JSONDecodeError:
            return None  # not plain data (an expression)
    return const


def clean(name):
    """Must match Dex.clean() in the app."""
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def find(species, ids):
    """A DX key for an encounter's name that NAMEKEY lacks: "Corsola (Galar)" is corsola_galarian."""
    words = clean(species).split()
    for k in ("-".join(words), "_".join(words)):
        if k in ids:
            return k
    if len(words) == 2:
        return next((k for k in ids if k.startswith(words[0] + "_" + words[1])), None)
    return None


def levels(text):
    m = re.fullmatch(r"L(\d+)(?:-(\d+))?", str(text).strip())
    return (int(m.group(1)), int(m.group(2) or m.group(1))) if m else (None, None)


def chance(rate):
    return f"{rate:g}%" if isinstance(rate, (int, float)) else str(rate)


def by_part(row):
    """Morning/Day/Night -> that part's table. A table is a list of entries, or {"fish": [[rod, entries]]}."""
    if "g" in row:  # gen 2 style: groups of parts sharing one table
        out = {}
        for labels, table in row["g"]:
            for label in labels:
                if label not in PARTS:
                    raise Skip(f"it has a time of day the app has no column for ({label})")
                out[label] = table
        return out
    night = row.get("n", "same")
    # Evening (only kept for a guide that has one) goes with the day, as the night table is the one that differs
    return {"Morning": row["d"], "Day": row["d"], "Evening": row["d"], "Night": row["d"] if night == "same" else night}


def flat(table):
    """(rod or None, entry). An entry is [species, rate, "L5-10"], or for static ones [species, "L5", note]."""
    if isinstance(table, dict):
        for rod, entries in table["fish"]:
            for e in entries:
                yield rod.title(), e
    else:
        for e in table:
            yield None, e


def png_chunks(png):
    i, out = 8, []
    while i < len(png):
        n, kind = struct.unpack(">I4s", png[i:i + 8])
        out.append((kind, png[i + 8:i + 8 + n]))
        i += 12 + n
    return out


def shiny(png, palette):
    """The guide's shiny look: its sprite with each normal palette colour swapped for the shiny one ("normal|shiny" hex)."""
    normal, sh = (bytes.fromhex(x) for x in palette.split("|"))
    swap = {normal[i:i + 3]: sh[i:i + 3] for i in range(0, min(len(normal), len(sh)), 3)}
    out = b"\x89PNG\r\n\x1a\n"
    for kind, data in png_chunks(png):
        if kind == b"PLTE":
            data = b"".join(swap.get(data[i:i + 3], data[i:i + 3]) for i in range(0, len(data), 3))
        out += struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return out


ATLAS_HOW = {"g": "Ground item", "h": "Hidden item", "n": "NPC gift", "t": "Trainer reward", "b": "Berry tree"}  # the atlas's own words
RODS = {"OLD ROD": "Old Rod", "GOOD ROD": "Good Rod", "SUPER ROD": "Super Rod"}
WALK_WORDS = {"Walk": "Walking", "Surf": "Surfing", "Dive": "Diving", "Rock Smash": "Rock Smash"}


def script_json(html, tag_id):
    m = re.search(r'<script[^>]*id="' + tag_id + r'"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(m.group(1)) if m else None


def alias_areas(maps, table):
    """A guide's areas that no map is named for, put on the maps that have their tables, as found in the game's own
    data: {area: [map key, ...]} (the area's whole table) or {area: {map key: one of its subs}} ("1F"). Such a map
    shows those areas' tables instead of the area it's named for (list that one too to keep it)."""
    for name, where in (table or {}).items():
        for k in where:
            hit = [m for m in maps if m.get("key") == k]
            assert len(hit) == 1, f"{name}: {len(hit)} maps with key {k}"
            hit[0].setdefault("areas", []).append([name, where[k] if isinstance(where, dict) else ""])


def page_flags(ad, slug):
    """The item finder's flags for a page's own Atlas, which has none: each hidden item's, by its map and spot, and
    where the game keeps them, as tools/import_romgaps.py read them from the ROM (HIDDENFLAGS, FLAGSAT)."""
    path = os.path.join(ROMGAPS, slug + ".json")
    g = json.load(open(path, encoding="utf-8")) if os.path.isfile(path) else {}
    hidden = g.get("HIDDENFLAGS") or {}
    for m in ad["maps"]:
        spots = {(x, y): f for x, y, f in hidden.get(str(m.get("key", "")).replace("-", "."), [])}
        cx, cy = m.get("crop") or [0, 0]
        for p in m["pins"] if spots else []:
            if p[0] == "item" and p[5] == "h" and len(p) < 8:
                f = spots.get(((p[1] + cx) // 16, (p[2] + cy) // 16))
                if f is not None:
                    p.append(f)
    if g.get("FLAGSAT") and not ad.get("flagsAt"):
        ad["flagsAt"] = g["FLAGSAT"]


def add_maps(ad, imgs, slug):
    """The page's Atlas with the maps it lacks, drawn from the ROM (tools/import_romgaps.py: ATLASADD), after its own:
    their doors to its maps found by key, and an indoor pin of its own at such a door, with nowhere to go, now going in
    (Mystic Crystal's "Tin Tower 1F" on Ecruteak City); "doors" on its maps into them get a pin where it has none."""
    path = os.path.join(ROMGAPS, slug + ".json")
    add = json.load(open(path, encoding="utf-8")).get("ATLASADD") if os.path.isfile(path) else None
    if not add:
        return ad, imgs
    mo, io, to = len(ad["maps"]), len(imgs), len(ad.get("trainers") or [])
    by_key = {m.get("key"): m for m in ad["maps"]}
    for m in add["maps"]:
        m = dict(m, id=m["id"] + mo, im=m["im"] + io, pins=[list(p) for p in m["pins"]])
        for p in m["pins"]:
            if p[0] == "warp" and p[4] and isinstance(p[4][0], str):  # a door out to one of the page's maps
                home = by_key.get(p[4][0])
                p[4] = [home["id"]] + p[4][1:] if home else []  # ([map] alone: no spot to land on)
                for q in home["pins"] if home and len(p[4]) == 3 else []:
                    if q[0] in ("indoor", "building", "warp") and (q[1], q[2]) == (p[4][1], p[4][2]) and not q[4]:
                        q[4] = [m["id"], p[1], p[2]]
            elif p[0] == "warp" and p[4]:
                p[4] = [p[4][0] + mo] + p[4][1:]
            elif p[0] == "trainer":
                p[6] += to
        ad["maps"].append(m)
    for k, x, y, label, rid, tx, ty in add.get("doors") or []:  # the page's maps' doors into them (Aesthetic Red's rooms)
        home = by_key[k]
        q = next((q for q in home["pins"] if q[0] in ("indoor", "building", "warp") and (q[1], q[2]) == (x, y)), None)
        if q is None:
            home["pins"].append(["warp", x, y, label, [rid + mo, tx, ty], "Entrance"])
        elif not q[4]:
            q[4] = [rid + mo, tx, ty]
    ad["trainers"] = (ad.get("trainers") or []) + add["trainers"]
    return ad, imgs + add["imgs"]


def import_atlas(html, dest, DATA, ITEMS, const=None, shown=None):
    """The guide's Atlas: its maps and pins as the page shows them, with each map's wild tables and items worked out
    here the way the page works them out (wildFor, itemPins, renderItems in its script), so the app only draws."""
    ad, imgs = (const("ATLASDATA"), const("ATLASIMGS")) if const else (script_json(html, "atlasdata"), script_json(html, "atlasimgs"))
    drawn = os.path.join(ROMATLAS, os.path.basename(dest) + ".json")
    if not ad and not const and os.path.isfile(drawn):
        ad, imgs = (lambda j: (j["ATLASDATA"], j["ATLASIMGS"]))(json.load(open(drawn)))
    if not ad or not imgs:
        return False
    ad, imgs = add_maps(ad, imgs, os.path.basename(dest))
    page_flags(ad, os.path.basename(dest))
    os.makedirs(os.path.join(dest, "atlas"))
    for i, b64 in enumerate(imgs):
        open(os.path.join(dest, "atlas", f"{i}.webp"), "wb").write(base64.b64decode(b64))
    for i, b64 in enumerate(ad.get("portraits") or []):
        open(os.path.join(dest, "atlas", f"p{i}.png"), "wb").write(base64.b64decode(b64))
    by_key = {it["k"]: it for it in ITEMS}
    tm_names = {m.group(1): m.group(2) for it in ITEMS for m in [re.match(r"^((?:TM|HM)\d+) (.+)$", it["n"])] if m}

    def move_label(text):  # "TM48" -> "TM48 Acrobatics", as the page labels them
        return re.sub(r"\b(?:TM|HM)\d{2}\b(?!\s+[A-Za-z])", lambda m: m.group(0).upper() + " " + tm_names[m.group(0).upper()]
                      if m.group(0).upper() in tm_names else m.group(0), str(text), flags=re.I)

    maps = ad["maps"]
    guide = GUIDE.get(os.path.basename(dest), {})
    alias_areas(maps, guide.get("areas"))
    out = []
    for m in maps:
        # wild tables (wildFor)
        wild, picked = [], []
        area = next((a for a in DATA if a["name"] == m["name"]), None)
        if m.get("areas"):  # alias_areas(): the areas this map shows, instead of the one it's named for
            for name, only in m["areas"]:
                for r in next(a for a in DATA if a["name"] == name)["rows"]:
                    if not only or r.get("sub") == only:
                        tag = " · ".join(x for x in (name if name != m["name"] else "", "" if only else r.get("sub", "")) if x)
                        picked.append((r, tag + " · " if tag else ""))
        elif area and m.get("wl") and m.get("key") not in guide.get("no_wild", []):
            used = {sub for x in maps if x["name"] == m["name"] and not x.get("areas") for sub in x.get("ws") or []}
            mine = set(m.get("ws") or [])
            for r in area["rows"]:
                if r.get("sub") in used and r.get("sub") not in mine:
                    continue
                sub = "" if r.get("sub") in used else r.get("sub", "")
                picked.append((r, sub + " · " if sub else ""))
        for r, tag in picked:
            variants = [(" · " + " / ".join(parts), d) for parts, d in r["g"]] if "g" in r else [("", r.get("d"))]
            for when, d in variants:
                if not d:
                    continue
                rows = lambda xs: [[(shown or {}).get(e[0], e[0]), e[1], str(e[2]).lstrip("L").replace("-", "–")] for e in xs]
                if r["m"] in WALK_WORDS:
                    wild.append([tag + WALK_WORDS[r["m"]] + when, rows(d)])
                elif r["m"] == "Fish" and isinstance(d, dict):
                    for rod, rr in d["fish"]:
                        wild.append([tag + RODS.get(rod, rod) + when, rows(rr)])
                elif r["m"] != "Static" and isinstance(d, list) and d and isinstance(d[0][1], (int, float)):
                    wild.append([tag + r["m"] + when, rows(d)])
        # pins, with items at one spot grouped (itemPins)
        pins, spot = [], {}
        for pin in m["pins"]:
            kind = pin[0]
            if kind != "item":
                p = {"k": kind, "x": pin[1], "y": pin[2], "t": move_label(pin[3]), "to": pin[4], "d": move_label(pin[5])}
                if kind in ("building", "indoor"):
                    p["c"] = [[a, move_label(b)] for a, b in pin[6]]
                if kind == "trainer":
                    p["tr"] = pin[6]
                pins.append(p)
                continue
            it = by_key.get(pin[3])
            if not it:
                continue
            desc = ATLAS_HOW.get(pin[5], pin[5]) + (" · " + pin[6] if pin[6] else "")
            tm = re.match(r"^(TM|HM)\d", it["n"]) is not None
            key = (pin[1], pin[2])
            p = spot.get(key)
            if not p:
                p = {"k": "tm" if tm else "item", "x": pin[1], "y": pin[2], "t": it["n"], "to": [], "d": desc, "c": [], "keys": []}
                spot[key] = p
                pins.append(p)
            if [it["k"], desc] in p["keys"]:
                continue
            p["c"].append([desc, it["n"]])
            p["keys"].append([it["k"], desc])
            if pin[5] == "h" and len(pin) > 7 and pin[7] is not None:
                p["f"] = pin[7]  # its flag, set once it's picked up (the app's item finder)
            if not tm:
                p["k"] = "item"
        for p in spot.values():
            if len(p["c"]) > 1:
                p["t"] = f"{len(p['c'])} Items"
                p["d"] = " / ".join(dict.fromkeys(d for d, _ in p["c"]))
            else:
                p["c"] = []
        # items in this area (renderItems): [name, how, item key, index of its pin or -1]
        items = []
        for it in ITEMS:
            for l in it.get("loc") or []:
                if l[0] != m["name"] or l[2] in ("p", "s"):
                    continue
                how = ATLAS_HOW.get(l[2], l[2]) + (" · " + l[3] if len(l) > 3 and l[3] else "")
                pin = next((i for i, p in enumerate(pins) if any(k == it["k"] and d.startswith(ATLAS_HOW.get(l[2], l[2])) for k, d in p.get("keys", []))), -1)
                items.append([it["n"], how, it["k"], pin])
        for k, kd, note in m.get("loose") or []:
            it = by_key.get(k)
            if it and not any(x[2] == k and x[1].startswith(ATLAS_HOW.get(kd, kd)) for x in items):
                items.append([it["n"], ATLAS_HOW.get(kd, kd) + " · " + (note + " · no fixed spot" if note else "No fixed spot"), k, -1])
        for p in pins:
            p.pop("keys", None)
        keep = {k: m[k] for k in ("id", "name", "w", "h", "links", "part", "im", "world", "region", "roomLabel", "scene", "floorPos", "annex", "areas") if k in m}
        if rom_number(m):
            keep["rom"] = rom_number(m)
            if any(m.get("crop") or []):
                keep["crop"] = m["crop"]  # the picture starts this far into the map (a ROMDocs page's Saffron City)
        keep.update({"wild": wild, "pins": pins, "items": items, "inWild": area is not None})
        out.append(keep)
    if platform(os.path.basename(dest)) in ("gb", "gbc"):
        # the Game Boy games' map names drop the possessive's apostrophe ("Loreleis Room"): put it back in map names,
        # room labels and door titles; a name the guide's wild areas use stays, as the Wild tab links it by name
        wild_names = {m["name"] for m in out if m["inWild"] or m.get("areas")}
        renamed = set()
        for m in out:
            for k in ("name", "roomLabel"):
                if m.get(k) and (k != "name" or m[k] not in wild_names) and possessive(m[k]) != m[k]:
                    renamed.add(m["id"])
                    m[k] = possessive(m[k])
            for p in m["pins"]:
                if p["k"] == "warp":
                    p["t"] = possessive(p["t"])
        print(f"  {len(renamed)} maps renamed with a possessive")
    flags_at = ad.get("flagsAt") or FLAGS_AT.get(os.path.basename(dest))  # the item finder: where the game keeps its flags
    json.dump({"maps": out, "trainers": ad.get("trainers") or [], "other": ad.get("other") or [],
               **({"flagsAt": flags_at} if flags_at else {}),
               "regions": ad.get("regions") or [r for r in ("Johto", "Kanto", "Sevii", "Hoenn") if any(m.get("region") == r for m in out)]
               + sorted({m["region"] for m in out if m.get("region") and m["region"] not in ("Johto", "Kanto", "Sevii", "Hoenn")})},
              open(os.path.join(dest, "atlas", "atlas.json"), "w"), ensure_ascii=False)
    return True


def possessive(name):
    """'Loreleis Room' -> "Lorelei's Room", 'Mr Brineys House' -> "Mr. Briney's House"; plurals stay ('Low Tide Stairs
    Room'). As tools/import_mmoatlas.py's, with é (Mr Pokémons House)."""
    name = re.sub(r"\bMr ", "Mr. ", name)
    name = re.sub(r"\b(Bill|Player)s (?=[A-Z])", r"\1's ", name)  # before another word too: "Bills Older Sisters House"
    name = re.sub(r"\bKriss (?=[A-Z])", "Kris's ", name)  # Orange's player Kris, whose name ends in s
    return re.sub(r"\b([A-Z][a-zé]+)s (Room|House)\b", lambda g: g[0] if g[1] in ("Stair", "Event") or g[1].endswith("s")
                  else f"{g[1]}s' {g[2]}" if g[1] == "Sibling" else f"{g[1]}'s {g[2]}", name)  # (not "Glass House", "Boss Room")


assert possessive("Glass House") == "Glass House" and possessive("Boss Room") == "Boss Room"
assert possessive("Bills Older Sisters House") == "Bill's Older Sister's House" and possessive("Players House 1F") == "Player's House 1F"
assert possessive("Day Of Week Siblings House") == "Day Of Week Siblings' House"
assert possessive("Kriss Neighbors House") == "Kris's Neighbor's House"
assert possessive("Loreleis Room") == "Lorelei's Room" and possessive("Mr Brineys House") == "Mr. Briney's House"
assert possessive("Low Tide Stairs Room") == "Low Tide Stairs Room" and possessive("Mr Pokémons House") == "Mr. Pokémon's House"
assert possessive("Indigo Plateau · Lances Room") == "Indigo Plateau · Lance's Room" and possessive("Bills House") == "Bill's House"


def event_flags(src):
    """{EVENT_X: its number} from a pokecrystal-based source's constants/event_flags.asm (const_def, const, const_skip,
    const_next), for the item finder: a hidden item's event flag is set once it's picked up."""
    out, n = {}, 0
    for line in open(os.path.join(src, "constants", "event_flags.asm"), encoding="utf-8", errors="replace"):
        w = line.split(";")[0].split()
        if not w:
            continue
        arg = (lambda s: int(s.replace("$", "0x"), 0) if s and re.fullmatch(r"\$?[0-9a-fA-Fx]+", s) else None)(w[1].rstrip(",") if len(w) > 1 else "")
        if w[0] == "const_def":
            n = arg or 0
        elif w[0] == "const_next" and arg is not None:
            n = arg
        elif w[0] == "const_skip":
            n += arg or 1
        elif w[0] == "const" and len(w) > 1:
            out[w[1]] = n
            n += 1
    return out


def rom_number(m):
    """The map's number in the game, as the game keeps it while you play (the app's Follow reads it from the running
    game): [group, number] on Game Boy Color and Game Boy Advance, [number] on Game Boy; then the ROM, from 1, for a
    game in several ROMs (its second ROM's maps reuse the first's numbers). An importer that knows its
    maps by name sets "rom" itself; the rest key their maps "group.number" ("group-number" on ROMDocs' pages). None
    for a map the game doesn't number."""
    if m.get("rom"):
        return m["rom"]
    k = m.get("key")
    if isinstance(k, int):
        return [k]
    if isinstance(k, str) and re.fullmatch(r"\d+[.-]\d+", k):  # "3.43" from our readers, "3-43" on ROMDocs' pages
        # a game in several ROMs (Elysium): the ROM's number after the map's, from the second on
        return [int(x) for x in re.split(r"[.-]", k)] + ([m["romPart"]] if m.get("romPart") else [])
    return None


def with_gaps(const, slug):
    """const, with what tools/import_romgaps.py read from the guide's ROM where the page has nothing: a whole constant
    the page lacks (ITEMS), empty fields of its DX and MV entries (tutor moves, held items), and Pokémon its encounters
    name but its Pokédex lacks (DXADD: their entries, sprites in "spr"). The page's values win."""
    path = os.path.join(ROMGAPS, slug + ".json")
    if not os.path.isfile(path):
        return const
    gaps = json.load(open(path, encoding="utf-8"))

    add = gaps.get("DXADD", [])

    def c(name):
        v, g = const(name), gaps.get(name)
        if name == "DX" and v is not None:
            return [dict(e, **{f: x for f, x in (g or {}).get(e["k"], {}).items() if not e.get(f)}) for e in v] + add
        if name == "MV" and v is not None:
            return {k: dict(m, **{f: x for f, x in (g or {}).get(k, {}).items() if not m.get(f)}) for k, m in v.items()}
        if name == "SPR" and add:
            return dict(v or {}, **{e["k"]: e["spr"] for e in add if "spr" in e})
        if name == "NAMEKEY" and add:
            return dict(v or {}, **{e["n"]: e["k"] for e in add})
        return v if g is None else v or g
    return c


def versioned(const, ver, slug=""):
    """The guide's data for one game version. ALT holds what the other version changes; this applies it the way the
    guide's page does when you pick that version (Aesthetic Red: Normal / Faithful). A guide's modes swap whole
    constants instead (Silver Mirror: DATA_G for DATA)."""
    swap = GUIDE.get(slug, {}).get("modes", {}).get("swap", {})
    if ver and swap:
        return lambda name: const(swap.get(name, name))
    ALT = const("ALT")
    if not ver or not ALT:
        return const
    cache = {}

    def c(name):
        if name not in cache:
            v = const(name)
            if name == "DX":
                v = [dict(e, **ALT.get("DX", {}).get(e["k"], {})) for e in v]
            elif name == "MV":
                v = dict(v or {}, **ALT.get("MV", {}))
            elif name in ("IM", "PL", "SPR") and name in ALT:
                v = ALT[name]
            elif name == "DEX":
                v = {n: dict(d, t=ALT["DEX"][n]["t"]) if n in ALT.get("DEX", {}) else d for n, d in (v or {}).items()}
            elif name == "ITEMS":
                v = [dict(e, loc=ALT["ITEMS"][e["k"]]) if e["k"] in ALT.get("ITEMS", {}) else e for e in v or []]
            cache[name] = v
        return cache[name]
    return c


def versions(html, slug=""):
    """The guide's game versions from its header switch: [[folder, label]], the first (its default) at the pack's root.
    A guide's modes (GUIDE) come with a third part, what the mode changes."""
    modes = GUIDE.get(slug, {}).get("modes")
    if modes:
        return modes["versions"]
    found = re.findall(r'data-v="(\w+)"[^>]*>([^<]+)<', html)
    return [["" if i == 0 else v, label] for i, (v, label) in enumerate(found)]


def hidden_areas(slug):
    """The guide's areas whose maps tools/import_romatlas.py left out as the base game's leftovers ("hide": Ceruleum's
    Altering Cave, Battle Pike and Battle Pyramid, with Emerald's own tables): their lists aren't the hack's."""
    path = os.path.join(ROMATLAS, slug + ".json")
    return set(json.load(open(path))["ATLASDATA"].get("hide", [])) if os.path.isfile(path) else set()


def import_guide(slug, names, ver="", page=None):
    """ver: a game version's folder ("f"): only its dex.db and sprites are built there, beside the default version's.
    page: (html, const) for a guide that isn't a ROMDocs page (tools/import_pc.py): const(name) gives the same data a
    ROMDocs page holds, plus CREDIT and PACKDATE ("YYYY-MM-DD", the pack version's date)."""
    html, raw = page or (open(os.path.join(SRC, slug, "index.html"), encoding="utf-8").read(), None)
    const = versioned(raw or with_gaps(consts(html), slug), ver, slug)
    shared_sprites = ver and GUIDE.get(slug, {}).get("modes")  # a mode changes encounters only: sprites stay at the root
    DATA, DX, SPR, IM, PL = const("DATA"), const("DX"), const("SPR"), const("IM"), const("PL")
    NAMEKEY, TYPES = const("NAMEKEY") or {}, const("DEX") or {}  # DEX: types of every species in the encounters
    if not isinstance(DATA, list) or not isinstance(DX, list):
        print(f"{slug}: skipped, its encounters or Pokédex aren't plain data")
        return False
    if not raw:
        DATA = [a for a in DATA if a["name"] not in hidden_areas(slug)]
    name = names.get(slug) or const("HACKNAME") or slug
    region = const("REGION") or name

    dest = os.path.join(OUT, slug, ver) if ver else os.path.join(OUT, slug)
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(os.path.join(dest, "sprites") if not shared_sprites else dest)
    db = sqlite3.connect(os.path.join(dest, "dex.db"))
    # item and item_category: the app's (PokeMMO's Items tab) needs a category; a guide's item may have none
    for (sql,) in sqlite3.connect(APP_DB).execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"
                                                  " AND tbl_name NOT IN ('item', 'item_category') ORDER BY type DESC"):
        db.execute(sql)
    db.executescript("""
        ALTER TABLE pokemon ADD COLUMN num INTEGER;
        ALTER TABLE pokemon ADD COLUMN info TEXT;
        ALTER TABLE pokemon ADD COLUMN ev TEXT;
        ALTER TABLE pokemon ADD COLUMN stats TEXT;
        ALTER TABLE pokemon ADD COLUMN abilities TEXT;
        ALTER TABLE location ADD COLUMN detail TEXT;
        ALTER TABLE location ADD COLUMN note TEXT;
        ALTER TABLE location ADD COLUMN needs TEXT;
        ALTER TABLE location ADD COLUMN kind TEXT;
        ALTER TABLE location ADD COLUMN evening TEXT;
        CREATE TABLE move(key TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT, kind TEXT, power TEXT, accuracy TEXT,
            pp INTEGER, description TEXT, effect TEXT);
        CREATE TABLE evolution(from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, how TEXT, mega INTEGER NOT NULL);
        CREATE TABLE item_category(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE item(id INTEGER PRIMARY KEY, name TEXT NOT NULL, category INTEGER, description TEXT, icon INTEGER,
            price INTEGER, places TEXT, key TEXT, move TEXT);
    """)

    def sprite_files(i, s):
        """front, back and both shiny sprites for one DX entry; SPR is [front, back, palette]."""
        for idx, suffix in ((s[0], ""), (s[1], "b")):
            png = base64.b64decode(IM[idx] if isinstance(idx, int) else idx)
            open(os.path.join(dest, "sprites", f"{i:03d}{suffix}.png"), "wb").write(png)
            pal = PL[s[2]] if PL and isinstance(s[2], int) else s[2] if isinstance(s[2], str) else None  # (with_gaps: inline)
            if pal:
                open(os.path.join(dest, "sprites", f"{i:03d}{suffix}s.png"), "wb").write(shiny(png, pal))

    ids = {}
    for i, e in enumerate(DX, 1):
        ids[e["k"]] = i
        t = [x.capitalize() for x in e["t"]]
        sprite = None
        if SPR and e["k"] in SPR and IM:
            if not shared_sprites:
                sprite_files(i, SPR[e["k"]])
            sprite = i
        info = {k: e[k] for k in ("cat", "tx", "h", "w", "s", "ev", "ab", "g", "eg", "cy", "fr", "ex", "gr", "co",
                                   "lv", "tm", "tu", "eggm", "nl", "nt", "nu", "ne", "mg", "tg", "rn", "st", "hi", "bs") if k in e}
        if e["k"] in (const("ROAM") or {}):  # a roaming Pokémon: the guide says when, above where it's found
            info["roam"] = const("ROAM")[e["k"]].rstrip(".")
        db.execute("INSERT INTO pokemon(id, name, type1, type2, catch_rate, hp, sprite, kanto_dex, johto_dex, hoenn_dex,"
                   " sinnoh_dex, unova_dex, egg_groups, held_items, num, info, ev, stats, abilities)"
                   " VALUES (?,?,?,?,?,?,?,0,0,0,0,0,?,NULL,?,?,?,?,?)",
                   (i, e["n"], t[0], t[1] if len(t) > 1 else None, e.get("ca") or 0, e["s"][0], sprite,
                    ", ".join(e.get("eg") or []) or None, e["no"], json.dumps(info, ensure_ascii=False),
                    ",".join(str(x) for x in e.get("ev") or [0] * 6), ",".join(str(x) for x in e["s"]),
                    ", ".join(ab[0] for ab in e.get("ab") or [])))

    for key, m in (const("MV") or {}).items():
        db.execute("INSERT INTO move VALUES (?,?,?,?,?,?,?,?,?)", (key, m["n"], m.get("t"), m.get("k"), str(m.get("p", "")),
                   str(m.get("a", "")), m.get("pp"), m.get("d"), m.get("x")))
    for e in const("EDGES") or []:
        if e["a"] in ids and e["b"] in ids:
            db.execute("INSERT INTO evolution VALUES (?,?,?,?)", (ids[e["a"]], ids[e["b"]], e.get("t"), e.get("mg") or 0))

    items = const("ITEMS") or []
    if items:
        if not ver:
            os.makedirs(os.path.join(dest, "items"))
        icons = const("ITIMG") or []
        m = re.search(r"\bconst\s+KINDL\s*=\s*\{([^}]*)\}", html)  # how an item is had: a JS object, not JSON
        how = raw("KINDL") if raw else dict(re.findall(r"(\w+):'([^']*)'", m.group(1))) if m else const("KINDL") or {}
        for c, cname in enumerate(const("ITCATS") or []):
            db.execute("INSERT INTO item_category VALUES (?,?)", (c, cname))
        for n, it in enumerate(items, 1):
            icon = it.get("im")
            if isinstance(icon, int) and icon < len(icons):
                if not ver:  # icons are the same in every version: kept once, at the pack's root
                    open(os.path.join(dest, "items", f"{icon}.png"), "wb").write(base64.b64decode(icons[icon]))
            else:
                icon = None
            # places: [area, how in the guide's words (Ground item, Shop...), note]
            places = [[l[0], how.get(l[2], l[2]), l[3] if len(l) > 3 else ""] for l in it.get("loc") or []]
            db.execute("INSERT INTO item VALUES (?,?,?,?,?,?,?,?,?)", (n, it["n"], it.get("c"), it.get("d"), icon, it.get("pr"),
                       json.dumps(places, ensure_ascii=False), it.get("k"), it.get("mv")))  # mv: the move a TM teaches

    unknown, stubs = set(), set()
    shown = {}  # an encounter's name -> its Pokédex entry's ("Shellos (East Sea)" -> "Shellos"): the Atlas links by name
    rows = 0
    evening = any("Evening" in labels for a in DATA for r in a["rows"] for labels, _ in r.get("g", []))
    for area in DATA:
        for row in area["rows"]:
            # one row per Pokémon, rod, level range and note, with its chance in each part of the day
            found = {}
            for part, table in by_part(row).items():
                for rod, e in flat(table):
                    species = e[0]
                    key = NAMEKEY.get(species) or find(species, ids)
                    if key is None and "stub:" + species in ids:
                        key = "stub:" + species
                    elif key is None and re.fullmatch(r"[A-Z][\w .'’:-]*", species):
                        # in the encounters but not in ROMDocs' Pokédex: a bare entry (no number, sprite or catch
                        # rate) so its encounters still show, typed only when the guide's DEX knows its types
                        # (Elysium's Zorua: just a name, as the guide's page shows it)
                        key = "stub:" + species
                        ids[key] = max(ids.values()) + 1
                        t = [x.capitalize() for x in TYPES.get(species, {}).get("t") or [""]]
                        db.execute("INSERT INTO pokemon(id, name, type1, type2, catch_rate, hp, sprite, kanto_dex, johto_dex,"
                                   " hoenn_dex, sinnoh_dex, unova_dex, num) VALUES (?,?,?,?,0,0,NULL,0,0,0,0,0,0)",
                                   (ids[key], species, t[0], t[1] if len(t) > 1 else None))
                        stubs.add(species)
                    if key is None:
                        unknown.add(species)
                        continue
                    if species not in shown:
                        shown[species] = db.execute("SELECT name FROM pokemon WHERE id=?", (ids[key],)).fetchone()[0]
                    static = isinstance(e[1], str)  # [species, "L5", note]: no chance, a note instead
                    lv = e[1] if static else e[2]
                    note = e[2] if static and len(e) > 2 else None
                    slot = found.setdefault((rod, ids[key], str(lv), note), {})
                    if static:
                        slot[part] = ""
                    else:
                        slot[part] = slot.get(part, 0) + e[1] if isinstance(e[1], (int, float)) else e[1]
            full = area["name"] + (" " + row["sub"] if row.get("sub") else "")
            needs = row.get("hm") if row.get("hm") not in (None, "", "None") else None
            for (rod, mon, lv, note), at in found.items():
                lo, hi = levels(lv)
                cell = lambda p: chance(at[p]) if p in at else "--"
                db.execute("INSERT INTO location VALUES (?,?,?,?,?,0,?,?,'Any',?,?,?,?,?,?,?,?,?)",
                           (mon, region, area["name"], full, row["m"], lo, hi,
                            cell("Morning"), cell("Day"), cell("Night"), region + "|" + clean(area["name"]),
                            rod, note, needs, KIND.get(area.get("kind"), area.get("kind")), cell("Evening") if evening else None))
                rows += 1
    db.commit()
    db.execute("VACUUM")
    db.close()
    if ver:
        print(f"{slug}: version {ver}: {len(DX)} Pokémon, {rows} encounter rows")
        return True

    if const("PACKDATE"):
        dates = [const("PACKDATE")]
    else:
        updates = json.load(open(os.path.join(SRC, "updates.json")))
        dates = [e["date"] for e in updates.get("entries", []) if slug in e.get("hacks", [])]
    # shortcut: two ROMDocs updates on the same day give the same version; bump FORMAT to force a new one
    # PACKREV: a guide from elsewhere (import_pc.py) bumps it when its own output changes; GUIDE "rev": one ROMDocs
    # guide whose pack changed here (Aesthetic Red: its gyms' tables), so installed copies update
    from_rom = not raw and not script_json(html, "atlasdata") and os.path.isfile(os.path.join(ROMATLAS, slug + ".json"))
    version = int(max(dates, default="2026-01-01").replace("-", "")) * 100 + FORMAT + (const("PACKREV") or 0) \
        + (ROMATLAS_REV if from_rom else 0) + GUIDE.get(slug, {}).get("rev", 0)
    guide = {**DEFAULT, **GUIDE.get(slug, {})}
    info = const("INFO") or info_doc.build(html, dest)  # Info as data (Gen 3 Evolved) or as a written page (RiverTeal)
    if isinstance(info, list):  # Info as data sections (Lazarus): drawn like a written page
        info = info_doc.from_sections(info)
    if isinstance(info, dict) and "TUT" in info:
        # a tutor's place links to its area in Wild Encounters: the guide gives the area's index, the app goes by name
        info["TUT"] = [[loc, DATA[i]["name"] if 0 <= i < len(DATA) else None, ms] for loc, i, ms in info.get("TUT", [])]
    if isinstance(info, dict):
        json.dump(info, open(os.path.join(dest, "info.json"), "w"), ensure_ascii=False)
    atlas = import_atlas(html, dest, DATA, items, raw, shown)
    tabs = ["dex"] + (["wild"] if rows else []) + (["items"] if items else []) + (["info"] if isinstance(info, dict) else []) \
        + (["atlas"] if atlas else []) + ["filters"]
    present = {r["m"] for a in DATA for r in a["rows"]}
    m = re.search(r"\bconst\s+METHODS\s*=\s*\[([^\]]*)\]", html)  # a JS array in single quotes, not JSON
    order = raw("METHODS") if raw else re.findall(r"'([^']*)'", m.group(1)) if m else []
    methods = [x for x in order if x in present] + sorted(present - set(order))
    alt = const("ALT") or {}
    types = [t for t in TYPE_ORDER if any(t in (e.get("t") or []) for e in DX + list(alt.get("DX", {}).values()))]  # either version's
    # the guide's times of day, as its page shows them: its DAYPARTS, else Day/Night where tables differ, else none
    parts = {p for a in DATA for r in a["rows"] for p in (
        [l for labels, _ in r["g"] for l in labels] if "g" in r else ["Day", "Night"] if r.get("n", "same") != "same" else [])}
    times = [p for p in PARTS if p in parts]
    json.dump({"id": slug, "name": name, "platform": const("PLATFORM") or platform(slug), "version": version, "tabs": tabs,
               "credit": (const("CREDIT") or CREDIT) + (" Maps read from the game itself." if from_rom else "")
               + (" Where ROMDocs has gaps, filled in from the game itself." if os.path.isfile(os.path.join(ROMGAPS, slug + ".json")) else ""),
               "filters": [f for f in guide["filters"] if f != "time" or times], "methods": methods,
               "types": [t.capitalize() for t in types], "times": times, "region": const("REGION") or "",
               "versions": versions(html, slug) if alt or guide.get("modes") else [],
               "versionsTitle": guide.get("modes", {}).get("title", "Game version"),
               "dayparts": [d for d in const("DAYPARTS") or [] if d[0] in times],  # [label, hours], as the guide notes them
               **({"followAt": FOLLOW_AT[slug]} if slug in FOLLOW_AT else {}),
               **({"rogueRun": const("ROGUERUN")} if const("ROGUERUN") else {})},  # Emerald Rogue's run (import_exrom.rogue_run)
              open(os.path.join(dest, "pack.json"), "w"), ensure_ascii=False, indent=1)
    print(f"{slug}: {name}, {len(DX)} Pokémon, {rows} encounter rows, {len(items)} items, tabs {tabs}, version {version}"
          + (f"; bare entries for {len(stubs)}" if stubs else "") + (f"; DROPPED, no data at all for {sorted(unknown)}" if unknown else ""))
    return True


def main(args):
    if not args:
        sys.exit(__doc__)
    names = {h["id"]: h["name"] for h in json.load(open(os.path.join(SRC, "updates.json"))).get("hacks", [])}
    slugs = sorted(d for d in os.listdir(SRC) if os.path.isfile(os.path.join(SRC, d, "index.html"))) if args == ["--all"] else args
    for slug in slugs:
        assert re.fullmatch(r"[a-z0-9-]+", slug), f"bad slug {slug!r}"
        try:
            import_guide(slug, names)
            html = open(os.path.join(SRC, slug, "index.html"), encoding="utf-8").read()
            if consts(html)("ALT") or GUIDE.get(slug, {}).get("modes"):
                for v in versions(html, slug)[1:]:
                    import_guide(slug, names, v[0])
        except Skip as e:
            shutil.rmtree(os.path.join(OUT, slug), ignore_errors=True)
            print(f"{slug}: skipped, {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
