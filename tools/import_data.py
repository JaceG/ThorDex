#!/usr/bin/env python3
"""Builds assets/dex.db, assets/sprites/ and assets/maps/ from two public sites:
PokeMMO Hub's pokedex and items pages (Pokémon, encounters, sprites, items and their icons) and Team Synergy's region maps (map images,
area shapes, markers).

Run from the project folder:  python3 tools/import_data.py [--refresh]
Downloads are kept in data-src/ (not in git). The site's script file names change with every site
build, so they are discovered from the page each time rather than hard-coded.
"""
import hashlib, json, pathlib, re, sqlite3, sys, urllib.error, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC, ASSETS = ROOT / "data-src", ROOT / "assets"
HUB = "https://pokemmohub.com"
SYNERGY = "https://synergymmo.com"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
REFRESH = "--refresh" in sys.argv


def get(url, name):
    """Download once into data-src/; returns the path."""
    f = SRC / name
    if REFRESH or not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120) as r:
            f.write_bytes(r.read())
    return f


def hub_chunks():
    """Every lazily loaded script the pokedex page can pull in, as local paths."""
    html = get(HUB + "/tools/pokedex/", "hub/pokedex.html").read_text(errors="replace")
    runtime = re.search(r'src="(/webpack-runtime-[0-9a-f]+\.js)"', html).group(1)
    rt = get(HUB + runtime, "hub/runtime.js").read_text()
    names = dict(re.findall(r'(\d+):"([0-9a-f]{8,40})"', rt[rt.index(".u="):rt.index('+"-"+')]))
    hashes = dict(re.findall(r'(\d+):"([0-9a-f]{20})"', rt[rt.index('+"-"+'):]))
    return [get(f"{HUB}/{n}-{hashes[k]}.js", f"hub/chunk-{n[:12]}.js") for k, n in names.items() if k in hashes]


def js_json(text, start_marker):
    """Pulls a JSON.parse('...') payload out of a script, starting at start_marker."""
    i = text.index(start_marker)
    raw = text[i:text.index("')", i)].replace("\\'", "'")
    return json.loads(re.sub(r"\\\\", r"\\", raw))


def clean(name):
    """How place names are compared across the two sites: lowercase letters and digits only."""
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


# Map areas whose name matches no Hub location by itself (checked 2026-11-26).
AREA_ALIASES = {"granite cave entrance": "granite cave", "granite cave 1f": "granite cave", "granite cave b1f": "granite cave"}


def synergy_regions():
    """Team Synergy's maps, one list of maps per region, in the site's order."""
    html = get(SYNERGY + "/region-maps/", "synergy/region-maps.html").read_text(errors="replace")
    index = get(SYNERGY + re.search(r'src="(/js/index\.[^"]+\.js)"', html).group(1), "synergy/index.js").read_text(errors="replace")
    chunk = re.search(r'RegionMaps\.[A-Za-z0-9_-]+\.js', index).group(0)
    text = get(f"{SYNERGY}/js/{chunk}", "synergy/RegionMaps.js").read_text(errors="replace")
    found = []
    for quote in "`'":
        for m in re.finditer(r"JSON\.parse\(" + quote + r"(.*?)" + quote + r"\)", text, flags=re.S):
            for candidate in (m.group(1), m.group(1).replace("\\'", "'"), m.group(1).replace("\\\\", "\\")):
                try:
                    data = json.loads(candidate)
                except ValueError:
                    continue
                if data and isinstance(data[0], dict) and "map" in data[0]:
                    found.append((m.start(), data))
                break
    return [maps for _, maps in sorted(found, key=lambda f: f[0])]


# the site's own typos and spellings in the Map tab's place labels, as the games write them. Only what's shown: places
# are matched by their lowercased names, and these then match the checklist's headings ("GOLDENROD CITY")
LABELS = {"Saffron CIty": "Saffron City", "GoldenRod": "Goldenrod City", "Vermillion City": "Vermilion City",
          "Sunnyshore City": "Sunyshore City"}


def import_maps(db, hub_keys):
    """Writes map, area, marker and switch tables and copies the map images. Returns a report line."""
    db.executescript("""
        CREATE TABLE map(id TEXT PRIMARY KEY, region TEXT NOT NULL, name TEXT NOT NULL, image TEXT NOT NULL,
            width INTEGER NOT NULL, height INTEGER NOT NULL, parent TEXT, position INTEGER NOT NULL);
        CREATE TABLE area(id TEXT PRIMARY KEY, map_id TEXT NOT NULL, region TEXT NOT NULL, name TEXT NOT NULL,
            kind TEXT, points TEXT NOT NULL, loc_key TEXT, name_key TEXT NOT NULL);
        CREATE TABLE marker(map_id TEXT NOT NULL, label TEXT NOT NULL, kind TEXT, x REAL NOT NULL, y REAL NOT NULL);
        CREATE TABLE switch(map_id TEXT NOT NULL, label TEXT NOT NULL, target_map TEXT NOT NULL, points TEXT NOT NULL);
        -- suggested paths: stored for the switched-off "paths" layer (see FILTERS.md)
        CREATE TABLE path(map_id TEXT NOT NULL, data TEXT NOT NULL);
    """)
    areas = matched = 0
    unmatched, skipped = [], []
    position = 0
    for maps in synergy_regions():
        region = maps[0]["id"].split("-")[0].capitalize()
        images = {}
        for m in maps:
            try:
                images[m["id"]] = get(f"{SYNERGY}/{m['map']['image']}", "synergy/" + m["map"]["image"]).read_bytes()
            except urllib.error.HTTPError:
                skipped.append(m["name"])  # the site itself has no image for this map
        ids = set(images)
        for m in maps:
            if m["id"] not in ids:
                continue
            image = m["map"]["image"]
            target = ASSETS / image.removeprefix("images/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(images[m["id"]])
            parent = m.get("returnMapId")
            db.execute("INSERT INTO map VALUES(?,?,?,?,?,?,?,?)", (m["id"], region, m["name"], image.removeprefix("images/"),
                       m["map"]["width"], m["map"]["height"], parent if parent != m["id"] else None, position))
            position += 1
            for a in m.get("areas") or []:
                if len(a["points"]) < 3:
                    continue  # a single point is not a shape that can be tapped
                names = [a["name"], a.get("normalizedLocation") or "", (a.get("encounterMatch") or {}).get("normalizedLocation") or ""]
                names += a.get("encounterAliases") or []
                keys = [clean(n) for n in names if n]
                keys += [AREA_ALIASES[k] for k in keys if k in AREA_ALIASES]
                key = next((f"{region}|{k}" for k in keys if f"{region}|{k}" in hub_keys), None)
                areas += 1
                matched += key is not None
                if key is None:
                    unmatched.append(f"{region} {a['name']}")
                # the site lists a region's areas under its first map and says which map each belongs to
                if a.get("mapId") and a["mapId"] not in ids:
                    continue  # belongs to a map that was skipped
                map_id = a.get("mapId") or m["id"]
                db.execute("INSERT OR IGNORE INTO area VALUES(?,?,?,?,?,?,?,?)",
                           (a["id"], map_id, region, a["name"], a.get("kind"), json.dumps(a["points"]), key,
                            f"{region}|{clean(a['name'])}"))
            for k in m.get("markers") or []:
                db.execute("INSERT INTO marker VALUES(?,?,?,?,?)", (m["id"], LABELS.get(k["label"], k["label"]), k.get("kind"), k["x"], k["y"]))
            for t in m.get("switchTriggers") or []:
                if t["targetMapId"] not in ids:
                    continue
                db.execute("INSERT INTO switch VALUES(?,?,?,?)", (m["id"], t["label"], t["targetMapId"], json.dumps(t["points"])))
            for path in m.get("paths") or m.get("suggestedPaths") or []:
                db.execute("INSERT INTO path VALUES(?,?)", (m["id"], json.dumps(path)))
    return (f"maps: {position}   areas: {areas}, {matched} matched to a Hub location\n"
            f"areas with no Hub location: {', '.join(unmatched) or 'none'}\n"
            f"maps skipped because the site has no image for them: {', '.join(skipped) or 'none'}")


# The Hub's item categories (null for TMs and a few others), in the order the Items tab shows them
# Cosmetics (the Hub's 6) are left out: no icons on the Hub, and one shared description (Jace, 2026-12-07).
ITEM_GROUPS = [("Items", 0), ("Poké Balls", 1), ("Berries", 2), ("Seeds", 3), ("TMs", "tm"), ("Event Bags", 4),
               ("Particle Effects", 5)]


def item_group(n):
    """An item's place in ITEM_GROUPS. The Hub calls its uncategorised items "Item", except TMs and particles."""
    c, name = n["category"], n["n"]["en"]
    if c is None:
        c = "tm" if name.startswith(("TM ", "HM ")) else 5 if name.endswith("Particle Effect") else 0
    return next(i for i, (_, k) in enumerate(ITEM_GROUPS) if k == c)


def tidy_text(s):
    """The game's description, wrapped for its own text box: lines joined, blank-line paragraphs kept."""
    return "\n\n".join(" ".join(l.strip() for l in p.split("\n") if l.strip()) for p in (s or "").split("\n\n")).strip()


def import_items(db):
    """The Hub's item list (names, descriptions, icons, its categories). It has no prices or places."""
    nodes = json.loads(get(HUB + "/page-data/items/page-data.json", "hub/items/page-data.json").read_text())
    nodes = [n for n in nodes["result"]["data"]["allPokemmo"]["nodes"]
             if (n.get("n") or {}).get("en") and n["category"] != 6]  # one has no name
    db.executescript("""
        CREATE TABLE item_category(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE item(id INTEGER PRIMARY KEY, name TEXT NOT NULL, category INTEGER NOT NULL, description TEXT,
            icon INTEGER, price INTEGER, places TEXT, key TEXT, move TEXT);
    """)
    db.executemany("INSERT INTO item_category VALUES(?,?)", [(i, g) for i, (g, _) in enumerate(ITEM_GROUPS)])
    (ASSETS / "items").mkdir(parents=True, exist_ok=True)
    no_icon = []
    for i, n in enumerate(sorted(nodes, key=lambda n: (item_group(n), n["n"]["en"].lower()))):
        icon = n["_id"]  # the Hub's own id names its icon file, not the game's item_id
        try:
            (ASSETS / "items" / f"{icon}.png").write_bytes(get(f"{HUB}/item/{icon}.png", f"hub/item/{icon}.png").read_bytes())
        except urllib.error.HTTPError:
            icon = None
            no_icon.append(n["n"]["en"])
        db.execute("INSERT INTO item VALUES(?,?,?,?,?,NULL,NULL,?,NULL)",
                   (i, n["n"]["en"], item_group(n), tidy_text((n.get("d") or {}).get("en")), icon, n["slug"]))
    return f"items: {len(nodes)}   without an icon ({len(no_icon)}): {', '.join(no_icon[:12])}{' …' if len(no_icon) > 12 else ''}"


def main():
    assert tidy_text("A spray-type\nmedicine.\n\nIt is\npopular.") == "A spray-type medicine.\n\nIt is popular.", "tidy_text"
    assert item_group({"category": None, "n": {"en": "TM - Egg Bomb"}}) == 4 and item_group({"category": None, "n": {"en": "Hasty Nature Herb"}}) == 0
    chunks = [c.read_text(errors="replace") for c in hub_chunks()]
    mons = js_json(next(c for c in chunks if '"location_name_full"' in c), '[{"id":1,"name":"Bulbasaur"')
    # the catch-rate table the Hub's page actually uses (it differs from catch_rate for three Pokémon)
    rates = {r["id"]: r["rate"] for r in js_json(next(c for c in chunks if "veloxball" in c and '"rate":45' in c), '[{"id":1,"rate":45}')}
    # each Pokémon's number in the five regional dexes (0 = not in that dex)
    regional = {r["id"]: r for r in js_json(next(c for c in chunks if '"kanto":' in c and '"sinnoh":' in c), '[{"id":0,"kanto":')}
    page = json.loads(get(HUB + "/page-data/tools/pokedex/page-data.json", "hub/page-data.json").read_text())
    sprite_url = {e["node"]["name"]: e["node"]["childImageSharp"]["gatsbyImageData"]["images"]["fallback"]["src"]
                  for e in page["result"]["data"]["allFile"]["edges"]}

    (ASSETS / "sprites").mkdir(parents=True, exist_ok=True)
    db_path = ASSETS / "dex.db"
    db_path.unlink(missing_ok=True)
    db = sqlite3.connect(db_path)
    db.executescript("""
        CREATE TABLE pokemon(id INTEGER PRIMARY KEY, name TEXT NOT NULL, type1 TEXT NOT NULL, type2 TEXT,
            catch_rate INTEGER NOT NULL, hp INTEGER NOT NULL, sprite INTEGER,
            kanto_dex INTEGER NOT NULL, johto_dex INTEGER NOT NULL, hoenn_dex INTEGER NOT NULL, sinnoh_dex INTEGER NOT NULL, unova_dex INTEGER NOT NULL,
            egg_groups TEXT, held_items TEXT);
        CREATE TABLE location(pokemon_id INTEGER NOT NULL, region TEXT NOT NULL, name TEXT NOT NULL,
            name_full TEXT NOT NULL, method TEXT NOT NULL, horde INTEGER NOT NULL, min_level INTEGER, max_level INTEGER,
            season TEXT NOT NULL, morning TEXT, day TEXT, night TEXT, loc_key TEXT NOT NULL);
        CREATE INDEX location_pokemon ON location(pokemon_id);
        CREATE INDEX location_key ON location(loc_key);
    """)
    no_sprite, rows = [], 0
    hub_keys = set()  # every "Region|place name" the Hub has encounters for
    by_name = {}  # alternate forms (Deoxys, Rotom…) have no sprite of their own: they borrow the base form's
    for m in mons:
        key = "%03d" % m["id"]
        if key in sprite_url:
            (ASSETS / "sprites" / f"{key}.png").write_bytes(get(HUB + sprite_url[key], f"hub/sprites/{key}.png").read_bytes())
            by_name.setdefault(m["name"], m["id"])
    for m in mons:
        sprite = m["id"] if "%03d" % m["id"] in sprite_url else by_name.get(m["name"])
        if sprite is None:
            no_sprite.append(m["name"])
        t = [x.capitalize() for x in m["types"]]
        reg = regional.get(m["id"], {})
        db.execute("INSERT INTO pokemon VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            m["id"], m["name"], t[0], t[1] if len(t) > 1 and t[1] != t[0] else None,
            rates.get(m["id"], m["catch_rate"]), m["stats"]["hp"], sprite,
            *(reg.get(k, 0) for k in ("kanto", "johto", "hoenn", "sinnoh", "unova")),
            ",".join(m.get("egg_groups") or []), ", ".join(h["name"] for h in m.get("held_items") or [])))
        for l in m["locations"]:
            hub_keys.add(f"{l['region_name']}|{clean(l['location_name'])}")
            db.execute("INSERT INTO location VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                m["id"], l["region_name"], l["location_name"], l["location_name_full"], l["type"],
                3 if l["is_horde_3x"] else 5 if l["is_horde_5x"] else 0, l["min_level"], l["max_level"],
                l["season"], l["rarity_morning"], l["rarity_day"], l["rarity_night"],
                f"{l['region_name']}|{clean(l['location_name'])}"))
            rows += 1
    map_report = import_maps(db, hub_keys)
    item_report = import_items(db)
    db.commit()
    db.execute("VACUUM")
    db.close()
    # the app copies dex.db out of the APK again whenever this changes
    (ASSETS / "dex.version").write_text(hashlib.sha1(db_path.read_bytes()).hexdigest()[:12])

    print(f"pokemon: {len(mons)}   location rows: {rows}   sprite files: {len(by_name)}")
    print(f"without a sprite ({len(no_sprite)}): {', '.join(no_sprite[:12])}{' …' if len(no_sprite) > 12 else ''}")
    print(map_report)
    print(item_report)
    print(f"dex.db: {db_path.stat().st_size // 1024} KB   version: {(ASSETS / 'dex.version').read_text()}")


if __name__ == "__main__":
    main()
