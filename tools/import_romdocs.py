#!/usr/bin/env python3
"""Builds guide packs from ROMDocs by veturian (https://veturian.github.io/pokemon/, github.com/veturian/pokemon).

  git clone --depth 1 https://github.com/veturian/pokemon.git data-src/romdocs   # once; later: git -C data-src/romdocs pull
  python3 -I tools/import_romdocs.py ceruleum [more slugs...]    # or --all
  python3 -I tools/make_pack.py data-src/packs/ceruleum data-src/packs-out

Each guide is one <slug>/index.html with its data in JSON constants (DATA encounters, DX Pokédex, IM/SPR sprites...).
This writes data-src/packs/<slug>/ in the app's dex.db layout (the same tables as PokeMMO's assets/dex.db, plus
pokemon.num, the hack's own dex number) with sprites/<id>.png. The folder is rebuilt from scratch on every run.

The pack version is the date of the guide's latest entry in ROMDocs' updates.json, then FORMAT, so pulling ROMDocs
and running this again only offers installed copies an update when the guide or this script changed.
"""
import base64, json, os, re, shutil, sqlite3, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data-src", "romdocs")
OUT = os.path.join(ROOT, "data-src", "packs")
APP_DB = os.path.join(ROOT, "assets", "dex.db")  # its schema is the layout the app reads
FORMAT = 1  # bump when this script's output changes, so every pack gets a new version
CREDIT = "Encounters, Pokédex data and sprites from ROMDocs by veturian (veturian.github.io/pokemon), used as published there."

# ROMDocs' methods in the words PokeMMO's filter chips use, so the Method filter works; the rest keep their own name
ROD = {"OLD ROD": "Old Rod", "GOOD ROD": "Good Rod", "SUPER ROD": "Super Rod"}
METHOD = {"Surf": "Water", "Rock Smash": "Rocks", "Fish": "Fishing"}
PARTS = ["Morning", "Day", "Night"]


class Skip(Exception):
    """A guide this script can't import as it is; it needs its own handling."""


def consts(html):
    """const(name) -> the JSON value of `const NAME = ...` (or let/var), or None if the page has no such constant."""
    dec = json.JSONDecoder()

    def const(name):
        m = re.search(r"\b(?:const|let|var)\s+" + name + r"\s*=\s*", html)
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
    if isinstance(rate, (int, float)):
        return f"{rate:g}%"
    return str(rate)


def by_part(row):
    """Morning/Day/Night -> that part's table. A table is a list of [species, rate, levels], or {"fish": [[rod, list]]}."""
    if "g" in row:  # gen 2 style: groups of parts sharing one table
        out = {}
        for labels, table in row["g"]:
            for label in labels:
                if label not in PARTS:
                    raise Skip(f"it has a time of day the app has no column for ({label})")
                out[label] = table
        return out
    night = row.get("n", "same")
    return {"Morning": row["d"], "Day": row["d"], "Night": row["d"] if night == "same" else night}


def flat(table, method):
    if isinstance(table, dict):
        for rod, entries in table["fish"]:
            for e in entries:
                yield ROD.get(rod, rod.title()), e[0], e[1], e[2]
    else:
        for e in table:
            yield method, e[0], e[1], e[2]


def import_guide(slug, names):
    html = open(os.path.join(SRC, slug, "index.html"), encoding="utf-8").read()
    const = consts(html)
    DATA, DX, SPR, IM, NAMEKEY = const("DATA"), const("DX"), const("SPR"), const("IM"), const("NAMEKEY") or {}
    TYPES = const("DEX") or {}  # types of every species in the encounters, including some DX has no entry for
    if not isinstance(DATA, list) or not isinstance(DX, list):
        print(f"{slug}: skipped, its encounters or Pokédex aren't plain data")
        return False
    name = names.get(slug) or const("HACKNAME") or slug
    region = const("REGION") or name

    dest = os.path.join(OUT, slug)
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(os.path.join(dest, "sprites"))
    db = sqlite3.connect(os.path.join(dest, "dex.db"))
    for (sql,) in sqlite3.connect(APP_DB).execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type DESC"):
        db.execute(sql)
    db.execute("ALTER TABLE pokemon ADD COLUMN num INTEGER")

    ids = {}
    for i, e in enumerate(DX, 1):
        ids[e["k"]] = i
        t = [x.capitalize() for x in e["t"]]
        sprite = None
        if SPR and e["k"] in SPR and IM:
            front = SPR[e["k"]][0]
            png = base64.b64decode(IM[front] if isinstance(front, int) else front)
            open(os.path.join(dest, "sprites", f"{i:03d}.png"), "wb").write(png)
            sprite = i
        db.execute("INSERT INTO pokemon(id, name, type1, type2, catch_rate, hp, sprite, kanto_dex, johto_dex, hoenn_dex,"
                   " sinnoh_dex, unova_dex, egg_groups, held_items, num) VALUES (?,?,?,?,?,?,?,0,0,0,0,0,?,NULL,?)",
                   (i, e["n"], t[0], t[1] if len(t) > 1 else None, e.get("ca") or 0, e["s"][0], sprite,
                    ", ".join(e.get("eg") or []) or None, e["no"]))

    unknown, stubs = set(), set()
    rows = 0
    for area in DATA:
        for row in area["rows"]:
            method = row["m"]
            if method == "Walk":
                method = "Cave" if area.get("kind") == "cave" else "Grass"
            method = METHOD.get(method, method)
            # one row per Pokémon, method and level range, with its chance in each part of the day
            found = {}
            for part, table in by_part(row).items():
                for m, species, rate, lv in flat(table, method):
                    key = NAMEKEY.get(species) or find(species, ids)
                    if key is None and "stub:" + species in ids:
                        key = "stub:" + species
                    elif key is None and species in TYPES:
                        # in the encounters but not in ROMDocs' Pokédex: a bare entry (no number, sprite or catch
                        # rate) so its encounters still show
                        key = "stub:" + species
                        ids[key] = max(ids.values()) + 1
                        t = [x.capitalize() for x in TYPES[species]["t"]]
                        db.execute("INSERT INTO pokemon(id, name, type1, type2, catch_rate, hp, sprite, kanto_dex, johto_dex,"
                                   " hoenn_dex, sinnoh_dex, unova_dex, num) VALUES (?,?,?,?,0,0,NULL,0,0,0,0,0,0)",
                                   (ids[key], species, t[0], t[1] if len(t) > 1 else None))
                        stubs.add(species)
                    if key is None:
                        unknown.add(species)
                        continue
                    slot = found.setdefault((m, ids[key], str(lv)), {})
                    slot[part] = slot.get(part, 0) + rate if isinstance(rate, (int, float)) else rate
            full = area["name"] + (" " + row["sub"] if row.get("sub") else "")
            for (m, mon, lv), at in found.items():
                lo, hi = levels(lv)
                db.execute("INSERT INTO location VALUES (?,?,?,?,?,0,?,?,'Any',?,?,?,?)",
                           (mon, region, area["name"], full, m, lo, hi,
                            *[chance(at[p]) if p in at else "--" for p in PARTS], region + "|" + clean(area["name"])))
                rows += 1
    db.commit()
    db.execute("VACUUM")
    db.close()

    updates = json.load(open(os.path.join(SRC, "updates.json")))
    dates = [e["date"] for e in updates.get("entries", []) if slug in e.get("hacks", [])]
    # shortcut: two ROMDocs updates on the same day give the same version; bump FORMAT to force a new one
    version = int(max(dates, default="2026-01-01").replace("-", "")) * 100 + FORMAT
    json.dump({"id": slug, "name": name, "platform": "", "version": version, "credit": CREDIT},
              open(os.path.join(dest, "pack.json"), "w"), ensure_ascii=False, indent=1)
    sprites = len(os.listdir(os.path.join(dest, "sprites")))
    print(f"{slug}: {name}, {len(DX)} Pokémon ({sprites} sprites), {rows} encounter rows, version {version}"
          + (f"; bare entries for {sorted(stubs)}" if stubs else "") + (f"; DROPPED, no data at all for {sorted(unknown)}" if unknown else ""))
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
        except Skip as e:
            shutil.rmtree(os.path.join(OUT, slug), ignore_errors=True)
            print(f"{slug}: skipped, {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
