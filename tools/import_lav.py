#!/usr/bin/env python3
"""Builds the Pokémon Lavender guide pack from the hack's own source code (github.com/just-late/pokelavender).

  git clone https://github.com/just-late/pokelavender.git data-src/pokelavender   # once
  git -C data-src/pokelavender checkout 6ffb4f3   # demo build: the newest commit that assembles (2026-11-22)
  python3 tools/import_lav.py                     # writes data-src/packs/lavender/
  python3 -I tools/make_pack.py data-src/packs/lavender data-src/packs-out

Lavender is built on an older Polished Crystal engine, so this is tools/import_pc.py (and pc_atlas.py) run on its
folder, with what Lavender does its own way handed in as hooks (import_pc.build's G): names in capitals, base stats
in Gen 2 order, learnsets as `db level, MOVE`, trainer parties by class group, `person_event`s, the regional Pokédex
number, its Atuva region. Read as `make crystal` builds it (no FAITHFUL, DEBUG...).

It is a demo of an unfinished game, so only what a new game can reach is read (see reachable()): the maps a player
gets to from the start by walking through warps, map connections and script warps, leaving out the debug room in the
player's house (its warps to every town, and its poster's gift) and the maps UNFINISHED MAPS.txt lists. A wild table
is kept only if its map has the tiles that start it (keep_row()): the hack still carries Polished Crystal's tables
for maps it redrew, such as fishing in towns that have no water.
"""
import os, re

import import_cl as C  # place(): a landmark's capitals as a guide writes them
import import_pc as P
import import_romdocs
import import_yl as Y  # proper(): the game's capitals as a guide writes names

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data-src", "pokelavender")
SLUG = "lavender"
CREDIT = ("Pokédex, encounters, items, maps and sprites read from Lavender's source code "
          "(github.com/just-late/pokelavender, demo build 6ffb4f3) by just-late and contributors.")
PACKDATE = "2026-11-22"
PACKREV = 0  # +1 whenever this script's output changes, so installed copies update
REGION = "East Atuva"  # constants/landmark_constants.asm: "; East Atuva landmarks", then KANTO_LANDMARK
DEBUG_ROOM = ("PLAYERS_HOUSE_2F", "DebugPosterScript", 8)  # map_constants: "; debug room"; its warps are on row 8
STATS = ["HP", "ATK", "DEF", "SAT", "SDF", "SPE"]  # ROMDocs' order, as ev_yield names them (any case)

args, code, lines = P.args, P.code, P.lines


def name(s):
    return Y.proper(P.gb(s))


def map_table():
    """{MAP_CONST: CamelName} in the game's map order."""
    consts = [a[0] for a in (args(l, "map_const") for l in lines("constants/map_constants.asm")) if a and len(a) == 3]
    camel = [a[0] for a in (args(l, "map") for l in lines("data/maps/maps.asm")) if a and len(a) == 8]
    return dict(zip(consts, camel))


def renamed(c, camel):
    """A map constant with the word its file renamed: GLITTERVINE_MART is maps/MosshillMart.asm, so MOSSHILL_MART."""
    low = camel.lower()
    rest = low
    for w in c.split("_"):
        rest = rest.replace(w.lower(), " ", 1)
    missing = [w for w in c.split("_") if w.lower() not in low]
    return c.replace(missing[0], rest.split()[0].upper()) if len(missing) == 1 and len(rest.split()) == 1 else c


def map_lines(c, camel):
    """A map's script as a new game can reach it: the debug room's warps and poster script are left out."""
    out, skip = [], False
    for l in lines(f"maps/{camel}.asm"):
        if c == DEBUG_ROOM[0]:
            m = re.match(r"^(\w+):", l)
            if m:
                skip = m.group(1) == DEBUG_ROOM[1]
            a = args(l, "warp_event")
            if skip or a and int(a[1]) == DEBUG_ROOM[2]:
                continue
        out.append(l)
    return tuple(out)


def reachable(table):
    """The maps a new game reaches from its first spawn point (SPAWN_HOME) by warps, connections and script warps."""
    start = next(a[0] for a in (args(l, "spawn") for l in lines("data/maps/spawn_points.asm")) if a)
    unfinished = set(re.findall(r"^(\w+)\.ablk", open(os.path.join(SRC, "UNFINISHED MAPS.txt")).read(), re.M))
    conns, cur = {}, None
    for l in lines("data/maps/attributes.asm"):
        a = args(l, "map_attributes")
        if a:
            cur = a[1]
        a = args(l, "connection")
        if a and cur:
            conns.setdefault(cur, []).append(a[2])
    seen, todo = {start}, [start]
    while todo:
        c = todo.pop()
        to = list(conns.get(c, []))
        for l in map_lines(c, table[c]):
            for cmd, at in (("warp_event", 2), ("warp", 0), ("warpfacing", 1), ("warpmod", 1)):
                a = args(l, cmd)
                if a and len(a) > at:
                    to.append(a[at])
        for t in to:
            if t in table and t not in seen and table[t] not in unfinished:
                seen.add(t)
                todo.append(t)
    return seen


def tile_kinds(table):
    """{MAP_CONST: the collision kinds its blocks hold, plus "WATER" if any is a water tile}."""
    ts_consts = list(P.enum("constants/tileset_constants.asm", "TILESET_GEMROOT", r"DEF NUM_TILESETS"))
    ts_labels = [args(l, "tileset")[0] for l in lines("data/tilesets.asm") if args(l, "tileset")]
    coll_file = {m.group(1): m.group(2) for m in (re.match(r'^(\w+)Coll::\s*INCBIN "(data/tilesets/\w+_collision)\.', l)
                                                  for l in lines("data/tilesets.asm")) if m}
    coll_value = {m.group(1): P.value(m.group(2)) for m in (re.match(r"\s*DEF COLL_(\w+)\s+EQU\s+(\S+)", l)
                                                         for l in lines("constants/collision_constants.asm")) if m}
    perm = [l for l in lines("data/collision/collision_permissions.asm") if re.match(r"\s*db\s", l)]
    water = {k for k, v in coll_value.items() if v < len(perm) and "WATER_TILE" in code(perm[v])}
    tileset = {a[0]: a[1] for a in (args(l, "map") for l in lines("data/maps/maps.asm")) if a and len(a) == 8}
    out = {}
    for c, camel in table.items():
        f = os.path.join(SRC, "maps", camel + ".ablk")
        label = ts_labels[ts_consts.index(tileset[camel])]
        if not os.path.isfile(f) or label not in coll_file:
            continue
        coll = [[k.strip() for k in code(l)[len("tilecoll"):].split(",")] for l in lines(coll_file[label] + ".asm") if args(l, "tilecoll")]
        kinds = {k for b in set(open(f, "rb").read()) if b < len(coll) for k in coll[b]}
        out[c] = kinds | ({"WATER"} if kinds & water else set())
    return out


def base(rel):
    """Lavender's base stats file (Gen 2 order: hp atk def spe sat sdf, no bst line) -> import_pc.base_stats' fields."""
    stmts = [(c.split()[0], c[len(c.split()[0]):].strip()) for c in map(code, lines(rel)) if c]
    assert [c for c, _ in stmts][:11] == ["db", "db", "db", "db", "db", "dn", "abilities_for", "db", "dn", "ev_yield", "tmhm"], (rel, stmts)
    part = lambda j: [x.strip() for x in stmts[j][1].split(",")]
    hp, atk, de, spe, sat, sdf = map(int, part(0))
    ev = [0] * 6
    for x in filter(None, part(9)):
        amount, stat = x.split()
        ev[STATS.index(stat.upper())] = int(amount)
    gender, hatch = part(5)
    if hatch.isdigit():  # Galarian Mr. Mime writes its hatch rate as a number
        hatch = {v: k for k, v in P.enum("constants/pokemon_data_constants.asm", "HATCH_FASTEST").items()}[int(hatch)]
    return {"s": [hp, atk, de, sat, sdf, spe], "t": part(1), "ca": stmts[2][1], "ex": stmts[3][1], "held": part(4),
            "gender": gender, "hatch": hatch, "ab": part(6)[1:], "growth": stmts[7][1], "eggs": part(8), "ev": ev,
            "tm": [x for x in part(10) if x]}


def evos_attacks(mkey):
    """Lavender's learnsets: a `XEvosAttacks:` label, `evo_data` lines (or the same written as `db EVOLVE_...`), `db -1`,
    then `db level, MOVE` lines and `db -1`. A label reads on from where it stands, as the game does, so one placed
    after another's evolutions (Farigiraf after Girafarig's) shares its moves but not its evolutions."""
    blocks, open_ = {}, []  # open_: [label, phase] still reading (phase 0 evolutions, 1 moves)
    for l in lines("data/pokemon/evos_attacks.asm"):
        m = re.match(r"^(\w+EvosAttacks):", l)
        if m:
            blocks[m.group(1)] = {"evo": [], "lv": []}
            open_.append([m.group(1), 0])
            continue
        a = args(l, "evo_data") or args(l, "db")
        if not a:
            continue
        for o in open_:
            if a == ["-1"]:
                o[1] += 1
            elif o[1] == 0 and a[0].startswith("EVOLVE_"):
                blocks[o[0]]["evo"].append(a)
            elif o[1] == 1 and len(a) == 2 and a[0].isdigit():
                blocks[o[0]]["lv"].append([int(a[0]), mkey[a[1]]])
        open_ = [o for o in open_ if o[1] < 2]
    return blocks


def parties(mon, level, nm):
    """{(class, id): {"name", "mons"}}: each class's group in data/trainers/parties.asm, its trainers in id order."""
    classes = [args(l, "trainerclass")[0] for l in lines("constants/trainer_constants.asm") if args(l, "trainerclass")]
    groups = P.labels("data/trainers/party_pointers.asm", "TrainerGroups")
    ids, cur = {}, None
    for l in lines("constants/trainer_constants.asm"):
        a = args(l, "trainerclass")
        if a:
            cur = ids.setdefault(a[0], [])
        m = re.match(r"const (\w+)$", code(l))
        if m and cur is not None:
            cur.append(m.group(1))
    in_group, group, t = {}, None, None
    for l in lines("data/trainers/parties.asm"):
        m = re.match(r"^(\w+Group):", l)
        if m:
            group = in_group.setdefault(m.group(1), [])
            continue
        m = re.match(r'\s*db\s+"([^"]*)"', l)
        if m and group is not None:
            t = {"name": nm(m.group(1)), "mons": []}
            group.append(t)
        a = args(l, "dbp")
        if a and t:
            lo, hi = level(a[0])
            t["mons"].append([mon([a[1]] + [x for x in a[2:] if x.endswith("_FORM")][:1]), str(lo) if lo == hi else f"{lo}–{hi}"])
    out = {}
    for cls, grp in zip(classes[1:], groups):  # TrainerGroups starts after TRAINER_NONE
        for n, t in enumerate(in_group.get(grp, []), 1):
            out[(cls, str(n))] = t
            if n <= len(ids[cls]):
                out[(cls, ids[cls][n - 1])] = t
    return out


def objects(l):
    """object_event x, y, sprite, ... (13 args) or person_event sprite, y, x, ...: (x, y, type, script)."""
    a = args(l, "object_event")
    if a and len(a) >= 13:
        x, y = a[0], a[1]
    else:
        a = args(l, "person_event")
        if not a or len(a) < 13:
            return None
        x, y = a[2], a[1]
    return x, y, a[9].replace("PERSONTYPE_", "OBJECTTYPE_"), a[11]


def build():
    P.use(SRC)
    table = map_table()
    reach = reachable(table)
    kinds = tile_kinds(table)
    env = {c: a[2] for c, a in zip(table, (a for a in (args(l, "map") for l in lines("data/maps/maps.asm")) if a and len(a) == 8))}
    order = [args(l, "dp")[0] for l in lines("data/pokemon/dex_order_new.asm") if args(l, "dp")]

    def keep_row(c, row):
        """A wild table the game can start on this map: grass (or a cave's floor), water, headbutt trees, rocks."""
        k = kinds.get(c, set())
        if row["m"] in ("Surf", "Fish") or row["m"] == "Swarm" and row["hm"] == "Surf":
            return "WATER" in k
        if row["m"] in ("Walk", "Swarm"):
            return env[c] in ("CAVE", "DUNGEON") or bool(k & {"TALL_GRASS", "LONG_GRASS"})
        if row["m"] == "Headbutt":
            return "HEADBUTT_TREE" in k
        if row["m"] == "Rock Smash":
            return any(args(l, "smashrock_event") for l in map_lines(c, table[c]))
        return True

    kanto_from = P.landmark_start("KANTO_LANDMARK")
    c = P.build({
        "name": name, "move_name": Y.proper, "place": lambda s: C.place(P.gb(s)), "base": base, "evos_attacks": evos_attacks,
        "egg_pointers": "EggMovePointers", "dex_no": lambda sp: order.index(sp) + 1, "first_mart": "MART_GLITTERVINE",
        "maps": reach, "keep_row": keep_row, "map_lines": lambda c: map_lines(c, table[c]),
        "map_key": lambda c: renamed(c, table[c]),
        "atlas": {"first_tileset": "TILESET_GEMROOT", "no_roof_from": "TILESET_HIGHWAY", "roof_envs": {"TOWN", "ROUTE", "ISOLATED"},
                  "no_roof_pals": {"TILESET_SNOWTOP_MOUNTAIN"}, "pal_file": "engine/gfx/color.asm", "name": name,
                  "objects": objects, "region_of": lambda i: REGION if i < kanto_from else None,
                  "parties": lambda ctx: parties(ctx["mon"], ctx["level"], name)}})
    c["ITEMS"] = [i for i in c["ITEMS"] if i["loc"]]  # the item table holds all of Polished Crystal's: only what the demo hands out
    c.update({"HACKNAME": "Lavender", "REGION": "", "CREDIT": CREDIT, "PACKDATE": PACKDATE, "PACKREV": PACKREV})
    return c


def check(c):
    """Self-check against facts read by hand from the source."""
    # data/pokemon/dex_order_new.asm starts with TURTWIG; base_stats/turtwig.asm: 55 68 64 31(spe) 45 55, GRASS, 45
    turtwig = next(e for e in c["DX"] if e["k"] == "turtwig")
    assert turtwig["no"] == 1 and turtwig["t"] == ["grass"] and turtwig["s"] == [55, 68, 64, 45, 55, 31], turtwig
    assert turtwig["ca"] == 45 and turtwig["g"] == {"f": 12.5} and [1, "m32"] == turtwig["lv"][0] and c["MV"]["m32"]["n"] == "Tackle"
    assert {"a": "turtwig", "b": "grotle", "t": "Lv. 18", "mg": 0} in c["EDGES"]
    # maps/GemrootCommunityCenter1F.asm: givepoke TURTWIG, PLAIN_FORM, 5, ORAN_BERRY (and Cyndaquil, Mudkip)
    gemroot = next(a for a in c["DATA"] if a["name"] == "Gemroot Town")
    static = next(r for r in gemroot["rows"] if r["m"] == "Static")
    assert {e[0] for e in static["d"]} == {"Turtwig", "Cyndaquil", "Mudkip"} and ["Turtwig", "L5", "Received"] in static["d"]
    # data/wild/johto_grass.asm, ROUTE_1: morning PIDGEY in slots 1 (30%) and 6 (3%); no Pidgey at night
    walk = next(r for r in next(a for a in c["DATA"] if a["name"] == "Route 1")["rows"] if r["m"] == "Walk")
    tables = {p: t for labels, t in walk["g"] for p in labels}
    assert set(tables) == {"Morning", "Day", "Night"} and all(sum(e[1] for e in t) == 100 for t in tables.values())
    assert ["Pidgey", 33, "L2-3"] in tables["Morning"] and not any(e[0] == "Pidgey" for e in tables["Night"])
    for a in c["DATA"]:
        for r in a["rows"]:
            for t in ([t for _, t in r["g"]] if "g" in r else [r["d"]] if isinstance(r["d"], list) else [x for _, x in r["d"]["fish"]]):
                assert r["m"] == "Static" or abs(sum(e[1] for e in t) - 100) < 0.6, (a["name"], r)
    # maps/Route3.asm: bg_event 35, 43, BGEVENT_ITEM + MOON_STONE; itemball_event 25, 49, BIG_ROOT, 1
    moon = next(i for i in c["ITEMS"] if i["k"] == "moon-stone")
    assert moon["loc"] == [["Route 3", next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Route 3"), "h", ""]], moon
    atlas = {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}
    assert ["item", 25 * 16 + 8, 49 * 16 + 8, "big-root", [], "g", ""] in atlas[("Route 3", None)]["pins"]
    # data/maps/attributes.asm: Gemroot Town connects north to Route 1, Route 1 north to Mosshill Town, offset 0;
    # constants/map_constants.asm: GEMROOT_TOWN 15 x 10, ROUTE_1 15 x 15 blocks
    g, r1, mh = atlas[("Gemroot Town", None)], atlas[("Route 1", None)], atlas[("Mosshill Town", None)]
    assert g["region"] == r1["region"] == mh["region"] == REGION and (g["w"], g["h"], r1["h"]) == (15 * 32, 10 * 32, 15 * 32)
    assert r1["world"] == [g["world"][0], g["world"][1] - r1["h"]] and mh["world"] == [r1["world"][0], r1["world"][1] - mh["h"]]
    # demo content only: no debug-room warps or gift, nothing past what a new game reaches
    assert "OREDALE_CITY" not in {m["key"] for m in c["ATLASDATA"]["maps"]} and not any(e[0] == "Kotora" for a in c["DATA"]
                                                                                       for r in a["rows"] if r["m"] == "Static" for e in r["d"])
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(i["loc"] for i in c["ITEMS"]) and all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert len(c["ATLASIMGS"]) == len(atlas)


def main():
    c = build()
    check(c)
    import_romdocs.import_guide(SLUG, {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    rows = sum(len(a["rows"]) for a in c["DATA"])
    print(f"{len(c['DX'])} Pokémon and forms, {len(c['DATA'])} areas with {rows} encounter tables, {len(c['ITEMS'])} items "
          f"({locs} with places), {len(c['SPR'])} sprite sets, {len(c['ITIMG'])} item icons, {len(c['EDGES'])} evolutions")


if __name__ == "__main__":
    main()
