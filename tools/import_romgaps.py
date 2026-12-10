#!/usr/bin/env python3
"""Fills what a ROMDocs guide leaves empty, from the game's own ROM: FireRed binary hacks read by tools/import_frrom.py,
pokeemerald-expansion ones by tools/import_exrom.py.

  python3 tools/import_romgaps.py elysium   # data-src/roms/romdocs/elysium{A,B}.gba -> data-src/romgaps/elysium.json
  python3 tools/import_romatlas.py elysium  # then: the Atlas takes the items' pins
  python3 tools/import_romdocs.py elysium

ROMDocs' values always win: import_romdocs.with_gaps() takes a constant from here only where the page has none
(Elysium's ITEMS), a Pokémon's or move's field only where the page's is empty (tutor moves, held items, a move's
extra effect or description), and adds only Pokémon the guide's encounters name but its Pokédex lacks (Ceruleum's 29).
The guide's own numbering stays: moves are matched by name, Pokémon by name (a ROM's short names for its forms,
"M.Venusaur", match nothing and get nothing). First the ROM's
Pokédex is checked against the page's (stats and types): if more than a few differ, the ROM isn't the version ROMDocs
wrote for, and it stops. Where the ROM and the page disagree, the ROMs disagree with each other, or a value is left out
as doubtful, it goes to data-src/romdocs-gap-review.md for Jace, under the guide's heading.

GAPS: per guide, its ROMs (a game in parts: one guide, items' places named as each part's Atlas names its maps, see
import_romatlas.area_name), the reader ("fr" or "ex"), the fields filled (dx: a Pokémon's, mv: a move's; add: the
missing Pokémon) and what to leave out: (ROM, item, place) spots that can't be confirmed from the ROM. atlas: a Game
Boy Color guide's areas whose maps the page's Atlas lacks, drawn by tools/import_gbcatlas.py and added after its own
(import_romdocs.add_maps); a Game Boy Advance guide's rooms, drawn by tools/import_romatlas.py (atlas_rooms).
"""
import base64, json, os, re, struct, sys

import import_exrom as X
import import_frrom as F
import import_romatlas as A
import import_romdocs as R

OUT = os.path.join(F.ROOT, "data-src", "romgaps")
REVIEW = os.path.join(F.ROOT, "data-src", "romdocs-gap-review.md")
GAPS = {
    # two ROMs, one guide (as its Atlas: import_romatlas GAMES). Part B's S.S. Challenger holds a ground item of 99
    # Master Balls (map 1.5, at 29,2): a leftover by the look of it, and the ROM alone can't say a player reaches it
    "elysium": {"parts": [{"rom": "elysiumA.gba", "label": "Part A", "region": "Part A"},
                          {"rom": "elysiumB.gba", "label": "Part B", "region": "Part B", "prefer": "Part B"}],
                "drop": [("elysiumB.gba", "master-ball", "S.S. Challenger")], "dx": ["tu", "hi"], "mv": ["x", "d"]},
    "ceruleum": {"parts": [{"rom": "ceruleum.gba", "label": "Ceruleum", "reader": "ex"}], "dx": ["hi"], "mv": ["d"], "add": True},
    # wild held items only (their pages have none, or few: Crestfall's 96 of 1249)
    "bills-secret-garden-dx": {"parts": [{"rom": "bills.gba", "label": "ROM"}], "dx": ["hi"]},
    "classic": {"parts": [{"rom": "classic.gba", "label": "ROM", "reader": "stats"}], "dx": ["hi"]},
    "brisk-emerald": {"parts": [{"rom": "brisk.gba", "label": "ROM", "reader": "ex"}], "dx": ["hi"]},
    "crystal-inheritance": {"parts": [{"rom": "ci.gbc", "label": "ROM", "reader": "polished", "src": "crystal-inheritance"}],
                            "dx": ["hi"]},
    "crestfall": {"parts": [{"rom": "crestfall.gba", "label": "ROM", "reader": "ex"}], "dx": ["hi"]},
    # its towers and dungeons have no drawn insides, only a pin on their town's map: theirs drawn from the ROM
    "mystic-crystal": {"flags": {"rom": "mysticcrystal.gbc", "engine": "crystal"},
                       "atlas": {"rom": "mysticcrystal.gbc", "engine": "crystal",
                                 "add": ["Tin Tower", "Sprout Tower", "Burned Tower", "Reforged Tower", "Palace Ruins",
                                           "Soul Basement", "Pokémon Mansion", "Power Plant"]}},
    # their houses, marts, Pokémon Centers and gates are only pins on their town's map: drawn from the ROM
    "aesthetic-red": {"atlas": {"rom": "aestheticred.gba"}, "flags": {"rom": "aestheticred.gba"}},
    "lazarus": {"atlas": {"rom": "lazarus.gba"}, "flags": {"rom": "lazarus.gba"}},
}


def read(slug, game):
    html = open(os.path.join(R.SRC, slug, "index.html"), encoding="utf-8").read()
    const = R.consts(html)
    DX, MV, DATA = const("DX"), const("MV") or {}, const("DATA")
    areas = [a["name"] for a in DATA]
    mkey = lambda n: re.sub(r"[^a-z0-9]", "", n.lower())  # the ROM's "SolarBeam", "Softboiled" are the guide's "Solar Beam", "Soft-Boiled"
    mv_of = {mkey(m["n"]): k for k, m in MV.items()}  # a move's name -> the guide's key
    item_of = {mkey(it["n"]): it["n"] for it in const("ITEMS") or []}
    review, parts = [], []
    for part in game.get("parts", []):
        if part.get("reader") == "polished":
            c = polished_items(os.path.join(A.ROMS, part["rom"]), os.path.join(F.ROOT, "data-src", part["src"]))
        elif part.get("reader") == "stats":
            c = base_stats(os.path.join(A.ROMS, part["rom"]))
        elif part.get("reader") == "ex":
            c = X.build(X.Rom(os.path.join(A.ROMS, part["rom"])), {"name": slug, "dex_only": True})
        else:
            r = F.Rom(os.path.join(A.ROMS, part["rom"]))
            r.fairy, r.nmoves, r.body_colors, r.skip = None, None, True, ()
            c = F.build(r, atlas=False, sprites=True)
        c["part"] = part
        parts.append(c)
        # the version check: the ROM's Pokédex as the page's
        rom = {}
        for e in c["DX"]:
            rom.setdefault(F.key_of(e["n"]), e)
        met = [(e, rom[F.key_of(e["n"])]) for e in DX if F.key_of(e["n"]) in rom]
        rt = lambda x: [t.replace("???", "fairy") for t in x["t"]]  # a type the reader can't name (Bill's Fairy) isn't compared
        off = [(e, x) for e, x in met if e["s"] != x["s"] or all(t in R.TYPE_ORDER for t in rt(x)) and sorted(e["t"]) != sorted(rt(x))]
        assert len(met) > len(DX) / 2 and len(off) <= max(3, len(met) // 50), \
            f"{part['rom']}: {len(off)} of {len(met)} Pokémon differ from ROMDocs' (e.g. {[e['n'] for e, _ in off[:5]]}): not its version"
        review += [f"- {part['label']}: {e['n']} is {e['s']} {e['t']} in ROMDocs, {x['s']} {x['t']} in the ROM; ROMDocs' kept"
                   for e, x in off]

    def guide_move(c, k, what):
        """A ROM's move key -> the guide's, by name; None (and a line for review) if the guide has no such move."""
        n = c["MV"][k]["n"]
        g = mv_of.get(mkey(n))
        if g is None:
            review.append(f"- {c['part']['label']}: {what} {n} is not among the guide's moves; left out")
        return g

    # ---------- items: only when the page has none ----------
    items, icons, icon_at, priced = {}, [], {}, set()
    if not const("ITEMS"):
        for c in parts:
            p = c["part"]
            for it in c["ITEMS"]:
                k = F.key_of(it["n"])
                im = None
                if "im" in it:  # the same picture in both parts is kept once
                    b64 = c["ITIMG"][it["im"]]
                    im = icon_at.setdefault(b64, len(icons))
                    if im == len(icons):
                        icons.append(b64)
                loc = []
                for l in it["loc"]:
                    nm = A.area_name(l[0], areas, p.get("prefer", ""), p.get("region", ""))
                    if (p["rom"], k, nm) in game.get("drop", []):
                        review.append(f"- {p['label']}: {it['n']} {l[3]} ({c['KINDL'].get(l[2], l[2])}) at {nm}: left out, "
                                      "can't tell from the ROM that a player reaches it")
                        continue
                    if [nm, -1, l[2], l[3]] not in loc:
                        loc.append([nm, -1, l[2], l[3]])
                have = items.get(k)
                if have is None:
                    new = {"k": k, "n": it["n"], "c": it["c"], "d": it["d"], "loc": loc}
                    if "pr" in it:
                        new["pr"] = it["pr"]
                    if im is not None:
                        new["im"] = im
                    if "mv" in it:
                        g = guide_move(c, it["mv"], it["n"] + " teaches")
                        if g:
                            new["mv"] = g
                    items[k] = new
                    continue
                if it.get("d") and it["d"] != have["d"]:  # the first part's description stays; the other is noted
                    review.append(f"- {it['n']}: description differs in {p['label']} ({it['d']!r}; kept {have['d']!r})")
                if it.get("pr") != have.get("pr") and k not in priced:  # a price true in only one part: none shown
                    review.append(f"- {it['n']}: price differs ({parts[0]['part']['label']} {have.get('pr')}, "
                                  f"{p['label']} {it.get('pr')}); left out")
                    have.pop("pr", None)
                    priced.add(k)
                have["loc"] += [l for l in loc if l not in have["loc"]]
                if "im" not in have and im is not None:
                    have["im"] = im

    # ---------- Pokémon: their fields the page leaves empty ----------
    dx = {}
    rom_dx = [{F.key_of(e["n"]): e for e in c["DX"]} for c in parts]
    for e in DX:
        k, fill = F.key_of(e["n"]), {}
        mine = [(c, d[k]) for c, d in zip(parts, rom_dx) if k in d]
        if not mine:
            continue
        if "tu" in game.get("dx", []) and not e.get("tu"):
            tu = []
            for c, x in mine:
                for m in x["tu"]:
                    g = guide_move(c, m, "tutor move")
                    if g and g not in tu:
                        tu.append(g)
            if tu:
                fill["tu"] = tu
        if "hi" in game.get("dx", []) and not e.get("hi"):
            held = [(c["part"]["label"], x.get("hi") or []) for c, x in mine]
            if all(h == held[0][1] for _, h in held):
                hi = held[0][1]
            else:  # each part's own, noted under it
                hi = [[n, pct, f"{label} only"] for label, h in held for n, pct, _ in h]
                review.append(f"- {e['n']}: wild held items differ between parts: "
                              + "; ".join(f"{label} {h or 'none'}" for label, h in held))
            if hi:  # each item under the guide's own name for it, so it links to its Items entry ("SilverPowder": "Silver Powder")
                fill["hi"] = [[item_of.get(mkey(n), n)] + rest for n, *rest in hi]
        if fill:
            dx[e["k"]] = fill

    # ---------- Pokémon the encounters name and the Pokédex lacks: their entries (one ROM only) ----------
    # Not their moves or evolutions: import_exrom reads those wrong on Ceruleum's expansion 1.13.2 (Natu evolving into
    # Sentret); their stats, types, abilities, Pokédex text and held items agree with ROMDocs' and with 1.13.2's source
    add = []
    if game.get("add"):
        assert len(parts) == 1, "adding Pokémon from a game in parts isn't done"
        c = parts[0]
        have = {F.key_of(e["n"]) for e in DX}
        # in the order import_romdocs first meets them, which is the order it numbered their bare entries in before
        # they had any: a Pokémon's id is what caught ticks are kept by, so it never moves (tools/check_ids.py)
        met = dict.fromkeys(e[0] for a in DATA for row in a["rows"] for t in R.by_part(row).values() for _, e in R.flat(t))
        rom = {F.key_of(e["n"]): e for e in c["DX"]}
        for n in met:
            k = F.key_of(n)
            if k in have:
                continue
            x = rom.get(k)
            if x is None:
                review.append(f"- {n}: in the encounters, in neither ROMDocs' Pokédex nor the ROM's; left bare")
                continue
            # no number: the guide's are its regional dex's, which these aren't in, and the ROM's are partly wrong (Sentret 2)
            e = dict(x, k=k, no=0, rn=0, lv=[], tm=[], tu=[], eggm=[])
            if x["k"] in c["SPR"]:  # the ROM's own sprites: front, back, and its normal|shiny palette
                f, b, p = c["SPR"][x["k"]]
                e["spr"] = [c["IM"][f], c["IM"][b], c["PL"][p]]
            add.append(e)
        if add:
            review.append(f"- Added from the ROM, without moves or evolutions (not read reliably): "
                          + ", ".join(e["n"] for e in add))

    # ---------- moves: their fields the page leaves empty ----------
    mv = {}
    rom_mv = [{mkey(m["n"]): m for m in c["MV"].values()} for c in parts]
    for k, m in MV.items():
        mine = [x[mkey(m["n"])] for x in rom_mv if mkey(m["n"]) in x]
        fill = {}
        for f in game.get("mv", []):
            vals = list(dict.fromkeys(x[f] for x in mine if x.get(f)))
            if not m.get(f) and vals:
                fill[f] = vals[0]
                if len(vals) > 1:
                    review.append(f"- {m['n']}: {'extra effect' if f == 'x' else 'description'} differs between parts "
                                  f"({vals}; kept the first)")
        if fill:
            mv[k] = fill

    out = {"DX": dx, "MV": mv}
    if game.get("atlas"):
        out["ATLASADD"] = (atlas_maps if "engine" in game["atlas"] else atlas_rooms)(slug, game["atlas"], const, html, review)
    if game.get("flags"):
        out["HIDDENFLAGS"], out["FLAGSAT"] = hidden_flags(slug, game, const, html)
    if add:
        out["DXADD"] = add
    if items:
        c0 = parts[0]
        out.update({"ITEMS": list(items.values()), "ITIMG": icons, "ITCATS": c0["ITCATS"], "KINDL": c0["KINDL"]})
    return out, review


def check_elysium(g):
    items = {i["k"]: i for i in g["ITEMS"]}
    assert items["ultra-ball"]["pr"] == 1200 and items["ultra-ball"]["c"] == 2, items["ultra-ball"]
    assert "pr" not in items["rare-candy"], items["rare-candy"]  # 4800 in Part A, 100 in Part B
    # Part A's Route 1: two item balls, one whose script hands its Poké Ball over (a ground item all the same)
    assert ["Route 1", -1, "g", ""] in items["poke-ball"]["loc"] and ["Route 1", -1, "n", ""] not in items["poke-ball"]["loc"], items["poke-ball"]["loc"]
    assert not any(l[0] == "S.S. Challenger" for l in items["master-ball"]["loc"]), items["master-ball"]["loc"]
    b = [i for i in g["ITEMS"] if any(l[0].endswith("(Part B)") for l in i["loc"])]
    assert b, "no item placed on a Part B area of the guide"
    tm = next(i for i in g["ITEMS"] if i["n"].startswith("TM01 "))
    assert tm.get("mv"), tm
    assert len(g["ITEMS"]) >= 300 and len(g["ITIMG"]) > 200, (len(g["ITEMS"]), len(g["ITIMG"]))
    assert sum("tu" in x for x in g["DX"].values()) > 300 and sum("hi" in x for x in g["DX"].values()) > 50
    assert sum("x" in x for x in g["MV"].values()) > 50


def base_stats(path):
    """A Gen 3 binary hack whose tables moved off where the vanilla code points (Classic): only each species' stats,
    types and wild held items, from its base stats (found by Bulbasaur's and Ivysaur's) and the species and item
    names (import_romatlas.name_list, found by two names in each)."""
    r = A.Rom(path)
    # a record is 28 bytes, or more in a hack that grew it (Classic's 32): the distance from Bulbasaur's to Ivysaur's
    o, size = next((m.start(), z) for m in re.finditer(bytes([45, 49, 49, 45, 65, 65]), r.d) for z in range(28, 65, 4)
                   if r.d[m.start() + z:m.start() + z + 6] == bytes([60, 62, 63, 60, 80, 80]))
    si = o - size
    names = A.name_list(r, "BULBASAUR", "IVYSAUR", 1)
    # the item names: item 1 Master Ball, the next Ultra Ball; past an empty slot (Classic's 91) to 16 of them in a row
    a = next(m.start() for v in ("MASTER BALL", "Master Ball") for m in re.finditer(re.escape(A.enc(v) + b"\xff"), r.d))
    st = next(m.start() for v in ("ULTRA BALL", "Ultra Ball") for m in re.finditer(re.escape(A.enc(v) + b"\xff"), r.d) if m.start() > a) - a
    items, i, gap = {}, 1, 0
    while gap < 16:
        o = a + st * (i - 1)
        gap = 0 if A.is_name(r, o) and r.d[o] != 0xAC else gap + 1  # 0xAC: "????????", an unused slot
        if not gap:
            items[i] = F.tidy(r.text(o, 40))
        i += 1
    DX = []
    for sp, n in names.items():
        b = r.d[si + size * sp:si + size * sp + 28]
        common, rare = struct.unpack_from("<HH", b, 12)
        hi = [[items[common], 100, ""]] if common and common == rare else \
            [[items[x], pct, ""] for x, pct in ((common, 50), (rare, 5)) if x in items]  # as import_frrom.build
        DX.append({"n": F.tidy(n), "s": [b[0], b[1], b[2], b[4], b[5], b[3]], "hi": hi,
                   "t": list(dict.fromkeys(F.TYPES[x] if x < len(F.TYPES) else "?" for x in b[6:8]))})
    return {"DX": DX, "MV": {}, "ITEMS": []}


def polished_items(path, src):
    """A Polished Crystal hack's wild held items (Crystal Inheritance): BaseData in the ROM, found by its first two
    species' stats, in the order of the hack's source (data/pokemon/base_stats.asm, sparse-checked out with
    '/data/pokemon/base_stats/*.asm' '/data/items/names.asm'), items 1 and 2 at bytes 10 and 11 (constants/
    pokemon_data_constants.asm), named by its item constants. Chances as its
    engine/battle/core.asm: item 1 50%, item 2 5%, or item 2 always where item 1 is ALWAYS_ITEM_2 ($FF)."""
    d = open(path, "rb").read()
    order = re.findall(r'INCLUDE "data/pokemon/base_stats/(\w+)\.asm"', open(os.path.join(src, "data/pokemon/base_stats.asm")).read())
    stats = lambda f: bytes(int(x) for x in re.search(r"db\s+(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)",
                                                       open(os.path.join(src, "data/pokemon/base_stats", f + ".asm")).read()).groups())
    a, b = stats(order[0]), stats(order[1])
    o, size = next((m.start(), z) for m in re.finditer(re.escape(a), d) for z in range(20, 48) if d[m.start() + z:m.start() + z + 6] == b)
    # item n: the n-th constant of constants/item_constants.asm (ORAN_BERRY 95), named as data/items/names.asm spells it
    # (whose order differs): "Oran Berry"
    consts, started = [], False
    for l in open(os.path.join(src, "constants/item_constants.asm")):
        if re.match(r"\s*const_def", l):
            if started:
                break
            started = True
        elif started and re.match(r"\s*const\s+(\w+)", l):
            consts.append(re.match(r"\s*const\s+(\w+)", l).group(1))
    alnum = lambda n: re.sub(r"[^a-z0-9]", "", n.lower().replace("é", "e"))
    spelled = {alnum(n): n for n in re.findall(r'^\s*li "([^"]*)"', open(os.path.join(src, "data/items/names.asm"), encoding="utf-8").read(), re.M)}
    items = [spelled.get(alnum(c), c.replace("_", " ").title()) for c in consts]
    note = "60% / 20% with Compound Eyes, Super Luck or an Amulet Coin"  # (as tools/import_pc.py)
    DX = []
    for i, f in enumerate(order):
        r = d[o + size * i:o + size * i + size]
        one, two = r[10], r[11]
        hi = [[items[two], 100, ""]] if one == 0xFF else [[items[x], pct, note] for x, pct in ((one, 50), (two, 5)) if x]
        DX.append({"n": f.replace("_", " "), "s": [r[0], r[1], r[2], r[4], r[5], r[3]], "t": ["?"], "hi": hi})
    return {"DX": DX, "MV": {}, "ITEMS": []}


def hidden_flags(slug, game, const, html):
    """For the app's item finder, where the page's Atlas has no flags: {map key "g.n": [[x, y, flag]]} of the ROM's
    hidden items, and where its game keeps the flags (import_romdocs.page_flags puts each on the page's pin there)."""
    out = {}
    if game["flags"].get("engine") == "crystal":
        import import_gbcatlas as G
        ad, _ = G.read(slug, game["atlas"])
        for m in ad["maps"]:
            for p in m["pins"]:
                if p[0] == "item" and p[5] == "h" and len(p) > 7:
                    out.setdefault(m["key"], []).append([(p[1] - 8) // 16, (p[2] - 8) // 16, p[7]])
        return out, R.FLAGS_AT.get(slug)
    rom = A.Rom(os.path.join(A.ROMS, game["flags"]["rom"]))
    rom.at["map_groups"] = A.find_map_groups(rom)
    maps = F.read_maps(rom)
    args = [b["arg"] for m in maps.values() for b in m["bgs"] if b["kind"] == 7]
    packed = rom.game == "e" and sum(a & 0xFFFF > 0x7FF for a in args) > len(args) / 2  # as F.map_facts tells them
    for (g, n), m in maps.items():
        for b in m["bgs"]:
            if b["kind"] == 7:  # BG_EVENT_HIDDEN_ITEM
                out.setdefault(f"{g}.{n}", []).append([b["x"], b["y"], F.hidden_item(rom, b["arg"], packed)[3]])
    return out, F.flags_at(rom)


def atlas_maps(slug, game, const, html, review):
    """The ROM's maps of the areas the page's Atlas has no map for (game["add"]), for import_romdocs.add_maps: their
    own ids from 0, a door out to one of the page's maps as [its key, x, y], items by the guide's keys, and the
    trainers they show. Drawn by tools/import_gbcatlas.py; a map whose key the page's Atlas has is the page's (its
    "Old Sanctuary" is the ROM reader's "Palace Ruins" 30.3)."""
    import import_gbcatlas as G
    page = const("ATLASDATA") or R.script_json(html, "atlasdata")
    rom, imgs = G.read(slug, game)
    pk = {m["key"].replace("-", "."): m for m in page["maps"]}  # the page writes "4-9", the reader "4.9"
    same = sum(1 for k, m in pk.items() if any(x["key"] == k and x["name"] == m["name"] and (x["w"], x["h"]) == (m["w"], m["h"])
                                               for x in rom["maps"]))
    assert same >= 0.9 * len(pk), f"only {same} of the page's {len(pk)} maps are the ROM's: not its version"
    pick = [m for m in rom["maps"] if m["name"] in game["add"] and m["key"] not in pk]
    # and the rooms (houses, marts, gyms, gates...) the page's maps and those show only as a pin: the maps their doors
    # lead into, and theirs on (a Pokémon Center's 2F); a map with no door of its own (an elevator) is left out
    rk, rooms = {m["key"]: m for m in rom["maps"]}, []
    warps = lambda m: [p for p in m["pins"] if p[0] == "warp" and p[4]]
    known, todo = set(pk) | {m["key"] for m in pick}, [k for k in list(pk) + [m["key"] for m in pick] if k in rk]
    while todo:
        for p in warps(rk[todo.pop(0)]):
            t = rom["maps"][p[4][0]]
            if t["key"] not in known and warps(t) and t["name"] != "Special":  # (the link rooms: Colosseum...)
                known.add(t["key"])
                rooms.append(t)
                todo.append(t["key"])
    pick += rooms
    local = {m["id"]: i for i, m in enumerate(pick)}
    alnum = lambda n: re.sub(r"[^a-z0-9]", "", n.lower())
    items = {}
    for it in const("ITEMS") or []:
        items[alnum(it["k"])] = items[alnum(it["n"])] = it["k"]
    mons = {alnum(e["n"]): e["n"] for e in const("DX")}
    # a map at the number pokecrystal gives a map of the same place takes its floor from pokecrystal's name: the reader
    # numbers floors that share a table ("2F, 3F, 4F, 5F, 6F, 7F, 8F, 9F 2"); Mystic Crystal kept Crystal's numbers
    pc, g, n = {}, 0, 0
    for l in open(os.path.join(F.ROOT, "data-src", "pokecrystal", "constants", "map_constants.asm")):
        if re.match(r"\s*newgroup\b", l):
            g, n = g + 1, 0
        mc = re.match(r"\s*map_const\s+(\w+)", l)
        if mc:
            n += 1
            pc[f"{g}.{n}"] = mc.group(1)
    maps, out_imgs, trainers = [], [], []
    for i, m in enumerate(pick):
        e = {k: m[k] for k in ("name", "w", "h", "crop", "part", "wl", "ws", "roomLabel", "scene", "floorPos") if k in m}
        e.update({"id": i, "key": m["key"].replace(".", "-"), "im": len(out_imgs), "links": [], "pins": []})
        own = F.key_of(m["name"]).upper().replace("-", "_") + "_"
        if pc.get(m["key"], "").startswith(own):  # TIN_TOWER_3F: "3F", TIN_TOWER_ROOF: "Roof"
            e["roomLabel"] = " ".join(w if re.fullmatch(r"B?\d+F", w) else w.capitalize() for w in pc[m["key"]][len(own):].split("_"))
        elif m in rooms and re.fullmatch(r"(Inside|Part)( \d+)?", e.get("roomLabel") or "") and pc.get(m["key"]):
            # a room the reader numbers ("Inside 3"): pokecrystal's name, less its town's (ECRUTEAK_ITEMFINDER_HOUSE)
            town = F.key_of(m["name"]).upper().replace("-", "_").removesuffix("_CITY").removesuffix("_TOWN") + "_"
            words = pc[m["key"]].removeprefix(town).split("_")
            e["roomLabel"] = " ".join(w if re.fullmatch(r"B?\d+F", w) else w.capitalize() for w in words).replace("Pokecenter", "Pokémon Center").replace("Pokemon", "Pokémon")
        if e.get("roomLabel"):  # pokecrystal's names, as the reader takes them ("Earls Pokemon Academy")
            e["roomLabel"] = e["roomLabel"].replace("Pokemon", "Pokémon")
        out_imgs.append(imgs[m["im"]])
        for p in m["pins"]:
            p = list(p)
            if p[0] == "warp":
                t = p[4]
                if t and t[0] in local:  # (a door into an elevator's last stop has no spot: [map])
                    p[4] = [local[t[0]]] + t[1:]
                elif t and rom["maps"][t[0]]["key"] in pk:
                    p[4] = [pk[rom["maps"][t[0]]["key"]]["key"]] + t[1:]
                elif m in rooms:
                    continue  # a room's way to a map not drawn (a Pokémon Center's link rooms upstairs)
                else:
                    p[4] = []
            elif p[0] == "item":
                p[3] = items.get(alnum(p[3]), p[3])
            elif p[0] == "trainer":
                t = rom["trainers"][p[6]]
                trainers.append(dict(t, mons=[[mons.get(alnum(n), n)] + rest for n, *rest in t["mons"]], pic=None))
                p[6] = len(trainers) - 1
            e["pins"].append(p)
        maps.append(e)
    title = lambda m: m["name"] + (" · " + m["roomLabel"] if m.get("roomLabel") else "")
    doors = []  # the page's maps' doors into the rooms, for its pin there or a new one
    for k in pk:
        for p in warps(rk[k]) if k in rk else []:
            if p[4][0] in local and len(p[4]) == 3:
                t = maps[local[p[4][0]]]
                doors.append([pk[k]["key"], p[1], p[2], title(t), t["id"], p[4][1], p[4][2]])
    review.append(f"- Atlas: {len(maps) - len(rooms)} maps drawn from the ROM for areas its Atlas has none of: "
                  + ", ".join(f"{n} ({sum(m['name'] == n for m in maps[:len(maps) - len(rooms)])})" for n in dict.fromkeys(m["name"] for m in maps[:len(maps) - len(rooms)]))
                  + f"; {len(rooms)} rooms (only pins on their town's map before), {len(doors)} doors into them")
    return {"maps": maps, "imgs": out_imgs, "trainers": trainers, "doors": doors}


def atlas_rooms(slug, game, const, html, review):
    """A Game Boy Advance guide's rooms (houses, marts, gates...) its Atlas shows only as a pin on their town's map, for
    import_romdocs.add_maps: the ROM's maps (tools/import_romatlas.py) the page's maps' doors lead into, and theirs on
    (a Pokémon Center's 2F), named for the page's map they're reached from. Its doors become "doors": [the page map's
    key, x, y, label, the room's id, x, y], for the page's pin there or a new one. A map with no door of its own (a link
    room, an elevator) is left out, and so are wild tables: every map with one is the page's (checked by hand)."""
    page = const("ATLASDATA") or R.script_json(html, "atlasdata")
    pk = {m["key"].replace("-", "."): m for m in page["maps"]}
    # the page's map sections named as the page names their maps (Lazarus's own names for its sections aren't found)
    rom = A.Rom(os.path.join(A.ROMS, game["rom"]))
    rom.at["map_groups"] = A.find_map_groups(rom)
    raw = F.read_maps(rom)
    sections = {raw[tuple(map(int, k.split(".")))]["mapsec"]: m["name"] for k, m in pk.items()}
    ad, imgs = A.read(slug, {"rom": game["rom"], "sections": sections})
    by_id, rk = {m["id"]: m for m in ad["maps"]}, {m["key"]: m for m in ad["maps"]}
    same = sum(1 for k, m in pk.items() if k in rk and (rk[k]["w"], rk[k]["h"]) == (m["w"], m["h"]))
    assert same >= 0.9 * len(pk) and all(k in rk for k in pk), f"only {same} of the page's {len(pk)} maps are the ROM's: not its version"
    warps = lambda m: [p for p in m["pins"] if p[0] == "warp" and p[4]]
    home, parent, order = {}, {}, []  # room key -> the page map's key its first door is on, and the map that door is on
    todo = list(pk)
    while todo:
        k = todo.pop(0)
        for p in warps(rk[k]):
            t = by_id[p[4][0]]
            if t["key"] not in pk and t["key"] not in home and warps(t):
                home[t["key"]], parent[t["key"]] = home.get(k, k), k
                order.append(t)
                todo.append(t["key"])
    local = {m["id"]: i for i, m in enumerate(order)}
    alnum = lambda n: re.sub(r"[^a-z0-9]", "", n.lower())
    items = {}
    for it in const("ITEMS") or []:
        items[alnum(it["k"])] = items[alnum(it["n"])] = it["k"]
    # a trainer's picture: the page's number for the ROM's, by the trainers both show on the page's maps
    pic = {}
    for k, m in pk.items():
        for a, b in zip([p for p in m["pins"] if p[0] == "trainer"], [p for p in rk[k]["pins"] if p[0] == "trainer"]):
            ta, tb = page["trainers"][a[6]], ad["trainers"][b[6]]
            if ta["mons"] == tb["mons"] and tb["pic"] is not None:
                pic.setdefault(tb["pic"], ta["pic"])
    # a room the reader calls only "Inside 3": the page's name for its door's pin, if it has one there
    door_name = {}
    for k, m in pk.items():
        named = {(q[1], q[2]): q[3].split(" · ")[-1] for q in m["pins"] if q[0] in ("indoor", "building", "warp")}
        for p in warps(rk[k]):
            if p[4][0] in local and (p[1], p[2]) in named:
                door_name.setdefault(p[4][0], named[(p[1], p[2])])
    # labels: the reader's (pret's name), else FireRed's name for a map whose town the hack renamed, else the page's
    # name for its door; else, past another room, that room's with "(2)", as the page names a second room
    # ("Kipos Town Zoo (2)"); else "Building 1", "Building 2"... in its town
    generic = lambda l: not l or re.fullmatch(r"(Inside|Part)( \d+)?|Building", l)
    labels, count, taken = {}, {}, {(x["name"], x.get("roomLabel")) for x in pk.values()}
    for m in order:
        label = m.get("roomLabel")
        for alt in (lambda: pret_name(rom, raw, m["key"]), lambda: door_name.get(m["id"])):
            label = alt() if generic(label) else label
        n = pk[home[m["key"]]]["name"]
        up = labels.get(parent[m["key"]], (n, None))[1] or pk.get(parent[m["key"]], {}).get("roomLabel")  # past a room of the page's too
        if generic(label) and up:
            label = re.sub(r" \(\d+\)$", "", up)
        if generic(label):
            count[n] = count.get(n, 0) + 1
            label = f"Building {count[n]}"
        k = 2  # a name the page's maps or another room here have: numbered on
        while (n, label) in taken | set(labels.values()):
            label, k = re.sub(r" \(\d+\)$", "", label) + f" ({k})", k + 1
        labels[m["key"]] = (n, label)
    title = lambda m: m["name"] + (" · " + m["roomLabel"] if m.get("roomLabel") else "")
    maps, out_imgs, trainers, doors = [], [], [], []
    for i, m in enumerate(order):
        h = pk[home[m["key"]]]
        label = labels[m["key"]][1]
        e = {k: m[k] for k in ("w", "h", "crop", "part", "scene", "floorPos") if k in m}
        e.update({"id": i, "key": m["key"].replace(".", "-"), "name": h["name"], "region": h.get("region"), "roomLabel": label,
                  "wl": 0, "im": len(out_imgs), "links": [], "pins": []})
        out_imgs.append(imgs[m["im"]])
        for p in m["pins"]:
            p = list(p)
            if p[0] == "warp":
                t = by_id[p[4][0]] if p[4] else None
                if t and t["key"] in pk:
                    p[3], p[4] = title(pk[t["key"]]), [pk[t["key"]]["key"], p[4][1], p[4][2]]
                elif t and t["id"] in local:
                    p[4] = [local[t["id"]], p[4][1], p[4][2]]
                else:
                    continue  # to a map not drawn (a link room, an elevator)
            elif p[0] == "item":
                p[3] = items.get(alnum(p[3]), p[3])
            elif p[0] == "trainer":
                t = ad["trainers"][p[6]]
                trainers.append(dict(t, pic=pic.get(t["pic"])))
                p[6] = len(trainers) - 1
            e["pins"].append(p)
        maps.append(e)
    for e in maps:  # warp labels name the rooms as named here
        for p in e["pins"]:
            if p[0] == "warp" and p[4] and isinstance(p[4][0], int):
                p[3] = title(maps[p[4][0]])
    for k in pk:
        for p in warps(rk[k]):
            if p[4][0] in local:
                t = maps[local[p[4][0]]]
                doors.append([pk[k]["key"], p[1], p[2], title(t), t["id"], p[4][1], p[4][2]])
    review.append(f"- Atlas: {len(maps)} rooms drawn from the ROM (only pins on their town's map before), "
                  f"{len(doors)} doors into them; trainers' pictures matched for {len(pic)} of the ROM's pictures")
    return {"maps": maps, "imgs": out_imgs, "trainers": trainers, "doors": doors}


def pret_name(rom, raw, key):
    """FireRed's name for a map a hack kept (its slot, layout and size) in a town it renamed, without the town:
    Aesthetic Red's Quest Island room 31.0, pret's "OneIsland_PokemonCenter_1F", is "Pokémon Center 1F"."""
    if rom.game != "fr":
        return None
    groups = json.load(open(os.path.join(F.PRET, "data", "maps", "map_groups.json")))
    layouts = [l.get("id") for l in json.load(open(os.path.join(F.PRET, "data", "layouts", "layouts.json")))["layouts"]]
    g, n = map(int, key.split("."))
    names = groups[groups["group_order"][g]] if g < len(groups["group_order"]) else []
    if n >= len(names):
        return None
    j = json.load(open(os.path.join(F.PRET, "data", "maps", names[n], "map.json")))
    if j["layout"] not in layouts or layouts.index(j["layout"]) + 1 != raw[(g, n)]["layout_id"]:
        return None
    words = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Z][a-z])", " ", names[n].split("_", 1)[-1].replace("_", " "))
    return F.possessive(words.replace("Pokemon", "Pokémon").replace("Poke Mart", "Poké Mart"))


def check_mystic_crystal(g):
    a = g["ATLASADD"]
    names = {m["name"] for m in a["maps"]}
    assert {"Tin Tower", "Sprout Tower", "Burned Tower", "Reforged Tower", "Soul Basement", "Pokémon Mansion"} <= names, names
    tin = [m for m in a["maps"] if m["name"] == "Tin Tower"]
    assert [m.get("roomLabel") for m in tin] == ["1F", "2F", "3F", "4F", "5F", "6F", "7F", "8F", "9F", "Roof"], [m.get("roomLabel") for m in tin]
    assert any(p[0] == "warp" and p[4] and p[4][0] == "4-9" for m in tin for p in m["pins"]), "Tin Tower's door to Ecruteak City"
    assert len(a["imgs"]) == len(a["maps"]) and all(isinstance(p[6], int) for m in a["maps"] for p in m["pins"] if p[0] == "trainer")
    # its rooms: Violet City's door into its Pokémon Center, and the Center's way back out
    pc = next(d for d in a["doors"] if d[0] == "10-5" and d[3] == "Violet City · Pokémon Center 1F")
    assert any(p[0] == "warp" and p[4] and p[4][0] == "10-5" for p in a["maps"][pc[4]]["pins"]), a["maps"][pc[4]]
    assert len(a["maps"]) > 300, len(a["maps"])


def held(g, k):
    return [h[:2] for h in g["DX"][k]["hi"]]


def check_bills_secret_garden_dx(g):
    assert held(g, "butterfree") == [["Silver Powder", 5]] and len(g["DX"]) > 200, held(g, "butterfree")


def check_classic(g):
    assert held(g, "bulbasaur") == [["Pecha Berry", 50], ["Miracle Seed", 5]] and len(g["DX"]) > 150, held(g, "bulbasaur")


def check_brisk_emerald(g):
    assert held(g, "pikachu") == [["Light Ball", 5]] and len(g["DX"]) > 300, held(g, "pikachu")


def check_crestfall(g):  # its page's own 96 agree with the ROM's (checked by hand): these are the rest
    assert len(g["DX"]) > 200 and all(x.keys() == {"hi"} for x in g["DX"].values())


def check_crystal_inheritance(g):  # as the hack's source has them (data/pokemon/base_stats/*.asm)
    assert held(g, "pikachu") == [["Oran Berry", 50], ["Light Ball", 5]] and held(g, "geodude") == [["Everstone", 5]], held(g, "pikachu")
    assert len(g["DX"]) > 100


def check_aesthetic_red(g):
    a = g["ATLASADD"]
    lab = {(m["name"], m["roomLabel"]) for m in a["maps"]}
    assert {("Pallet Town", "Player's House 1F"), ("Viridian City", "Mart"), ("Celadon City", "Department Store 1F")} <= lab, lab
    assert not any(m["name"] == "Saffron City" and m["roomLabel"] == "Connection" for m in a["maps"])
    assert any(d[0] == "3-0" and d[3] == "Pallet Town · Player's House 1F" for d in a["doors"]), "Pallet Town's door home"
    assert len(a["imgs"]) == len(a["maps"]) and all(not m["wl"] for m in a["maps"])


def check_lazarus(g):
    a = g["ATLASADD"]
    assert len(a["maps"]) >= 80 and len(a["imgs"]) == len(a["maps"]), len(a["maps"])
    assert {m["region"] for m in a["maps"]} <= {"Ilios", None}, {m["region"] for m in a["maps"]}  # as its map's (the page's rooms have none)


def check_ceruleum(g):
    add = {e["n"]: e for e in g["DXADD"]}
    assert len(add) == 29 and add["Mareep"]["cat"] == "Wool" and add["Mareep"]["s"] == [55, 40, 40, 65, 45, 35], add.get("Mareep")
    assert all("spr" in e for e in add.values()) and add["Kyogre"]["t"] == ["water"]
    assert sum("d" in x for x in g["MV"].values()) == 30, "the 30 moves ROMDocs has no description for"
    assert sum("hi" in x for x in g["DX"].values()) > 100


def main(args):
    slugs = sorted(GAPS) if args == ["--all"] else args
    if not slugs or any(s not in GAPS for s in slugs):
        sys.exit(__doc__)
    os.makedirs(OUT, exist_ok=True)
    for slug in slugs:
        g, review = read(slug, GAPS[slug])
        globals()["check_" + slug.replace("-", "_")](g)
        json.dump(g, open(os.path.join(OUT, slug + ".json"), "w"), ensure_ascii=False)
        # the review file: this guide's section replaced, the others kept
        text = open(REVIEW, encoding="utf-8").read() if os.path.isfile(REVIEW) else "# ROMDocs gaps: for Jace to review\n"
        text = re.sub(r"\n## " + re.escape(slug) + r"\n.*?(?=\n## |\Z)", "", text, flags=re.S).rstrip("\n") + "\n"
        text += f"\n## {slug}\n" + ("\n".join(dict.fromkeys(review)) or "Nothing.") + "\n"
        open(REVIEW, "w", encoding="utf-8").write(text)
        print(f"{slug}: {len(g.get('ITEMS', []))} items ({sum(bool(i['loc']) for i in g.get('ITEMS', []))} with places), "
              f"{len(g.get('ITIMG', []))} icons; Pokémon filled: {len(g['DX'])} "
              f"(tutors {sum('tu' in x for x in g['DX'].values())}, held items {sum('hi' in x for x in g['DX'].values())}); "
              f"moves filled: {len(g['MV'])}; {len(set(review))} lines for review")


if __name__ == "__main__":
    main(sys.argv[1:])
