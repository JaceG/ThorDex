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
(import_romdocs.add_maps).
"""
import base64, json, os, re, sys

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
    # its towers and dungeons have no drawn insides, only a pin on their town's map: theirs drawn from the ROM
    "mystic-crystal": {"atlas": {"rom": "mysticcrystal.gbc", "engine": "crystal",
                                 "add": ["Tin Tower", "Sprout Tower", "Burned Tower", "Reforged Tower", "Palace Ruins",
                                           "Soul Basement", "Pokémon Mansion", "Power Plant"]}},
}


def read(slug, game):
    html = open(os.path.join(R.SRC, slug, "index.html"), encoding="utf-8").read()
    const = R.consts(html)
    DX, MV, DATA = const("DX"), const("MV") or {}, const("DATA")
    areas = [a["name"] for a in DATA]
    mkey = lambda n: re.sub(r"[^a-z0-9]", "", n.lower())  # the ROM's "SolarBeam", "Softboiled" are the guide's "Solar Beam", "Soft-Boiled"
    mv_of = {mkey(m["n"]): k for k, m in MV.items()}  # a move's name -> the guide's key
    review, parts = [], []
    for part in game.get("parts", []):
        if part.get("reader") == "ex":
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
        off = [(e, x) for e, x in met if e["s"] != x["s"] or sorted(e["t"]) != sorted(t.replace("???", "fairy") for t in x["t"])]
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
            if hi:
                fill["hi"] = hi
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
        met = {e[0] for a in DATA for row in a["rows"] for t in F.tables_of(row) for e in t}
        rom = {F.key_of(e["n"]): e for e in c["DX"]}
        for n in sorted(met):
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
        out["ATLASADD"] = atlas_maps(slug, game["atlas"], const, html, review)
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
    assert ["Route 1", -1, "n", ""] in items["poke-ball"]["loc"], items["poke-ball"]["loc"]  # Part A's Route 1
    assert not any(l[0] == "S.S. Challenger" for l in items["master-ball"]["loc"]), items["master-ball"]["loc"]
    b = [i for i in g["ITEMS"] if any(l[0].endswith("(Part B)") for l in i["loc"])]
    assert b, "no item placed on a Part B area of the guide"
    tm = next(i for i in g["ITEMS"] if i["n"].startswith("TM01 "))
    assert tm.get("mv"), tm
    assert len(g["ITEMS"]) >= 300 and len(g["ITIMG"]) > 200, (len(g["ITEMS"]), len(g["ITIMG"]))
    assert sum("tu" in x for x in g["DX"].values()) > 300 and sum("hi" in x for x in g["DX"].values()) > 50
    assert sum("x" in x for x in g["MV"].values()) > 50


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
        out_imgs.append(imgs[m["im"]])
        for p in m["pins"]:
            p = list(p)
            if p[0] == "warp":
                t = p[4]
                if t and t[0] in local:
                    p[4] = [local[t[0]], t[1], t[2]]
                elif t and rom["maps"][t[0]]["key"] in pk:
                    p[4] = [pk[rom["maps"][t[0]]["key"]]["key"], t[1], t[2]]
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
    review.append(f"- Atlas: {len(maps)} maps drawn from the ROM for areas its Atlas has none of: "
                  + ", ".join(f"{n} ({sum(m['name'] == n for m in maps)})" for n in dict.fromkeys(m["name"] for m in maps)))
    return {"maps": maps, "imgs": out_imgs, "trainers": trainers}


def check_mystic_crystal(g):
    a = g["ATLASADD"]
    names = {m["name"] for m in a["maps"]}
    assert {"Tin Tower", "Sprout Tower", "Burned Tower", "Reforged Tower", "Soul Basement", "Pokémon Mansion"} <= names, names
    tin = [m for m in a["maps"] if m["name"] == "Tin Tower"]
    assert [m.get("roomLabel") for m in tin] == ["1F", "2F", "3F", "4F", "5F", "6F", "7F", "8F", "9F", "Roof"], [m.get("roomLabel") for m in tin]
    assert any(p[0] == "warp" and p[4] and p[4][0] == "4-9" for m in tin for p in m["pins"]), "Tin Tower's door to Ecruteak City"
    assert len(a["imgs"]) == len(a["maps"]) and all(isinstance(p[6], int) for m in a["maps"] for p in m["pins"] if p[0] == "trainer")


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
