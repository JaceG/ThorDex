#!/usr/bin/env python3
"""PokeMMO's Atlas: Kanto and the Sevii Islands from FireRed (USA 1.1), Hoenn from Emerald (USA), Sinnoh from
Platinum (USA) and Johto from HeartGold (USA), the ROMs PokeMMO runs on (their SHA-1s match the copies in PokeMMO's
own roms folder, 2026-12-07 and 2026-12-09). Writes assets/atlas/.

  python3 tools/import_ndsatlas.py      # first, once: draws Sinnoh and Johto -> data-src/ndsatlas/<game>.json
  python3 tools/import_mmoatlas.py      # data-src/roms/firered.gba, emerald.gba + those -> assets/atlas/
  python3 tools/split_regions.py        # then: the pictures move to regions/, one downloadable guide per region

Sinnoh's and Johto's maps are drawn by tools/import_ndsatlas.py (DS maps are 3D models), with doors, item balls and
hidden items.

The maps, doors and item places are read by tools/import_frrom.py, as for the FireRed and Emerald hacks. The wild
Pokémon are not: PokeMMO has its own, so each map keeps none and the app lists PokeMMO Hub's rows for the place the
map is named for (Dex.placeKeyFor). Trainers and the games' fixed Pokémon are left out too: PokeMMO gives trainers
its own teams and has its own legendaries, so the games' would be wrong (a guess, not checked against PokeMMO). The
item pins are the games', kept by Jace's choice (2026-12-07).
"""
import json, os, re, shutil, sqlite3

import import_frrom as F
import import_romatlas as A
import import_romdocs as R

ROOT = F.ROOT
# seeds: maps only a dive leads to (surfacing is decided in code, not by a door): Sootopolis City, Seafloor Cavern's
# entrance, the Sealed Chamber. FireRed: the Seagallop ferry reaches the Sevii Islands, which PokeMMO Hub lists.
ROMS = {"firered.gba": ("dd5945db9b930750cb39d00c84da8571feebf417", {"ferry": True}, ()),
        "emerald.gba": ("f3ae088181bf583e55daf962a92bb46f4f1d07b7", {"kanto": "Hoenn", "connected_first": True},
                        ((0, 7), (24, 27), (24, 71)))}
DEST = os.path.join(ROOT, "assets")
DS = (("platinum", "Sinnoh"), ("heartgold", "Johto"), ("black", "Unova"))  # tools/import_ndsatlas.py's, in this order after Hoenn


def part(name):
    import hashlib
    path = os.path.join(F.ROMS, name)
    sha, opts, seeds = ROMS[name]
    assert hashlib.sha1(open(path, "rb").read()).hexdigest() == sha, f"{path} is not the ROM PokeMMO runs on"
    r = F.Rom(path)
    r.seeds = seeds
    c = F.build(r, sprites=False, **opts)
    ad = c["ATLASDATA"]
    ad["trainers"], ad["portraits"] = [], []
    for m in ad["maps"]:  # the games' fixed Pokémon (Snorlax, the legendaries) aren't PokeMMO's either
        m["pins"] = [p for p in m["pins"] if p[0] not in ("trainer", "pokemon")]
        # nor is a door outside its map one a player walks through (Emerald's ferry door at Slateport's Harbor, the
        # Battle Dome's leftovers): it couldn't be tapped there
        m["pins"] = [p for p in m["pins"] if 0 <= p[1] < m["w"] and 0 <= p[2] < m["h"]]
    return (ad, c["ATLASIMGS"]), c["ITEMS"]


def possessive(name):
    """'Loreleis Room' -> "Lorelei's Room", 'Mr Brineys House' -> "Mr. Briney's House"; plurals stay ('Low Tide Stairs Room')."""
    name = re.sub(r"\bMr ", "Mr. ", name)
    return re.sub(r"\b([A-Z][a-z]+)s (Room|House)\b", lambda g: g[0] if g[1] in ("Stair", "Event") else f"{g[1]}'s {g[2]}", name)


assert possessive("Loreleis Room") == "Lorelei's Room" and possessive("Mr Brineys House") == "Mr. Briney's House"
assert possessive("Low Tide Stairs Room") == "Low Tide Stairs Room" and possessive("Winstrate Familys House") == "Winstrate Family's House"


def main():
    (fr, fr_items), (em, em_items) = part("firered.gba"), part("emerald.gba")
    keys = {i["k"] for i in fr_items}
    items = fr_items + [i for i in em_items if i["k"] not in keys]  # an item pin names its item by key
    parts, first = [fr, em], {"Kanto": 0, "Hoenn": len(fr[0]["maps"])}  # each ROM's maps, in order
    for game, region in DS:
        d = json.load(open(os.path.join(ROOT, "data-src", "ndsatlas", game + ".json")))
        # a key an earlier game gives another item (HM05 is Flash in Kanto, Defog in Sinnoh) becomes this region's own
        known = {i["k"]: i["n"].lower() for i in items}
        own = {i["k"]: f"{region.lower()}-{i['k']}" if known.get(i["k"], i["n"].lower()) != i["n"].lower() else i["k"] for i in d["ITEMS"]}
        for m in d["ATLASDATA"]["maps"]:
            for p in m["pins"]:
                if p[0] == "item":
                    p[3] = own[p[3]]
        items += [dict(i, k=own[i["k"]], loc=[]) for i in d["ITEMS"] if own[i["k"]] not in known]
        first[region] = sum(len(a["maps"]) for a, _ in parts)
        parts.append((d["ATLASDATA"], d["ATLASIMGS"]))
    ad, imgs = A.merge(parts)
    ad["regions"] = ["Kanto", "Sevii Islands", "Johto", "Hoenn", "Sinnoh", "Unova"]  # as the app lists them, Sevii with Kanto; Kanto first
    shutil.rmtree(os.path.join(DEST, "atlas"), ignore_errors=True)
    for i in items:
        i["loc"] = []  # the games' item lists aren't PokeMMO's: only the pins on the maps are kept
    assert R.import_atlas(None, DEST, [], items, const={"ATLASDATA": ad, "ATLASIMGS": imgs}.get)
    # which maps have a PokeMMO Hub place of their name, so the app lists its Pokémon (as Dex.placeKeyFor matches)
    from import_data import clean
    db = sqlite3.connect(os.path.join(DEST, "dex.db"))
    hub = {k for (k,) in db.execute("SELECT DISTINCT loc_key FROM location")}
    path = os.path.join(DEST, "atlas", "atlas.json")
    out = json.load(open(path))
    # place: the Hub's own key for the map's place, its region by the ROM (the Hub puts the Sevii Islands in Kanto):
    # names alone are ambiguous (Route 1 is in Kanto and Unova, Safari Zone in three regions), and rooms have no region
    key = lambda m: f"{max((s, r) for r, s in first.items() if s <= m['id'])[1]}|{clean(m['name'])}"
    names = sorted({m["name"] for m in out["maps"]})
    matched = sorted({m["name"] for m in out["maps"] if key(m) in hub})
    cable = {m["id"] for m in out["maps"] if not m["name"]}  # Emerald's link rooms upstairs in Pokémon Centers: unnamed
    for m in out["maps"]:
        m["inWild"] = key(m) in hub
        if m["inWild"]:
            m["place"] = key(m)
        if m["id"] in cable:
            m["name"], m["region"] = "Cable Club", "Hoenn"
        for p in m["pins"]:
            if p["k"] == "warp" and p["to"] and p["to"][0] in cable:
                p["t"] = "Cable Club" + p["t"]
    assert len(cable) == 7, cable
    # the ROMs' map names drop the possessive's apostrophe ("Loreleis Room", "Mr Brineys House"): put it back, after the
    # place keys above, which match PokeMMO Hub's names
    for m in out["maps"]:
        for k in ("name", "roomLabel"):
            if m.get(k):
                m[k] = possessive(m[k])
        for p in m["pins"]:  # a door's label names the map it leads to
            if p.get("t"):
                p["t"] = possessive(p["t"])
    # Follow and the item finder read a game's memory in RetroArch, which PokeMMO doesn't run in: drop their fields
    out.pop("flagsAt", None)
    for m in out["maps"]:
        m.pop("rom", None), m.pop("crop", None)
        for p in m["pins"]:
            p.pop("f", None)
    # which region guide holds each map's picture: [first map id, guide id], by ROM (Sevii's maps are FireRed's: Kanto's)
    out["packs"] = sorted([s, "mmo-" + r.lower()] for r, s in first.items())
    inside = lambda m, x, y: 0 <= x < m["w"] and 0 <= y < m["h"]
    stray = [(m["id"], p["t"]) for m in out["maps"] for p in m["pins"] if not inside(m, p["x"], p["y"])
             or p["k"] == "warp" and len(p["to"]) == 3 and not inside(out["maps"][p["to"][0]], *p["to"][1:])]
    assert not stray, stray  # no pin outside its picture, no door landing outside the map it leads to
    json.dump(out, open(path, "w"), ensure_ascii=False)
    print(f"{len(out['maps'])} maps, {len(imgs)} pictures; {len(matched)} of {len(names)} places named as a PokeMMO Hub place")
    print("not matched:", ", ".join(n for n in names if n not in matched))


if __name__ == "__main__":
    main()
