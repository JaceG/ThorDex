#!/usr/bin/env python3
"""Builds the Pokémon Orange guide pack from the game's own source code (github.com/PiaCarrot/pokeorange).

  git clone -q https://github.com/PiaCarrot/pokeorange.git data-src/pokeorange   # once
  git -C data-src/pokeorange checkout 2026-patch   # d569b5b; its map ShamoutiPokeCenter1F.blk came a commit later:
  git -C data-src/pokeorange show 9ced617d:maps/ShamoutiPokeCenter1F.blk > data-src/pokeorange/maps/ShamoutiPokeCenter1F.blk
  make -C data-src/pokeorange      # RGBDS 0.5.2, no pss / debug: the 2026 Patch's no-PSS ROM but for the
                                   # three shiny palettes in RELEASE_SHINY (and the header checksum)
  python3 tools/import_orange.py   # writes data-src/packs/orange/
  python3 -I tools/make_pack.py data-src/packs/orange data-src/packs-out

Orange is built on the 2016-17 pokecrystal disassembly, as Prism is, so this reads it with tools/import_prism.py's
and tools/import_cl.py's readers and builds the same constants for import_romdocs.import_guide. Gen 2's engine with a
Crystal type, Gen 4-7 moves and Pokémon, a Master Rod, and regional forms (Alolan by default in the Orange Islands,
"Kantonese" ones; data/variant_base_stats.asm). Physical / special goes by type: the build has no PSS. Pictures and
tilesets are kept LZ-compressed in the source and read with import_gbcatlas's LZ reader. Maps are drawn by day.
"""
import base64, functools, os, re, subprocess, tempfile

import import_cl as C  # lines, num, labelled, incbins, table, say, colours, place
import import_gbcatlas as A  # Gbc.lz: pret's LZ
import import_pc as P  # args, code
import import_prism as PR  # the old pokecrystal layout's readers: consts, dws, flat, pal_lines, pic, person
import import_romdocs
import import_yl as Y  # quoted, proper

SRC = os.path.join(PR.ROOT, "data-src", "pokeorange")
C.SRC = PR.SRC = SRC  # before any of their (cached) readers runs
SLUG = "orange"
CREDIT = ("Pokédex, encounters, items, maps and sprites read from Pokémon Orange's source code "
          "(github.com/PiaCarrot/pokeorange, 2026 Patch), the game by Pia Carrot and contributors.")
PACKDATE = "2026-01-17"  # the 2026 Patch's date (its .bps files: _170126): the game names no date of its own
PACKREV = 0  # +1 whenever this script's output changes, so installed copies update
# the 2026 Patch's own shiny palettes, which its source never got (pokeorange-no-PSS_170126.bps on Crystal 1.1, read
# at these labels in the .sym): the rest of that ROM is this source's build
RELEASE_SHINY = {"MagnetonShinyPalette": ["RGB 19, 20, 19", "RGB 20, 07, 07"],
                 "AmpharosShinyPalette": ["RGB 31, 13, 29", "RGB 14, 13, 24"],
                 "BellossomShinyPalette": ["RGB 11, 14, 25", "RGB 28, 11, 06"]}
METHODS = ["Walk", "Surf", "Fish", "Headbutt", "Rock Smash", "Static"]
REGIONS = ["Orange Islands", "Kanto"]  # IsInJohto: a landmark from KANTO_LANDMARK on is Kanto
# the old egg group constants by the names the games give them
EGG_NAMES = {"MONSTER": "Monster", "AMPHIBIAN": "Water 1", "INSECT": "Bug", "AVIAN": "Flying", "FIELD": "Field",
             "FAIRYEGG": "Fairy", "PLANT": "Grass", "HUMANSHAPE": "Human-Like", "INVERTEBRATE": "Water 3",
             "INANIMATE": "Mineral", "AMORPHOUS": "Amorphous", "FISH": "Water 2", "LADIES_MAN": "Ditto",
             "REPTILE": "Dragon", "NO_EGGS": "Undiscovered"}
ITCATS, KINDL, KIND, BLOCK, STEP, DIRS, TOD = PR.ITCATS, PR.KINDL, PR.KIND, PR.BLOCK, PR.STEP, PR.DIRS, PR.TOD

args, code = P.args, P.code
lines, num, labelled, incbins, say = C.lines, C.num, C.labelled, C.incbins, C.say


def unlz(rel):
    """A graphics file's bytes, decompressed when it is an .lz."""
    path = os.path.join(SRC, rel)
    return A.Gbc(path, {0x50: "@"}).lz(0) if rel.endswith(".lz") else open(path, "rb").read()


@functools.lru_cache(maxsize=None)
def tiles(rel, columns=None):
    """PR.tiles2bpp of a file that may be LZ-compressed: 8x8 tiles of colour indices (0 white - 3 black), or with
    columns (a pic's width, stored column by column) the picture's rows."""
    d = unlz(rel)
    t = [[[((d[i + 2 * y + 1] >> (7 - x) & 1) << 1) | (d[i + 2 * y] >> (7 - x) & 1) for x in range(8)] for y in range(8)]
         for i in range(0, len(d) - 15, 16)]
    w = columns
    return t if w is None else [[t[tx * w + ty][y][x] for tx in range(w) for x in range(8)] for ty in range(w) for y in range(8)]


def rgb(rel):
    """The colours of a .pal file (RGBDS takes `RGB 15, 14, 24,`: navel_island.pal)."""
    return C.colours([code(l).rstrip(",") for l in lines(rel)])


def proper_names(rel):
    return [Y.proper(s) for s in re.findall(r'^\s*db "([^"]*)"', "\n".join(lines(rel)), re.M)]


# ---------- maps and landmarks ----------

def read_maps():
    """{MAP_CONST: {...}}: map_header (by group) joined to map_header_2 (its constant) and mapgroup (group, number in
    the group, height, width: constants/map_constants.asm)."""
    dims, group, n = {}, 0, 0
    for l in lines("constants/map_constants.asm"):
        if code(l) == "newgroup":
            group, n = group + 1, 0
        a = args(l, "mapgroup")
        if a:
            n += 1
            dims[a[0]] = (group, n, int(a[1]), int(a[2]))
    const_of = {a[0]: a[1] for a in (args(l, "map_header_2") for l in lines("maps/second_map_headers.asm")) if a}
    out, group = {}, 0
    for l in lines("maps/map_headers.asm"):
        m = re.match(r"^MapGroup(\d+):", l)
        if m:
            group = int(m.group(1))
        a = args(l, "map_header")
        if a and len(a) == 8:
            c = const_of[a[0]]
            g, n, h, w = dims[c]
            assert g == group, (c, g, group)
            out[c] = {"camel": a[0], "file": f"maps/{a[0]}.asm", "tileset": a[1], "env": a[2], "lm": a[3], "tod": a[6],
                      "fish": a[7], "group": g, "num": n, "w": w, "h": h, "order": len(out)}
    return out


MAPS = read_maps()


def read_landmarks():
    """Names (Landmarks by landmark), the landmark order, the region and a map's sub-name (PR.read_landmarks)."""
    lm_c = PR.consts("constants/landmark_constants.asm")
    text = {m.group(1): m.group(2) for m in (re.match(r'^(\w+):\s*db "([^"@]*)', l) for l in lines("engine/landmarks.asm")) if m}
    # landmark x, y, fish group, name (the 2026 Patch added the fish group)
    table = [C.place(text[a[-1]]) for a in (args(l, "landmark") for l in lines("engine/landmarks.asm")) if a and len(a) == 4]
    order = [code(l).split()[1] for l in lines("constants/landmark_constants.asm") if code(l).startswith("const ")]
    assert len(table) == len(order), len(table)
    # three landmarks are each "UNNAMED ISLAND" (and three "KANTO SEA"): their constant's number tells them apart
    table = [t + " " + c.rsplit("_", 1)[1] if table.count(t) > 1 and c[-1].isdigit() else t for t, c in zip(table, order)]

    def own(c):
        return " ".join(w if re.fullmatch(r"B?\d+F", w) else w.capitalize() for w in c.split("_") if w)

    def name(c):
        lm = MAPS[c]["lm"]
        return own(c) if lm == "SPECIAL_MAP" else table[lm_c[lm]]

    def named(c):
        """(the map's whole name, the part that isn't the landmark's)."""
        if MAPS[c]["lm"] == "SPECIAL_MAP":
            return name(c), ""
        for base in (re.sub(r"\W+", "_", name(c).upper()), MAPS[c]["lm"]):
            if c == base:
                return name(c), ""
            if c.startswith(base + "_"):
                return name(c) + " " + own(c[len(base) + 1:]), own(c[len(base) + 1:])
            if c.endswith("_" + base):  # VALENCIA_TANGELO_ROUTE_49
                return name(c) + " " + own(c[:-len(base) - 1]), own(c[:-len(base) - 1])
        if re.sub(r"[^A-Z]", "", c).endswith(re.sub(r"[^A-Z]", "", name(c).upper())):  # SEVEN_GRAPEFRUITS: 7 Grapefruits
            return name(c), ""
        return own(c), own(c)
    return {"name": name, "index": lm_c, "sub_of": lambda c: named(c)[1], "full": lambda c: named(c)[0],
            "region": lambda c: int(lm_c[MAPS[c]["lm"]] >= lm_c["KANTO_LANDMARK"])}


LANDMARKS = read_landmarks()


@functools.lru_cache(maxsize=None)
def all_labels():
    """{label: lines} of every map script file (a script may sit in another map's file)."""
    out = {}
    for m in MAPS.values():
        out.update(labelled(m["file"]))
    return out


def map_labels(c):
    return {**all_labels(), **labelled(MAPS[c]["file"])}


def body_arg(body, label, cmd, i=0):
    """The i-th argument of the first `cmd` line under a label (itemball ITEM; dwb EVENT, ITEM...)."""
    return next((args(l, cmd)[i] for l in body.get(label, []) if args(l, cmd)), None)


# ---------- tilesets ----------

@functools.lru_cache(maxsize=None)
def tilesets():
    """What drawing a map needs, by TILESET_* constant: metatiles, collisions, tiles and palette map (a byte per tile
    id: its VRAM bank and palette; bit 7, priority, is dropped), and the collision table."""
    ts_c = PR.consts("constants/tilemap_constants.asm")
    labels = [args(l, "tileset")[0] for l in lines("tilesets/tileset_headers.asm") if args(l, "tileset")]
    files = incbins("tilesets/data.asm")
    palmaps = incbins("tilesets/palette_maps.asm")
    pal_bg = {k[7:]: v for k, v in ts_c.items() if k.startswith("PAL_BG_")}
    coll_c = PR.consts("constants/collision_constants.asm")
    out = {"meta": {}, "coll": {}, "gfx": {}, "pal": {}}
    for t, v in ts_c.items():
        if not t.startswith("TILESET_") or v >= len(labels):
            continue
        lbl = labels[v]
        out["meta"][t] = unlz(files[lbl + "Meta"])
        out["coll"][t] = [coll_c["COLL_" + x] for l in lines(files[lbl + "Coll"]) if args(l, "tilecoll") for x in args(l, "tilecoll")]
        out["gfx"][t] = files[lbl + "GFX"]
        out["pal"][t] = [(int(a[0]), pal_bg[x] & 7) for a in (args(l, "tilepal") for l in lines(palmaps[lbl + "PalMap"])) if a for x in a[1:]]
    out["blk"] = {k[:-10]: v for k, v in incbins("maps/block_data.asm").items() if k.endswith("_BlockData")}
    kinds = [x for l in lines("tilesets/collision.asm") for x in re.findall(r"(LANDTILE|WATRTILE|WALLTILE)", code(l))]
    out["water"] = {i for i, k in enumerate(kinds) if k == "WATRTILE"}  # TileCollisionTable, by collision value
    return out


def has_water(c):
    """A tile the game calls water (a fishing rod's facing tile) anywhere in the map."""
    ts, mp = tilesets(), MAPS[c]
    coll = ts["coll"].get(mp["tileset"])
    if mp["camel"] not in ts["blk"] or coll is None:
        return False
    return any(coll[b * 4 + i] in ts["water"] for b in set(unlz(ts["blk"][mp["camel"]])) for i in range(4) if b * 4 + i < len(coll))


# ---------- the game's tables ----------

def build():
    """Every constant import_guide reads, as a dict."""
    maps, landmark, lm_index, sub_of = MAPS, LANDMARKS["name"], LANDMARKS["index"], LANDMARKS["sub_of"]
    pk = PR.consts("constants/pokemon_constants.asm")
    order = [code(l).split()[1] for l in lines("constants/pokemon_constants.asm") if code(l).startswith("const ")]
    species = {s: pk[s] for s in order[:pk["NUM_POKEMON"]]}  # then the RAM structure's constants
    assert list(species.values()) == list(range(1, pk["NUM_POKEMON"] + 1))
    pnames = proper_names("data/pokemon_names.asm")
    name = {s: pnames[v - 1] for s, v in species.items()}
    assert len(species) == 253 and name["LATIOS"] == "Latios" and name["HO_OH"] == "Ho-Oh", (len(species), name["LATIOS"])
    data_c = PR.consts("constants/pokemon_data_constants.asm")

    # types: TypeNames by type constant; physical / special by type (`cp SPECIAL`: Fire and after are special)
    type_c = PR.consts("constants/type_constants.asm")
    types = [code(l).split()[1] for l in lines("constants/type_constants.asm") if code(l).startswith("const ")]
    tstr = {m.group(1): m.group(2) for m in (re.match(r'^(\w+):\s*db "([^"@]*)', l) for l in lines("text/types.asm")) if m}
    tptr = C.table("text/types.asm", "TypeNames")
    type_name = {t: tstr[tptr[type_c[t]]].lower() for t in types}

    # moves: "m<N>", N its place in the move table (move anim, effect, power, category, type...: the category is
    # PSS's, which this build leaves out)
    move_rows = [args(l, "move") for l in lines("battle/moves/moves.asm") if args(l, "move") and len(args(l, "move")) == 8]
    move_names = proper_names("battle/move_names.asm")
    md = labelled("battle/moves/move_descriptions.asm")
    move_desc = [say(Y.quoted(md[d])) for d in PR.dws("battle/moves/move_descriptions.asm")]
    assert len(move_rows) == len(move_names) <= len(move_desc), (len(move_rows), len(move_names), len(move_desc))
    move_c = PR.consts("constants/move_constants.asm")
    mkey = {c: f"m{v - 1}" for c, v in move_c.items() if 0 < v <= len(move_rows)}
    # Psyduck, Golduck and Latias learn "PSYCHIC", the type (14), not PSYCHIC_M: the game reads move 14, Swords Dance
    mkey.update({t: f"m{v - 1}" for t, v in type_c.items() if t in types and t not in mkey and v > 0})
    mname = {c: move_names[v - 1] for c, v in move_c.items() if 0 < v <= len(move_rows)}
    MV = {}
    for i, (_, _, power, _, mtype, acc, pp, chance) in enumerate(move_rows):
        pw = num(power)
        MV[f"m{i}"] = {"n": move_names[i], "t": type_name[mtype],
                       "k": "o" if pw == 0 else "s" if type_c[mtype] >= type_c["SPECIAL"] else "p",
                       "p": "—" if pw <= 1 else str(pw), "a": str(num(acc)), "pp": num(pp), "d": move_desc[i],
                       "x": f"{num(chance)}% chance of the extra effect." if num(chance) else ""}

    # TMs, HMs and tutors (add_tm / add_hm / add_mt, in *_TMNUM order); a TM_X item teaches move X (TMHMMoves)
    tm_order = re.findall(r"^\s*add_(tm|hm|mt)\s+(\w+)", "\n".join(lines("constants/item_constants.asm")), re.M)
    tmnum = {mv: (kind, sum(1 for k, _ in tm_order[:j + 1] if k == kind)) for j, (kind, mv) in enumerate(tm_order)}
    tm_label = lambda mv: tmnum[mv][0].upper() + f"{tmnum[mv][1]:02d}"
    tm_moves = [args(l, "db")[0] for l in labelled("engine/tmhm.asm")["TMHMMoves"] if args(l, "db")]
    machines = [mv for k, mv in tm_order if k != "mt"]
    assert tm_moves[:len(machines)] == machines, tm_moves

    # items: the const list from NO_ITEM, add_tm / add_hm making TM_X / HM_X items, up to the first restart
    item_c, n = {}, 0
    for l in lines("constants/item_constants.asm"):
        c = code(l)
        m = re.match(r"(const|add_tm|add_hm)\s+(\w+)", c)
        if m:
            item_c[{"const": "", "add_tm": "TM_", "add_hm": "HM_"}[m.group(1)] + m.group(2)] = n
            n += 1
        elif item_c and (c == "const_def" or c.startswith("const_value")):
            break
    item_names = proper_names("items/item_names.asm")
    item_name = {c: item_names[v - 1] for c, v in item_c.items() if 0 < v <= len(item_names)}

    # ---------- Pokédex ----------
    evo_ptr = C.table("data/evos_attacks_pointers.asm", "EvosAttacksPointers")
    evo_flat = PR.flat("data/evos_attacks.asm")
    evo_at = {lb: i for i, (lb, _) in enumerate(evo_flat) if lb}
    egg_ptr = C.table("data/egg_move_pointers.asm", "EggMovePointers")
    egg_body = labelled("data/egg_moves.asm")
    dex_ptr = C.table("data/pokedex/entry_pointers.asm", "PokedexDataPointerTable")
    dex_file = {k: v for i in range(1, 5) for k, v in incbins(f"data/pokedex/entries_{i}.asm").items()}
    dex_order = [args(l, "db")[0] for l in lines("data/pokedex/order_new.asm") if args(l, "db")]
    base_files = [re.search(r'"(.*)"', l).group(1) for l in lines("data/base_stats.asm") if l.startswith("INCLUDE")]
    base_exp = [num(args(l, "dw")[0]) for l in lines("data/base_experience.asm") if args(l, "dw")]  # from $00
    pics = [args(l, "add_pics")[0] for l in labelled("gfx/pics/pic_pointers.asm")["PicPointers"] if args(l, "add_pics")]
    pic_file = incbins("gfx/pics.asm")
    pal_list = [(m.group(1), m.group(2)) for m in (re.match(r'^(\w+):\s*INCLUDE "(.+\.pal)"', l) for l in lines("gfx/pics/palette_pointers.asm")) if m]
    pal_of = dict(pal_list)
    assert all(not a[0].endswith("ShinyPalette") and b[0].endswith("ShinyPalette") for a, b in zip(pal_list[:506:2], pal_list[1:506:2]))
    growth = {c: c.replace("_", " ").title() for c in ("MEDIUM_FAST", "SLIGHTLY_FAST", "SLIGHTLY_SLOW", "MEDIUM_SLOW", "FAST", "SLOW")}
    # the forms (home.asm GetBaseData, by the form bits): data/base_stats.asm's entries after the species, labelled
    # KantoneseVulpixBaseData...; their learnsets sit under the same word (KantoneseVulpixEvosAttacks) where they differ
    form_files, label = {}, None  # species -> [(suffix, base stats file, its label)]
    for l in lines("data/base_stats.asm"):
        m = re.match(r"^(\w+)BaseData::", l)
        label = m.group(1) if m else label
        m = re.match(r'INCLUDE "(.+)"', l)
        if m and label and not label.startswith("BaseData"):
            sp = args(next(x for x in lines(m.group(1)) if args(x, "db")), "db")[0]
            form_files.setdefault(sp, []).append((os.path.basename(m.group(1))[:-4].split("_", 1)[1], m.group(1), label))
            label = None
    base_files = base_files[:len(species)]

    def learnset(label):
        """(evolutions, level-up moves) from a label of evos_attacks.asm: `db 0` ends each list; read on past labels."""
        evo, lv, on, j = [], [], "evo", evo_at[label]
        while on != "end":
            a = args(evo_flat[j][1], "db")
            j += 1
            if not a:
                continue
            if a == ["0"]:
                on = "lv" if on == "evo" else "end"
            elif on == "evo":
                evo.append(a)
            else:
                lv.append([int(a[0]), mkey[a[1]]])
        return evo, lv

    DX, EDGES, SPR, IM, PL, evos = [], [], {}, [], [], []
    for sp, i in sorted(species.items(), key=lambda x: x[1]):
        for suffix, f, label in [("", base_files[i - 1], "")] + form_files.get(sp, []):
            db = [args(l, "db") for l in lines(f) if args(l, "db")]
            assert db[0] == [sp] and len(db) == 9, (f, db)
            hp, atk, df, spe, sat, sdf = (int(x) for x in db[1])
            dn = [args(l, "dn") for l in lines(f) if args(l, "dn")]  # the front picture's size, the egg groups
            tmhm = next((args(l, "tmhm") for l in lines(f) if args(l, "tmhm")), [])
            dex = lines(dex_file[dex_ptr[i - 1]])
            cat, *body = Y.quoted(dex)  # db "SEED@" ; dw height, weight ; the text's lines
            h, w = (int(x) for x in next(args(l, "dw") for l in dex if args(l, "dw")))  # feet and inches, 0.1 lb
            evo, lv = learnset(label + "EvosAttacks" if label and label + "EvosAttacks" in evo_at else evo_ptr[i - 1])
            eggm = []
            for l in egg_body.get(egg_ptr[i - 1], []):
                a = args(l, "db")
                if a == ["$ff"]:
                    break
                if a:
                    eggm.append(mkey[a[0]])
            gender = data_c[db[6][0]]
            k = sp.lower() + ("_" + suffix if suffix else "")
            e = {"k": k, "n": name[sp] + (f" ({suffix.title()})" if suffix else ""), "no": dex_order.index(sp) + 1,
                 "rn": 0, "mg": 0, "tg": "", "s": [hp, atk, df, sat, sdf, spe], "ev": [0] * 6,
                 "t": list(dict.fromkeys(type_name[x] for x in db[2])),
                 # GetGender: female when the Attack and Speed DVs (0-255) are at or under the ratio
                 "g": {"none": True} if gender == 255 else {"f": 0 if gender == 0 else 100 if gender == 254 else round((gender + 1) * 100 / 256, 1)},
                 "eg": list(dict.fromkeys(EGG_NAMES[x] for x in dn[1])), "cy": int(db[7][0]), "fr": data_c["BASE_HAPPINESS"],
                 "ex": base_exp[i], "ca": num(db[3][0]), "gr": growth[db[8][0]], "cat": Y.proper(cat),
                 "h": round((h // 100 * 12 + h % 100) * 0.254), "w": round(w * 0.45359237),  # -> dm, hg
                 "tx": say(body), "lv": lv,
                 "tm": [[tm_label(m), mkey[m]] for m in sorted((m for m in tmhm if tmnum[m][0] != "mt"), key=lambda m: (tmnum[m][0] == "hm", tmnum[m][1]))],
                 "tu": [mkey[m] for m in tmhm if tmnum[m][0] == "mt"], "eggm": eggm}
            if isinstance(e["g"].get("f"), float) and e["g"]["f"].is_integer():
                e["g"]["f"] = int(e["g"]["f"])
            # battle/core.asm: an item 25% of the time (rolls 192-255), item 2 when a second roll is under 8 percent (20 / 256)
            hi = {}
            for item, pct in zip((db[4][0], db[5][0]), (25 * 236 / 256, 25 * 20 / 256)):
                if item != "NO_ITEM":
                    hi[item_name[item]] = hi.get(item_name[item], 0) + pct
            if hi:
                e["hi"] = [[n, round(p) if abs(p - round(p)) < 0.1 else round(p, 1), ""] for n, p in hi.items()]
            DX.append(e)
            evos += [(k, suffix, a) for a in evo]

            # sprites: the first frame of the front picture (its size from the base stats), the back picture (6x6);
            # palettes by species (PokemonPalettes), a form's by its picture's name (CrystalOnix: OnixCrystalPalette)
            fw = int(dn[0][0])
            pic = re.sub(r"^([A-Z][a-z]+)(\w+)$", r"\2\1", label) if suffix else pics[i - 1]
            front, back = pic_file[pic + "Frontpic"], pic_file[pic + "Backpic"]
            pals = (pic + "Palette", pic + "ShinyPalette") if suffix else (pal_list[2 * i - 2][0], pal_list[2 * i - 1][0])
            (light, dark), (slight, sdark) = (C.colours(RELEASE_SHINY[x]) if x in RELEASE_SHINY else rgb(pal_of[x]) for x in pals)
            SPR[k] = [len(IM), len(IM) + 1, len(PL)]
            IM += [PR.pic(tiles(front, fw)[:fw * 8], light, dark), PR.pic(tiles(back, 6), light, dark)]
            PL.append((b"\xff\xff\xff" + light + dark + b"\0\0\0").hex() + "|" + (b"\xff\xff\xff" + slight + sdark + b"\0\0\0").hex())
    DX.sort(key=lambda e: e["no"])  # stable: a species' forms stay after it
    keys = {e["k"] for e in DX}
    for k, suffix, a in evos:
        how, p = a[0], a[1:]
        text = {
            "EVOLVE_LEVEL": lambda: f"Lv. {p[0]}",
            "EVOLVE_ITEM": lambda: f"Use {item_name[p[0]]}",
            "EVOLVE_TRADE": lambda: "Trade" if p[0] == "-1" else f"Trade holding {item_name[p[0]]}",
            "EVOLVE_HAPPINESS": lambda: f"Level up with high friendship ({data_c['HAPPINESS_TO_EVOLVE']}+)"
            + {"TR_MORNDAY": " by morning or day", "TR_NITE": " at night"}.get(p[0], ""),
            "EVOLVE_STAT": lambda: f"Lv. {p[0]} with Attack " + {"ATK_GT_DEF": "higher than", "ATK_LT_DEF": "lower than", "ATK_EQ_DEF": "equal to"}[p[1]] + " Defense",
            "EVOLVE_MAP": lambda: "Level up in " + LANDMARKS["full"](p[1][4:]),  # GROUP_X, MAP_X
            "EVOLVE_MOVE": lambda: f"Level up knowing {mname[p[0]]}",
            "EVOLVE_FEMALE": lambda: f"Lv. {p[0]}, female",
            "EVOLVE_ALONGSIDE": lambda: f"Level up with {name[p[0]]} in the party",
        }[how]()
        to = p[-1].lower()
        if p[0] == "KANTO_STONE":  # items/item_effects.asm .SpecialKanto: the Kanto Stone gives the Kantonese form
            suffix = "kanto"
        EDGES.append({"a": k, "b": to + "_" + suffix if suffix and to + "_" + suffix in keys else to, "t": text, "mg": 0})

    # ---------- wild encounters ----------
    def table_of(entries):
        """[(species, rate, (lo, hi))] -> ROMDocs entries, one per species (rates summed, levels spanned)."""
        out = {}
        for sp, rate, (lo, hi) in entries:
            nm = name[sp]
            if nm in out:
                out[nm][1] += rate
                out[nm][2] = (min(out[nm][2][0], lo), max(out[nm][2][1], hi))
            else:
                out[nm] = [nm, rate, (lo, hi)]
        return [[nm, round(r, 1) if round(r, 1) != int(r) else int(r), f"L{a}" if a == b else f"L{a}-{b}"] for nm, r, (a, b) in out.values()]

    rows = {}

    def add(c, row):
        rows.setdefault(c, []).append(row)

    def timed(tables):
        """[morn, day, nite] -> ROMDocs "g": parts that share a table are grouped."""
        g = []
        for label, t in zip(["Morning", "Day", "Night"], tables):
            same = next((x for x in g if x[1] == t), None)
            if same:
                same[0].append(label)
            else:
                g.append([[label], t])
        return g

    # engine/wildmons.asm ChooseWildEncounter: a 1-100 roll picks the first slot whose bracket is at or above it;
    # surfing adds 0-4 levels (35 / 30 / 20 / 10 / 5%). The game reads its region's files only (IsInJohto: Johto's
    # files are the Orange Islands'); the swarm files are empty.
    cw = labelled("engine/wildmons.asm")["ChooseWildEncounter"]

    def brackets(label):
        i = next(j for j, l in enumerate(cw) if l.strip().startswith("." + label))
        cuts = []
        for l in cw[i + 1:]:
            if args(l, "db"):
                cuts.append(num(args(l, "db")[0]))
            elif cuts:
                break
        return [b - a for a, b in zip([0] + cuts, cuts)]
    grass_slots, water_slots = brackets("GrassMonTable"), brackets("WaterMonTable")
    assert sum(grass_slots) == sum(water_slots) == 100 and len(grass_slots) == 7 and len(water_slots) == 3
    dropped = []
    for r, stem in enumerate(("johto", "kanto")):
        for water in (False, True):
            cur, mons = None, {}
            for l in lines(f"data/wild/{stem}_{'water' if water else 'grass'}.asm"):
                if args(l, "map"):
                    cur = args(l, "map")[0]
                    mons[cur] = []
                elif cur and args(l, "db") and len(args(l, "db")) == 2 and args(l, "db")[1] in species:
                    mons[cur].append((args(l, "db")[1], int(args(l, "db")[0])))
            for c, ms in mons.items():
                slots = water_slots if water else grass_slots
                assert len(ms) == len(slots) * (1 if water else 3), (stem, c, len(ms))
                if c not in maps or LANDMARKS["region"](c) != r:
                    dropped.append(f"{c} ({stem} {'water' if water else 'grass'})")
                    continue
                parts = [ms[j * len(slots):(j + 1) * len(slots)] for j in range(len(ms) // len(slots))]
                t = [table_of([(sp, p, (lv, lv + 4 if water else lv)) for (sp, lv), p in zip(part, slots)]) for part in parts]
                add(c, {"sub": "", "m": "Surf", "hm": "Surf", "d": t[0], "n": "same"} if water else
                    {"sub": "", "m": "Walk", "hm": "None", "g": timed(t)})
    if dropped:
        print("wild tables the game never reads (map in another region's file):", dropped)

    # fishing (engine/fish.asm): a 0-255 roll picks the first entry whose threshold it is at or under; USE_TIME n reads
    # TimeFishGroups: its first Pokémon by morning and day, its second by night. A map fishes by its header's group
    # where the facing tile is water. The Master Rod's tables are left out: no script gives the rod.
    fish_src = labelled("data/wild/fish.asm")
    fish_groups = [args(l, "dbwwww")[1:] for l in fish_src["FishGroups"] if args(l, "dbwwww")]
    fish_rows, cur = {}, None
    for l in fish_src["FishGroups"]:
        m = re.match(r"^\.(\w+):", l)
        if m:
            cur = m.group(1)
            fish_rows[cur] = []
        elif cur and args(l, "db"):
            fish_rows[cur].append(args(l, "db"))
    time_fish = [args(l, "db") for l in fish_src["TimeFishGroups"] if args(l, "db")]
    misc_c = PR.consts("constants/misc_constants.asm")

    def fish_table(group):
        """{"fish": [[rod, entries]]} by morning / day, and by night."""
        out = []
        for night in (False, True):
            rods = []
            for rod, label in zip(("OLD ROD", "GOOD ROD", "SUPER ROD"), fish_groups[misc_c[group] - 1]):
                prev, t = -1, []
                for thr, sp, lvl in fish_rows[label.lstrip(".")]:
                    if sp == "USE_TIME":
                        tf = time_fish[int(lvl)]
                        sp, lvl = (tf[2], tf[3]) if night else (tf[0], tf[1])
                    t.append((sp, (num(thr) - prev) * 100 / 256, (int(lvl), int(lvl))))
                    prev = num(thr)
                assert prev == 255, (group, rod)
                rods.append([rod, table_of(t)])
            out.append({"fish": rods})
        return out
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        if mp["fish"] != "FISHGROUP_NONE" and has_water(c):
            day, nite = fish_table(mp["fish"])
            g = {"d": day, "n": "same"} if day == nite else {"g": [[["Morning", "Day"], day], [["Night"], nite]]}
            add(c, {"sub": "", "m": "Fish", "hm": "Old / Good / Super Rod", **g})

    # Headbutt (engine/events_3.asm TreeMonEncounter: a normal and a rare table per set) and Rock Smash rocks
    # (RockMonEncounter: a 40% chance, then the set's first table); TreeMons is indexed by the set number
    ev3 = labelled("engine/events_3.asm")
    tree_sets = C.table("engine/events_3.asm", "TreeMons")

    def tree_tables(label):
        out, t = [], []
        for l in ev3[label]:
            a = args(l, "db")
            if a == ["-1"]:
                out.append(table_of(t))
                t = []
            elif a and len(a) == 3:
                t.append((a[1], int(a[0]), (int(a[2]), int(a[2]))))
        return out
    for label, rock in (("TreeMonMaps", False), ("RockMonMaps", True)):
        for l in ev3[label]:
            a = args(l, "treemon_map")
            if not a or a[0] == "\\1":
                continue
            t = tree_tables(tree_sets[int(a[1])])
            if rock:
                add(a[0], {"sub": "", "m": "Rock Smash", "hm": "Rock Smash", "d": t[0], "n": "same"})
            else:
                add(a[0], {"sub": "Normal trees", "m": "Headbutt", "hm": "Headbutt", "d": t[0], "n": "same"})
                add(a[0], {"sub": "Rare trees", "m": "Headbutt", "hm": "Headbutt", "d": t[1], "n": "same"})

    # gifts and one-time battles written plainly in map scripts
    statics = []  # (map, label, species, level, note)
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        for label, src in labelled(mp["file"]).items():
            for l in src:
                for cmd, note in (("givepoke", "Prize (coins)" if c.endswith("GAME_CORNER") else "Gift"), ("giveegg", "Gift Egg"),
                                  ("loadwildmon", "One-time battle")):
                    a = args(l, cmd)
                    if a and a[0] in species:
                        statics.append((c, label, a[0], int(a[1]), note))
    for c, label, sp, lvl, note in statics:
        st = next((r for r in rows.get(c, []) if r["m"] == "Static"), None)
        if not st:
            add(c, {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"})
            st = rows[c][-1]
        if [name[sp], f"L{lvl}", note] not in st["d"]:
            st["d"].append([name[sp], f"L{lvl}", note])

    # areas: one per landmark name, in the game's landmark order (Valencia Island first); a map other than the
    # landmark's own is its "sub"; the link maps (SPECIAL_MAP) go last
    areas = {}
    for c in sorted(rows, key=lambda c: (lm_index[maps[c]["lm"]] or len(lm_index), maps[c]["order"])):
        nm = landmark(c)
        area = areas.setdefault(nm, {"name": nm, "kind": KIND.get(maps.get(maps[c]["lm"], maps[c])["env"], "land"), "rows": []})
        for r in rows[c]:
            r["sub"] = " ".join(x for x in (sub_of(c), r["sub"]) if x)
            area["rows"].append(r)
    DATA = list(areas.values())
    for a in DATA:
        if a["kind"] != "city" and all(r["m"] in ("Surf", "Fish") for r in a["rows"]):
            a["kind"] = "water"
    area_index = {a["name"]: i for i, a in enumerate(DATA)}

    # the roamers (InitRoamMons, once the TV in your house reports them after the Orange League): RoamMaps' maps
    init = "\n".join(labelled("engine/wildmons.asm")["InitRoamMons"])
    roam_lv = int(re.search(r"ld a, (\d+)\n\s*ld \[wRoamMon1Level\]", init).group(1))
    roam_maps = [x for l in labelled("engine/wildmons.asm")["RoamMaps"] if args(l, "roam_map") for x in [args(l, "roam_map")[0]] + args(l, "roam_map")[2:]]
    where = ", ".join(dict.fromkeys(landmark(c) for c in roam_maps))
    ROAM = {sp.lower(): f"Roams {where} at Lv. {roam_lv}, once the TV in your house reports it after the Orange League"
            for sp in re.findall(r"ld a, (\w+)\n\s*ld \[wRoamMon\dSpecies\]", init)}

    # ---------- items ----------
    attrs = [args(l, "item_attribute") for l in lines("items/item_attributes.asm") if args(l, "item_attribute")]
    idesc = labelled("items/item_descriptions.asm")
    item_desc = [say(Y.quoted(idesc[d])) for d in C.table("items/item_descriptions.asm", "ItemDescriptions")]
    pocket_c = PR.consts("constants/item_constants.asm")
    assert len(attrs) == len(item_c) - 1, (len(attrs), len(item_c))
    ITEMS, ikey = [], {}
    for c, v in sorted(item_c.items(), key=lambda x: x[1]):
        if v == 0:
            continue
        a = attrs[v - 1]
        it = {"k": c.lower().replace("_", "-"), "n": item_name.get(c, c), "c": pocket_c[a[4]] - 1, "d": "", "loc": []}
        mv = c[3:] if c[:3] in ("TM_", "HM_") else None
        if mv:  # a TM: named by its move, described by the move's description
            it.update(k=tm_label(mv).lower(), n=f"{tm_label(mv)} {mname[mv]}", d=MV[mkey[mv]]["d"], mv=mkey[mv])
        else:
            it["d"] = item_desc[v - 1]
        if num(a[0]):
            it["pr"] = num(a[0])
        ITEMS.append(it)
        ikey[c] = it

    unknown = set()

    def found(item, c, how, note=""):
        it = ikey.get(item)
        if it is None or c not in maps:
            unknown.add(item)
            return
        nm = landmark(c)
        place = [nm, area_index.get(nm, -1), how, note]
        if how == "g" or place not in it["loc"]:  # a clerk or gift met twice in one place is one
            it["loc"].append(place)

    # shops (engine/mart.asm GetMart: Marts by mart id; the bitter and bargain shops are in no map)
    mart_c = PR.consts("constants/item_constants.asm")
    mart_src = labelled("items/marts.asm")
    marts = C.table("items/marts.asm", "Marts")

    def shop(mid):
        if mid not in mart_c or mart_c[mid] >= len(marts):
            return []
        return [(a[0], f"¥{ikey[a[0]].get('pr', 0):,}") for a in (args(l, "db") for l in mart_src[marts[mart_c[mid]]]) if a and a[0] in ikey]

    def script_gifts(src):
        """Items a script hands over: [(item, note)]."""
        out = []
        for l in src:
            for cmd in ("verbosegiveitem", "giveitem"):
                a = args(l, cmd)
                if a and a[0] in ikey:
                    qty = int(a[1]) if len(a) > 1 and a[1].isdigit() else 1
                    out.append((a[0], f"×{qty}" if qty > 1 else ""))
        return out
    fruit = [args(l, "db")[0] for l in labelled("engine/fruit_trees.asm")["FruitTreeItems"] if args(l, "db")]
    fruit_c = PR.consts("constants/map_constants.asm")
    qty = lambda a: f"×{a[1]}" if len(a) > 1 and a[1].isdigit() and int(a[1]) > 1 else ""
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        body = map_labels(c)
        for l in lines(mp["file"]):
            o = PR.person(l)
            if o and o["type"] == "PERSONTYPE_ITEMBALL":
                a = next((args(x, "itemball") for x in body.get(o["args"][11], []) if args(x, "itemball")), None)
                if a:
                    found(a[0], c, "g", qty(a))
            a = args(l, "signpost")
            if a and len(a) == 4 and a[2] == "SIGNPOST_ITEM":
                h = body_arg(body, a[3], "dwb", 1)
                if h:
                    found(h, c, "h")
        for label, src in labelled(mp["file"]).items():
            for item, note in script_gifts(src):
                found(item, c, "n", note)
            for l in src:
                if args(l, "pokemart"):
                    for item, note in shop(args(l, "pokemart")[1]):
                        found(item, c, "s", note)
                if args(l, "fruittree"):
                    found(fruit[fruit_c[args(l, "fruittree")[0]] - 1], c, "b")
    if unknown:
        print("items placed in maps but not in the item tables:", sorted(unknown))

    ATLASDATA, ATLASIMGS = atlas(rows, statics, ikey, name, species, fruit, fruit_c, script_gifts)
    return {"DX": DX, "DATA": DATA, "ATLASDATA": ATLASDATA, "ATLASIMGS": ATLASIMGS, "MV": MV, "EDGES": EDGES, "SPR": SPR,
            "IM": IM, "PL": PL, "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
            "ITEMS": ITEMS, "ITCATS": ITCATS, "ITIMG": [], "DAYPARTS": [], "HACKNAME": "Orange", "REGION": "",
            "KINDL": KINDL, "METHODS": METHODS, "CREDIT": CREDIT, "PACKDATE": PACKDATE, "PACKREV": PACKREV, "ROAM": ROAM}


# ---------- the Atlas ----------

def atlas(rows, statics, ikey, name, species, fruit, fruit_c, script_gifts):
    """(ATLASDATA, ATLASIMGS) as PR.atlas makes them: every map drawn from its blocks, metatiles and tiles in the
    palettes LoadMapPals picks, the towns and routes placed on one overview per region by their connections, pins for
    warps, items, trainers and gifts."""
    events = import_romdocs.event_flags(SRC)  # the item finder: hidden items' event flags
    maps, ts = MAPS, tilesets()
    landmark, region_of, sub_of = LANDMARKS["name"], LANDMARKS["region"], LANDMARKS["sub_of"]
    keep = [c for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]) if mp["camel"] in ts["blk"]]
    ids = {c: i for i, c in enumerate(keep)}

    # ---------- palettes, as LoadMapPals chooses them ----------
    color = labelled("engine/color.asm")
    bg = rgb("tilesets/bg.pal")
    lmp = color["LoadMapPals"]
    perm_ptr = [args(l, "dw")[0].lstrip(".") for l in lmp if args(l, "dw")]
    perm_rows, cur = {}, None
    for l in lmp:
        m = re.match(r"^\.(\w+)", l)
        if m:
            cur = m.group(1)
            perm_rows[cur] = []
        elif cur and args(l, "db"):
            perm_rows[cur].append([num(x) for x in args(l, "db")])
    perm_c = PR.consts("constants/map_constants.asm")
    roof_pals = rgb("tilesets/roof.pal")
    # predef/crystal.asm LoadSpecialMapPalette: tilesets with 8 palettes of their own (by time of day where it
    # jumps to LoadEightTimeOfDayBGPalettes); its .ice_path, .crystal_cave, .shamouti_island and .navel_island
    # checks are followed below
    sp = labelled("predef/crystal.asm")
    pal_file = {lb: re.search(r'INCLUDE "(.+)"', "\n".join(src)).group(1) for lb, src in sp.items() if lb.endswith("Palette") and "INCLUDE" in "\n".join(src)}
    special = {t: (p, j == "LoadEightTimeOfDayBGPalettes") for p, t, j in
               re.findall(r"ld hl, (\w+)\n\s*cp (TILESET_\w+)\n\s*jp z, (LoadEight\w+)", "\n".join(sp["LoadSpecialMapPalette"]))}

    def special_pal(c):
        """(palette label, by time of day) of a map LoadSpecialMapPalette serves, else None."""
        mp, at = maps[c], lambda m: (maps[m]["group"], maps[m]["num"])
        t, here = mp["tileset"], (mp["group"], mp["num"])
        if t in special:
            return special[t]
        if t == "TILESET_ICE_PATH" and mp["env"] != "INDOOR":  # the Hall of Fame keeps its own
            return "IcePathPalette", False
        if t == "TILESET_CAVE" and mp["group"] == maps["CRYSTAL_CAVE_1F"]["group"]:  # by map number in that group
            if mp["num"] in (maps["CRYSTAL_CAVE_1F"]["num"], maps["CRYSTAL_CAVE_B1"]["num"]):
                return "CrystalCavePalette", False
            if mp["num"] in [maps[m]["num"] for m in ("VICTORY_ROAD_F1", "VICTORY_ROAD_F2", "VICTORY_ROAD_F3", "VICTORY_ROAD_EAST", "VICTORY_ROAD_EXIT_ROOM")]:
                return "VictoryRoadPalette", False
        if t == "TILESET_SHAMOUTI_ISLAND" and mp["group"] == maps["SHAMOUTI_ISLAND"]["group"]:
            if here in [at(m) for m in ("SHAMOUTI_ISLAND", "SHAMOUTI_BAY", "SHAMOUTI_NORTH_BEACH", "LIGHTNING_ISLAND", "FIRE_ISLAND")]:
                return "ShamoutiIslandPalette", True
            if here == at("ICE_ISLAND"):
                return "IceIslandPalette", True
        if t != "TILESET_ILEX_FOREST" and here == at("NAVEL_ISLAND"):
            return "NavelIslandPalette", True
        return None

    def palettes(c):
        """The map's 8 background palettes by day (or its fixed time of day); a town or route's roof colours over
        palette 6's middle two."""
        mp = maps[c]
        tod = TOD[mp["tod"]]
        s = special_pal(c)
        if s:
            cols = rgb(pal_file[s[0]])[(tod * 32 if s[1] else 0):]
            pals = [cols[i * 4:i * 4 + 4] for i in range(8)]
        else:
            idx = perm_rows[perm_ptr[perm_c[mp["env"]]]][tod]
            pals = [bg[i * 4:i * 4 + 4] for i in idx]
        if mp["env"] in ("TOWN", "ROUTE"):
            g = mp["group"] * 4 + (2 if tod == 2 else 0)
            pals[6] = [pals[6][0]] + roof_pals[g:g + 2] + [pals[6][3]]
        return pals

    # LoadTileset: three tilesets take the map group's 9 roof tiles at $0a (LoadMapGroupRoof)
    roof_tilesets = set(re.findall(r"cp (TILESET_\w+)", "\n".join(labelled("home/map.asm")["LoadTileset"])))
    roof_src = labelled("tilesets/roofs.asm")
    group_roof = [num(args(l, "db")[0]) for l in roof_src["MapGroupRoofs"] if args(l, "db")]
    roof_files = [re.search(r'"(.+)"', l).group(1) for l in roof_src["Roofs"] if "INCBIN" in l]

    def render(c):
        """RGB bytes (w*32 x h*32) of a map. LoadTileset: tiles $00-$7e in VRAM bank 0, the next 128 in bank 1; the
        palette map gives each tile id its bank and palette."""
        mp = maps[c]
        w, h, t = mp["w"], mp["h"], mp["tileset"]
        meta, gfx, palmap, pals = ts["meta"][t], tiles(ts["gfx"][t]), ts["pal"][t], palettes(c)
        r = group_roof[mp["group"]] if mp["group"] < len(group_roof) else -1
        roof = tiles(roof_files[r]) if t in roof_tilesets and 0 <= r < len(roof_files) else None
        blocks = unlz(ts["blk"][mp["camel"]]).ljust(w * h, b"\0")
        blank = [[0] * 8] * 8
        tile_cache, block_cache = {}, {}

        def tile(n):
            if n not in tile_cache:
                bank, p = palmap[n] if n < len(palmap) else (0, 0)
                i = (n & 0x7f) + 0x80 * bank
                if bank == 0 and roof and 0x0a <= n < 0x0a + len(roof):
                    src = roof[n - 0x0a]
                else:
                    src = gfx[i] if (n & 0x7f) < 0x7f or bank else blank
                    src = src if i < len(gfx) else blank
                tile_cache[n] = [b"".join(pals[p][v] for v in row) for row in src]
            return tile_cache[n]

        def block(b):
            if b not in block_cache:
                tt = [tile(meta[b * 16 + i]) if b * 16 + i < len(meta) else tile(0) for i in range(16)]
                block_cache[b] = [b"".join(tt[ty * 4 + tx][y] for tx in range(4)) for ty in range(4) for y in range(8)]
            return block_cache[b]
        out = []
        for by in range(h):
            row = [block(blocks[by * w + bx]) for bx in range(w)]
            out += [b"".join(r_[y] for r_ in row) for y in range(BLOCK)]
        return w * BLOCK, h * BLOCK, b"".join(out)

    def title(c):
        return landmark(c) + (" · " + sub_of(c) if sub_of(c) else "")

    # connections (maps/second_map_headers.asm): direction, target label, target, offset in blocks along the edge
    conns, cur = {}, None
    for l in lines("maps/second_map_headers.asm"):
        a = args(l, "map_header_2")
        if a:
            cur = a[1]
            conns[cur] = []
        a = args(l, "connection")
        if a and cur and len(a) == 4:
            conns[cur].append((a[0], a[2], num(a[3])))

    # trainers: parties by class and id; a portrait and palette per class
    classes, ids_of, cls = {}, {}, None
    for l in lines("constants/trainer_constants.asm"):
        if l.startswith("NUM_TRAINER_CLASSES"):
            break
        a = args(l, "trainerclass")
        if a:
            cls = a[0]
            classes[cls], n = len(classes), 1
        elif cls and args(l, "const"):
            ids_of[(cls, args(l, "const")[0])] = n
            n += 1
    class_names = proper_names("text/trainer_class_names.asm")
    groups = C.table("trainers/trainer_pointers.asm", "TrainerGroups")
    party_src = labelled("trainers/trainers.asm")
    tr_pics = [args(l, "dba")[0] for l in lines("gfx/pics/trainer_pic_pointers.asm") if args(l, "dba")]
    pic_file = incbins("gfx/pics.asm")
    tr_pals = [PR.pal_lines([l]) for l in lines("gfx/trainers/palette_pointers.asm") if "INCLUDE" in l]  # by class (0: the player)
    trainers, portraits, portrait_of, trainer_of = [], [], {}, {}

    @functools.lru_cache(maxsize=None)
    def parties(cls):
        out = []
        for l in party_src.get(groups[classes[cls] - 1], []):
            m = re.match(r'\s*db\s+"([^"]*)@"', l)
            if m:
                out.append({"name": Y.proper(m.group(1)), "mons": []})
            a = args(l, "db")
            if out and a and len(a) >= 2 and a[0].isdigit() and a[1] in species:
                out[-1]["mons"].append([name[a[1]], a[0]])
        return out

    def trainer(cls, tid):
        n = ids_of.get((cls, tid)) or (int(tid) if tid.isdigit() else 0)
        ps = parties(cls) if cls in classes and 0 < classes[cls] <= len(groups) else []
        if not 0 < n <= len(ps):
            return None, None
        if (cls, n) not in trainer_of:
            if cls not in portrait_of:
                i = classes[cls] - 1
                light, dark = (tr_pals[classes[cls]] if classes[cls] < len(tr_pals) else [b"\x80\x80\x80"] * 2)[:2]
                path = pic_file.get(tr_pics[i], "") if i < len(tr_pics) else ""
                portrait_of[cls] = None
                if path and os.path.isfile(os.path.join(SRC, path)):
                    portraits.append(PR.pic(tiles(path, 7), light, dark))
                    portrait_of[cls] = len(portraits) - 1
            trainers.append({"mons": ps[n - 1]["mons"], "pic": portrait_of[cls]})
            trainer_of[(cls, n)] = len(trainers) - 1
        return f"{class_names[classes[cls] - 1]} {ps[n - 1]['name']}".strip(), trainer_of[(cls, n)]

    at = lambda x, y: (num(str(x)) * STEP + STEP // 2, num(str(y)) * STEP + STEP // 2)
    warps = {c: [(num(a[1]), num(a[0]), a[3], num(a[2])) for a in (args(l, "warp_def") for l in lines(maps[c]["file"])) if a and len(a) == 4]
             for c in keep}  # warp_def y, x, warp number, map
    pin_count, out_maps = {}, []
    for c in keep:
        src, body, pins = lines(maps[c]["file"]), map_labels(c), []

        def item_pin(x, y, item, how, note="", flag=None):
            if item in ikey:  # a hidden item's event flag, set once it's picked up (the app's item finder)
                pins.append(["item", *at(x, y), ikey[item]["k"], [], how, note] + ([flag] if flag is not None else []))
        for x, y, dest, n in warps[c]:
            if dest not in ids:
                continue
            px, py = at(x, y)
            if any(p[0] == "warp" and p[4][0] == ids[dest] and abs(p[1] - px) + abs(p[2] - py) <= 2 * STEP for p in pins):
                continue  # a two-tile doorway is one entrance
            tw = warps[dest][n - 1] if 0 < n <= len(warps[dest]) else None
            pins.append(["warp", px, py, title(dest), [ids[dest]] + (list(at(tw[0], tw[1])) if tw else []), "Entrance"])
        for l in src:
            a = args(l, "signpost")
            if a and len(a) == 4 and a[2] == "SIGNPOST_ITEM":
                h = body_arg(body, a[3], "dwb", 1)
                if h:
                    item_pin(a[1], a[0], h, "h", flag=events.get(body_arg(body, a[3], "dwb", 0)))
            o = PR.person(l)
            if not o:
                continue
            x, y, kind, a = o["x"], o["y"], o["type"], o["args"]
            script = body.get(a[11], [])
            if kind == "PERSONTYPE_ITEMBALL":
                b = next((args(s, "itemball") for s in script if args(s, "itemball")), None)
                if b:
                    item_pin(x, y, b[0], "g", f"×{b[1]}" if len(b) > 1 and b[1].isdigit() and int(b[1]) > 1 else "")
            elif kind == "PERSONTYPE_TRAINER":
                t = next((args(s, "trainer") for s in script if args(s, "trainer")), None)
                nm, tr = trainer(t[1], t[2]) if t else (None, None)
                if nm:
                    pins.append(["trainer", *at(x, y), nm, [], "Trainer battle", tr])
            elif kind == "PERSONTYPE_SCRIPT":
                tree = next((args(s, "fruittree") for s in script if args(s, "fruittree")), None)
                if tree:
                    item_pin(x, y, fruit[fruit_c[tree[0]] - 1], "b")
                for item, note in script_gifts(script):
                    item_pin(x, y, item, "n", note)
                fights = list(dict.fromkeys(tuple(args(s, "loadtrainer")) for s in script if args(s, "loadtrainer")))
                if fights:  # the first team written: a leader's first battle, the rival's first starter case
                    nm, tr = trainer(*fights[0])
                    if nm:
                        pins.append(["trainer", *at(x, y), nm, [], "Trainer battle" + (f" · first of {len(fights)} teams" if len(fights) > 1 else ""), tr])
                for mc, label, sp_, lvl, note in statics:
                    if mc == c and label == a[11]:
                        pins.append(["pokemon", *at(x, y), name[sp_], [], f"{note} · Lv. {lvl}"])
        for p in pins:
            pin_count[p[0]] = pin_count.get(p[0], 0) + 1
        mp = maps[c]
        room = sub_of(c)
        m = {"id": ids[c], "key": c, "rom": [mp["group"], mp["num"]], "name": landmark(c), "w": mp["w"] * BLOCK, "h": mp["h"] * BLOCK, "crop": [0, 0], "part": 0,
             "links": [[DIRS[d], title(t), [ids[t]]] for d, t, _ in conns.get(c, []) if t in ids],
             "wl": 1 if c in rows else 0, "pins": pins, "im": ids[c]}
        if room:
            m["roomLabel"] = room
        out_maps.append(m)
    for m in out_maps:
        if m["wl"] and sum(1 for x in out_maps if x["name"] == m["name"] and x["wl"]) > 1:
            m["ws"] = list(dict.fromkeys(r["sub"] for r in rows[m["key"]]))

    # ---------- the overviews: towns and routes placed by their connections, one per region ----------
    outdoor = [c for c in keep if maps[c]["env"] in ("TOWN", "ROUTE") and any(t in ids for _, t, _ in conns.get(c, []))]
    region = {c: REGIONS[region_of(c)] for c in keep}
    pos, comps = {}, []
    edges = {c: [] for c in outdoor}
    for c in outdoor:
        cw_, ch = maps[c]["w"], maps[c]["h"]
        for d, t, off in conns.get(c, []):
            if t not in edges:
                continue
            tw, th = maps[t]["w"], maps[t]["h"]
            dx, dy = {"north": (off, -th), "south": (off, ch), "west": (-tw, off), "east": (cw_, off)}[d]
            edges[c].append((t, dx, dy))
            edges[t].append((c, -dx, -dy))
    for c in outdoor:
        if c in pos:
            continue
        pos[c], comp, todo = (0, 0), [c], [c]
        while todo:
            a = todo.pop()
            for t, dx, dy in edges[a]:
                if t not in pos:
                    pos[t] = (pos[a][0] + dx, pos[a][1] + dy)
                    comp.append(t)
                    todo.append(t)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    placed_box = {}  # region -> [x0, y0, x1, y1] of what is placed so far (blocks)
    for comp in comps:
        r = max(set(region[c] for c in comp), key=lambda x: sum(region[c] == x for c in comp))
        for c in comp:
            region[c] = r
        x0, y0 = min(pos[c][0] for c in comp), min(pos[c][1] for c in comp)
        shift = (placed_box[r][0] - x0, placed_box[r][3] + 8 - y0) if r in placed_box else (-x0, -y0)  # an island: below
        for c in comp:
            pos[c] = (pos[c][0] + shift[0], pos[c][1] + shift[1])
        xs = [pos[c][0] for c in comp] + [pos[c][0] + maps[c]["w"] for c in comp]
        ys = [pos[c][1] for c in comp] + [pos[c][1] + maps[c]["h"] for c in comp]
        old = placed_box.get(r, [min(xs), min(ys), max(xs), max(ys)])
        placed_box[r] = [min(old[0], min(xs)), min(old[1], min(ys)), max(old[2], max(xs)), max(old[3], max(ys))]
    for m in out_maps:
        if m["key"] in pos:
            m["world"] = [pos[m["key"]][0] * BLOCK, pos[m["key"]][1] * BLOCK]
            m["region"] = region[m["key"]]
    reached = {p[4][0] for m in out_maps for p in m["pins"] if p[0] == "warp"} | {m["id"] for m in out_maps if "world" in m}
    reached |= {int(l[2][0]) for m in out_maps for l in m["links"]}
    other = [m["id"] for m in out_maps if m["id"] not in reached]

    imgs = []
    with tempfile.TemporaryDirectory() as tmp:
        for c in keep:
            w, h, px = render(c)
            open(os.path.join(tmp, f"{ids[c]:04d}.ppm"), "wb").write(b"P6 %d %d 255\n" % (w, h) + px)
        subprocess.run(["magick", "mogrify", "-format", "webp", "-define", "webp:lossless=true", "-define", "webp:method=6",
                        os.path.join(tmp, "*.ppm")], check=True)
        for c in keep:
            imgs.append(base64.b64encode(open(os.path.join(tmp, f"{ids[c]:04d}.webp"), "rb").read()).decode())
    print(f"atlas: {len(out_maps)} maps ({sum(1 for m in out_maps if 'world' in m)} on overviews: "
          f"{', '.join(sorted({m['region'] for m in out_maps if 'region' in m}))}), pins {pin_count}, {len(trainers)} trainers, "
          f"{len(portraits)} portraits, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures")
    regions = [r for r in REGIONS if any(m.get("region") == r for m in out_maps)]  # the Orange Islands first
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": other, "regions": regions}, imgs


def check_orange(c):
    """Self-check against facts read by hand from the 2026 Patch's source (beta-nightly's, where they're the same)."""
    dx = {e["k"]: e for e in c["DX"]}
    assert len(c["DX"]) == 253 + 22 and len(c["PL"]) == len(c["DX"])  # the species, then base_stats.asm's 22 forms
    # base_stats/bulbasaur.asm: 45 49 49 45 65 65 (hp atk def spd sat sdf), Grass / Poison, catch 45, FEMALE_12_5,
    # MONSTER + PLANT; base_experience.asm 64; entries/bulbasaur.asm "SEED", dw 204, 150 (2'04", 15.0 lb)
    b = dx["bulbasaur"]
    assert b["no"] == 1 and b["s"] == [45, 49, 49, 65, 65, 45] and b["t"] == ["grass", "poison"] and b["ca"] == 45, b
    assert b["g"] == {"f": 12.5} and b["eg"] == ["Monster", "Grass"] and b["ex"] == 64 and (b["cat"], b["h"], b["w"]) == ("Seed", 7, 68)
    # vulpix.asm is Ice (form 1, the Alolan one); vulpix_kanto.asm Fire; their stones (evos_attacks.asm)
    assert dx["vulpix"]["t"] == ["ice"] and dx["vulpix_kanto"]["t"] == ["fire"] and dx["onix_crystal"]["t"] == ["crystal"]
    edge = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edge[("vulpix", "ninetales")] == "Use Ice Stone" and edge[("vulpix_kanto", "ninetales_kanto")] == "Use Fire Stone"
    assert edge[("eevee", "leafeon")] == "Level up in Butwal Island West Grotto"  # EVOLVE_MAP, GROUP_BUTWAL_ISLAND_WEST_GROTTO
    assert edge[("pikachu", "raichu_kanto")] == "Use Kanto Stone" and edge[("mantyke", "mantine")] == "Level up with Remoraid in the party"
    mv = {m["n"]: m for m in c["MV"].values()}
    assert [44, next(k for k, m in c["MV"].items() if m["n"] == "Swords Dance")] in dx["psyduck"]["lv"]  # "db 44, PSYCHIC"
    assert C.colour([19, 20, 19]).hex() in c["PL"][c["SPR"]["magneton"][2]].split("|")[1]  # RELEASE_SHINY
    assert mv["Shadow Claw"]["k"] == "s" and mv["Dark Pulse"]["k"] == "p" and mv["Ember"]["p"] == "40"  # by type: no PSS
    # add_tm POWERUPPUNCH is TM01; item_attribute 10000; TrovitopolisTMMart sells it
    tm01 = next(i for i in c["ITEMS"] if i["k"] == "tm01")
    assert c["MV"][tm01["mv"]]["n"] == "Poweruppunch" and tm01["pr"] == 10000 and tm01["c"] == 3
    assert ["Trovitopolis", tm01["loc"][0][1], "s", "¥10,000"] in tm01["loc"], tm01
    poke = next(i for i in c["ITEMS"] if i["k"] == "poke-ball")  # TangeloMart: POKE_BALL; item_attribute 200
    assert any(l[0] == "Tangelo Island" and l[2:] == ["s", "¥200"] for l in poke["loc"]), poke["loc"]
    # wild tables by hand: johto_grass.asm ROUTE_49 morning 6 PARAS, 6 CATERPIE, 7 BELLSPROUT, 7 CATERPIE, 6 NIDORAN_F,
    # 7 NIDORAN_M, 7 PIKIPEK by 30 30 20 10 5 4 1; johto_water.asm VALENCIA_ISLAND 6 TENTACOOL x3, +0-4 surfing;
    # fish.asm .Shore_Old (FISHGROUP_SHORE): 70 percent + 1 = 179 -> 180 / 256 Krabby, then 38 / 256 each
    area = {a["name"]: a for a in c["DATA"]}
    row = lambda a, m, sub="": next(r for r in area[a]["rows"] if r["m"] == m and r["sub"] == sub)
    assert row("Route 49", "Walk")["g"][0] == [["Morning", "Day"], [["Paras", 30, "L6"], ["Caterpie", 40, "L6-7"], ["Bellsprout", 20, "L7"],
                                                                    ["Nidoran♀", 5, "L6"], ["Nidoran♂", 4, "L7"], ["Pikipek", 1, "L7"]]]
    assert row("Valencia Island", "Surf")["d"] == [["Tentacool", 100, "L6-10"]]
    assert dict(row("Route 49", "Fish")["g"][0][1]["fish"])["OLD ROD"] == [["Krabby", 70.3, "L10"], ["Tentacool", 14.8, "L10"], ["Goldeen", 14.8, "L10"]]
    assert ["Bulbasaur", "L10", "Gift"] in row("Valencia Island", "Static", "Ivys Lab")["d"]  # IvysLab.asm givepoke BULBASAUR, 10
    assert ["Snorlax", "L30", "One-time battle"] in row("7 Grapefruits", "Static")["d"]  # loadwildmon SNORLAX, 30
    assert c["ROAM"]["latias"].startswith("Roams Route 49, Route 50, Route 51, Route 52, Route 55") and "Lv. 60" in c["ROAM"]["latios"]
    for a in c["DATA"]:
        for r in a["rows"]:
            for t in ([t for _, t in r["g"]] if "g" in r else [r["d"]]):
                for tt in ([t] if isinstance(t, list) else [x for _, x in t["fish"]]):
                    if r["m"] != "Static":
                        assert abs(sum(e[1] for e in tt) - 100) < 0.6, (a["name"], r, tt)
    # the Atlas: Valencia Island first; ValenciaIsland.asm person_event SPRITE_POKE_BALL, 7, 41 ... ValenciaIslandMagnet;
    # connection west, Route49, ROUTE_49, -2: Route 49 sits west, 2 blocks up
    atlas = {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}
    val, r49 = atlas[("Valencia Island", None)], atlas[("Route 49", None)]
    assert c["ATLASDATA"]["regions"] == ["Orange Islands", "Kanto"] and val["region"] == "Orange Islands" and c["DATA"][0]["name"] == "Valencia Island"
    assert ["item", 41 * 16 + 8, 7 * 16 + 8, "magnet", [], "g", ""] in val["pins"]
    assert r49["world"][0] + r49["w"] == val["world"][0] and r49["world"][1] == val["world"][1] - 2 * 32
    assert atlas[("Cinnabar Island", None)]["key"] == "CINNABAR_ISLAND" and len(c["ATLASIMGS"]) == len(c["ATLASDATA"]["maps"]) == 266  # 2026: Trovitopolis's Groomer
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    print("  checks passed")


def main():
    c = build()
    check_orange(c)
    import_romdocs.import_guide(SLUG, {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    rows = sum(len(a["rows"]) for a in c["DATA"])
    print(f"{len(c['DX'])} Pokémon and forms, {len(c['DATA'])} areas with {rows} encounter tables, {len(c['ITEMS'])} items "
          f"({locs} with places), {len(c['SPR'])} sprite sets, {len(c['MV'])} moves, {len(c['EDGES'])} evolutions")


if __name__ == "__main__":
    main()
