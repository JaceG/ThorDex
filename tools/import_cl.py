#!/usr/bin/env python3
"""Builds the Crystal Legacy guide pack from the hack's own source code (github.com/cRz-Shadows/Pokemon_Crystal_Legacy).

  git clone -q https://github.com/cRz-Shadows/Pokemon_Crystal_Legacy.git data-src/crystallegacy   # once
  git -C data-src/crystallegacy checkout -q V1.3.1   # the release (tag on 6394641, published 2024-08-30)
  python3 tools/import_cl.py                         # writes data-src/packs/crystal-legacy/
  python3 -I tools/make_pack.py data-src/packs/crystal-legacy data-src/packs-out

Like tools/import_pc.py and tools/import_yl.py: it reads the pokecrystal-based assembly (base stats, learnsets, wild
tables, map scripts, marts, pictures, tilesets...) and builds the constants a ROMDocs guide page holds, then hands them
to import_romdocs.import_guide. Read as pokecrystal.gbc, the USA 1.0 build (no _CRYSTAL11, _CRYSTAL_AU, _DEBUG): the
release's USA 1.0 patch is made from it. Gen 2 has no abilities or EVs; physical / special goes by type (Ghost
special, Dark physical in this hack). Maps are drawn by day; a dark cave as it looks after Flash.
"""
import base64, functools, os, re, subprocess, sys, tempfile

import import_pc as P  # its pure helpers: code, args, join, png_shades (absolute paths), png
import import_romdocs
import import_yl as Y  # proper(): the game's capitals as a guide writes names

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data-src", "crystallegacy")
SLUG = "crystal-legacy"
BUILD = set()  # -D flags: none is pokecrystal.gbc (USA 1.0)
CREDIT = ("Pokédex, encounters, items, maps and sprites read from Crystal Legacy's source code "
          "(github.com/cRz-Shadows/Pokemon_Crystal_Legacy, V1.3.1) by TheSmithPlays and contributors.")
PACKDATE = "2024-08-30"
PACKREV = 0  # +1 whenever this script's output changes, so installed copies update
ITCATS = ["Items", "Key Items", "Poké Balls", "TMs & HMs"]  # the pockets: ITEM, KEY_ITEM, BALL, TM_HM
KINDL = {"g": "Ground item", "h": "Hidden item", "n": "NPC gift", "s": "Shop", "b": "Fruit tree"}
METHODS = ["Walk", "Surf", "Fish", "Headbutt", "Rock Smash", "Swarm", "Bug Contest", "Static"]
KIND = {"TOWN": "city", "ROUTE": "land", "CAVE": "cave", "DUNGEON": "cave", "INDOOR": "city", "GATE": "land", "ENVIRONMENT_5": "land"}
EGG_NAMES = {"WATER_1": "Water 1", "WATER_2": "Water 2", "WATER_3": "Water 3", "GROUND": "Field", "PLANT": "Grass",
             "HUMANSHAPE": "Human-Like", "INDETERMINATE": "Amorphous", "NONE": "Undiscovered"}  # as the constants' comments name them
BLOCK, STEP = 32, 16
DIRS = {"north": "North", "south": "South", "west": "West", "east": "East"}

args, code = P.args, P.code


# ---------- reading the source ----------

@functools.lru_cache(maxsize=None)
def lines(rel):
    """A file's lines as the build sees them: `if DEF(X)` / `if !DEF(X)` blocks kept or dropped by BUILD."""
    out, stack = [], []
    for line in open(os.path.join(SRC, rel), encoding="utf-8", errors="replace"):  # Orange 2026: Latin-1 in comments
        c = code(line).upper()
        m = re.fullmatch(r"IF\s+(!?)DEF\((\w+)\)", c)
        if m:
            stack.append((m.group(2) in BUILD) != (m.group(1) == "!"))
            continue
        if re.match(r"IF\b", c):
            stack.append(None)
        elif c == "ELSE" and stack:
            if stack[-1] is not None:
                stack[-1] = not stack[-1]
                continue
        elif c == "ENDC" and stack:
            if stack.pop() is not None:
                continue
        if all(s is not False for s in stack):
            out.append(line.rstrip("\n"))
    return tuple(out)


def num(expr, known=None, cv=0):
    """An RGBDS number expression (old syntax: $ff, %101, 70 percent + 1, 1 << 3, names from `known`)."""
    def name(m):
        w = m.group(0)
        return w if w == "percent" else str(cv) if w == "const_value" else str(known[w]) if known and w in known else w
    e = re.sub(r"\b[A-Za-z_]\w*\b", name, expr).replace("percent", "* 255 // 100").replace("$", "0x").replace("%", "0b")
    e = re.sub(r"(?<!/)/(?!/)", "//", e)
    if not re.fullmatch(r"[\dxa-fA-Fb\s+\-*/()<>|&]+", e):
        raise ValueError(expr)
    return eval(e, {"__builtins__": {}})


@functools.lru_cache(maxsize=None)
def consts(rel, defs=False):
    """{NAME: n} of a file's const lists (const_def start[, step], const, const_skip, const_next; add_tm / add_hm make
    TM_ / HM_ items). defs: also every `X EQU <number>` / `DEF X EQU` / `X = ` (const_value is the count there)."""
    out, n, step, macro = {}, 0, 1, False
    for l in lines(rel):
        c = code(l)
        if re.match(r"\w+:\s+MACRO\b", c):
            macro = True
        if macro:
            macro = c != "ENDM"
            continue
        w = c.split(None, 1)
        if not w:
            continue
        a = [x.strip() for x in w[1].split(",")] if len(w) > 1 else []
        if w[0] == "const_def":
            n, step = num(a[0], out) if a else 0, num(a[1], out) if len(a) > 1 else 1
        elif w[0] == "const_next":
            n = num(a[0], out)
        elif w[0] == "const_skip":
            n += step * (num(a[0], out) if a else 1)
        elif w[0] in ("const", "add_tm", "add_hm"):
            out[{"add_tm": "TM_", "add_hm": "HM_"}.get(w[0], "") + a[0]] = n
            n += step
        elif defs:
            m = re.fullmatch(r"(?:DEF\s+)?(\w+)\s+(?:EQU|=)\s+(.+)", c)
            if m:
                try:
                    out[m.group(1)] = num(m.group(2), out, n)
                except (ValueError, SyntaxError):  # a string, or a name from another file
                    pass
    return out


@functools.lru_cache(maxsize=None)
def labelled(rel):
    """{label: [lines under it]} (top-level labels; local .labels stay in their parent). Labels written one after
    another share what follows."""
    out, cur = {}, []
    for l in lines(rel):
        m = re.match(r"^\s*(\w+):{1,2}(.*)", l)  # a label may be indented (evos_attacks.asm: Houndour)
        if m and not re.match(r"\s*MACRO\b", m.group(2)):
            if any(code(x) for x in cur):
                cur = []
            out[m.group(1)] = cur
            l = m.group(2)
        cur.append(l)
    return out


def table(rel, label, cmd="dw"):
    """The first argument of each `cmd` line under `label` (a pointer table)."""
    return [args(l, cmd)[0] for l in labelled(rel)[label] if args(l, cmd)]


def li(rel, label):
    return [re.search(r'"([^"]*)"', l).group(1) for l in labelled(rel)[label] if re.match(r'\s*li\s+"', l)]


def incbins(rel, ext=r"\.\w+"):
    """{label: file} of `Label: INCBIN "file"` lines (labels in a row share the next INCBIN / INCLUDE)."""
    out, pending = {}, []
    for l in lines(rel):
        pending += re.findall(r"^\s*(\w+):", l)
        m = re.search(r'(?:INCBIN|INCLUDE) "([^"]+)"', l)
        if m:
            out.update((x, m.group(1)) for x in pending)
            pending = []
    return out


def say(parts):
    """Text box lines as one sentence, in the guide's words (#MON is Pokémon)."""
    return P.join([p.replace("#MON", "Pokémon").replace("#mon", "Pokémon").replace("<PKMN>", "Pokémon") for p in parts])


def place(s):
    """A landmark's name as a guide writes it: "LAKE OF¯RAGE" Lake of Rage."""
    return re.sub(r"(?<=\w) (Of|The) ", lambda m: " " + m.group(1).lower() + " ", Y.proper(s.replace("¯", " ")))


def colour(v):
    """A GBC colour (5-bit r, g, b) as 8-bit RGB bytes."""
    return bytes((c << 3) | (c >> 2) for c in v)


def colours(src):
    """Every colour of `RGB r,g,b[, r,g,b...]` lines (and the .pal files they INCLUDE), as 8-bit RGB bytes."""
    out = []
    for l in src:
        a = args(l, "RGB")
        if a:
            v = [int(x) for x in a]
            out += [colour(v[i:i + 3]) for i in range(0, len(v), 3)]
        m = re.match(r'\s*INCLUDE "(.+\.pal)"', l)
        if m:
            out += colours(lines(m.group(1)))
    return out


def middle(png_rel):
    """The two middle colours of an indexed PNG (`INCBIN "x.gbcpal", middle_colors`), as the GBC stores them."""
    plte = dict(import_romdocs.png_chunks(open(os.path.join(SRC, png_rel), "rb").read()))[b"PLTE"]
    return [colour([c >> 3 for c in plte[i:i + 3]]) for i in (3, 6)]


def pic_palettes(rel):
    """[light, dark] pairs of a palette table made of INCBIN gbcpal middle_colors / INCLUDE .pal / RGB lines."""
    out = []
    for l in lines(rel):
        m = re.match(r'\s*INCBIN "(.+)\.gbcpal", middle_colors', l)
        if m:
            out += middle(m.group(1) + ".png")
        else:
            out += colours([l])
    return [out[i:i + 2] for i in range(0, len(out), 2)]


def shades(rel):
    return P.png_shades(os.path.join(SRC, rel))


# ---------- the game's tables ----------

def build():
    """Every constant import_guide reads, as a dict."""
    pk = consts("constants/pokemon_constants.asm", True)
    order = list(consts("constants/pokemon_constants.asm").items())
    species = {k: v for k, v in order[:[v for _, v in order].index(pk["NUM_POKEMON"]) + 1] if v > 0}  # then EGG, Unown letters
    names = [Y.proper(s) for s in re.findall(r'db "([^"]*)"', "\n".join(labelled("data/pokemon/names.asm")["PokemonNames"]))][:len(species)]
    assert len(names) == len(species) == 251, (len(names), len(species))
    name = {k: names[v - 1] for k, v in species.items()}
    data_c = consts("constants/pokemon_data_constants.asm", True)

    # types: physical / special by type (engine/battle/effect_commands.asm: Ghost special, Dark physical, else SPECIAL on)
    type_c = consts("constants/type_constants.asm", True)
    tstr = {m.group(1): m.group(2) for m in (re.match(r'^(\w+):\s*db "([^"@]*)', l) for l in lines("data/types/names.asm")) if m}
    tptr = table("data/types/names.asm", "TypeNames")
    type_name = {t: tstr[tptr[v]].lower() for t, v in consts("constants/type_constants.asm").items()}
    special = lambda t: t == "GHOST" or t != "DARK" and type_c[t] >= type_c["SPECIAL"]

    # moves: "m<N>", N its place in the move table
    move_rows = [args(l, "move") for l in labelled("data/moves/moves.asm")["Moves"] if args(l, "move")]
    move_names = [Y.proper(s) for s in li("data/moves/names.asm", "MoveNames")]
    md = labelled("data/moves/descriptions.asm")
    move_desc = [say(Y.quoted(md[d])) for d in table("data/moves/descriptions.asm", "MoveDescriptions")]
    assert len(move_rows) == len(move_names) and len(move_desc) >= len(move_rows), (len(move_rows), len(move_names), len(move_desc))
    move_c = consts("constants/move_constants.asm")
    mkey = {c: f"m{v - 1}" for c, v in move_c.items() if 0 < v <= len(move_rows)}
    mname = {c: move_names[v - 1] for c, v in move_c.items() if 0 < v <= len(move_rows)}
    MV = {}
    for i, (_, _, power, mtype, acc, pp, chance) in enumerate(move_rows):
        pw = num(power)
        MV[f"m{i}"] = {"n": move_names[i], "t": type_name[mtype], "k": "o" if pw == 0 else "s" if special(mtype) else "p",
                       "p": "—" if pw <= 1 else str(pw), "a": str(num(acc)), "pp": num(pp), "d": move_desc[i],
                       "x": f"{num(chance)}% chance of the extra effect." if num(chance) else ""}

    # TMs, HMs and tutors: constants/item_constants.asm add_tm / add_hm / add_mt, in their *_TMNUM order
    tmnum, tm_order = {}, []
    for l in lines("constants/item_constants.asm"):
        m = re.match(r"\s*add_(tm|hm|mt)\s+(\w+)", l)
        if m:
            tm_order.append((m.group(1), m.group(2)))
            kind = m.group(1)
            tmnum[m.group(2)] = (kind, sum(1 for k, _ in tm_order if k == kind))
    tm_label = lambda mv: {"tm": "TM", "hm": "HM", "mt": "MT"}[tmnum[mv][0]] + f"{tmnum[mv][1]:02d}"

    # ---------- Pokédex ----------
    growth = {c: Y.proper(c[7:].replace("_", " ")) for c in data_c if c.startswith("GROWTH_") and not c.startswith("GROWTH_RATE")}
    evo_ptr = table("data/pokemon/evos_attacks_pointers.asm", "EvosAttacksPointers")
    evo_body = labelled("data/pokemon/evos_attacks.asm")
    egg_ptr = table("data/pokemon/egg_move_pointers.asm", "EggMovePointers")
    egg_body = labelled("data/pokemon/egg_moves.asm")
    dex_ptr = table("data/pokemon/dex_entry_pointers.asm", "PokedexDataPointerTable", "dba")
    dex_file = incbins("data/pokemon/dex_entries.asm")
    base_files = [re.search(r'"(.*)"', l).group(1) for l in lines("data/pokemon/base_stats.asm") if l.startswith("INCLUDE")]
    item_c = consts("constants/item_constants.asm", True)
    item_names = li("data/items/names.asm", "ItemNames")
    item_name = {c: Y.proper(item_names[v - 1]) for c, v in item_c.items() if 0 < v <= len(item_names)}
    for t in (evo_ptr, egg_ptr, dex_ptr, base_files):
        assert len(t) == 251, len(t)

    # pictures: front (first frame of the animation sheet) and back; palettes: two middle colours per species, then shiny
    pic_ptr = [x for x in (args(l, "dba_pic") or args(l, "dbw") for l in labelled("data/pokemon/pic_pointers.asm")["PokemonPicPointers"]) if x]
    pic_file = incbins("gfx/pics.asm")
    unown_ptr = table("data/pokemon/unown_pic_pointers.asm", "UnownPicPointers", "dba_pic")
    mon_pals = pic_palettes("data/pokemon/palettes.asm")[2:]  # 2: the 000 filler and its shiny

    DX, EDGES, SPR, IM, PL = [], [], {}, [], []
    for f in base_files:
        db = [args(l, "db") for l in lines(f) if args(l, "db")]
        assert len(db) == 11, (f, db)
        sp = db[0][0]
        hp, atk, df, spe, sat, sdf = (int(x) for x in db[1])
        t = [type_name[x] for x in db[2]]
        held, gender, hatch = db[5], db[6][0], int(db[8][0])
        eggs = next(args(l, "dn") for l in lines(f) if args(l, "dn"))
        tmhm = next((args(l, "tmhm") for l in lines(f) if args(l, "tmhm")), [])
        i = species[sp]
        dex = lines(dex_file[dex_ptr[i - 1]])
        cat, *body = Y.quoted(dex)  # db "LEAF@", then the text's db / next / page lines
        h, w = (int(x) for x in next(args(l, "dw") for l in dex if args(l, "dw")))
        # learnsets and evolutions: `db 0` ends the evolutions, then the level-up moves
        evo, lv, on = [], [], "evo"
        for l in evo_body[evo_ptr[i - 1]]:
            a = args(l, "db")
            if not a or on == "end":
                continue
            if a == ["0"]:
                on = "lv" if on == "evo" else "end"
            elif on == "evo":
                evo.append(a)
            else:
                lv.append([int(a[0]), mkey[a[1]]])
        eggm = []
        for l in egg_body[egg_ptr[i - 1]]:
            a = args(l, "db")
            if a == ["-1"]:
                break
            if a:
                eggm.append(mkey[a[0]])
        e = {"k": sp.lower(), "n": name[sp], "no": i, "rn": 0, "mg": 0, "tg": "", "s": [hp, atk, df, sat, sdf, spe], "ev": [0] * 6,
             "t": list(dict.fromkeys(t)),
             "g": {"none": True} if gender == "GENDER_UNKNOWN" else {"f": float(gender[8:].replace("_", ".")) if "_" in gender[8:] else int(gender[8:])},
             "eg": list(dict.fromkeys(EGG_NAMES.get(x[4:], x[4:].title()) for x in eggs)), "cy": hatch, "fr": data_c["BASE_HAPPINESS"],
             "ex": num(db[4][0]), "ca": num(db[3][0]), "gr": growth[db[10][0]], "cat": Y.proper(cat),
             "h": round((h // 100 * 12 + h % 100) * 0.254), "w": round(w * 0.45359237),  # feet/inches, 0.1 lb -> dm, hg
             "tx": say(body), "lv": lv,
             "tm": [[tm_label(m), mkey[m]] for m in sorted((m for m in tmhm if tmnum[m][0] != "mt"), key=lambda m: (tmnum[m][0] == "hm", tmnum[m][1]))],
             "tu": [mkey[m] for m in tmhm if tmnum[m][0] == "mt"], "eggm": eggm}
        # engine/battle/core.asm: an item 25% of the time (rolls 192-255), item 2 when a second roll is under 8 percent (20 / 256)
        hi = {}
        for item, pct in zip(held, (25 * 236 / 256, 25 * 20 / 256)):
            if item != "NO_ITEM":
                hi[item_name[item]] = hi.get(item_name[item], 0) + pct
        if hi:
            e["hi"] = [[n, round(p) if abs(p - round(p)) < 0.1 else round(p, 1), ""] for n, p in hi.items()]
        DX.append(e)
        for a in evo:
            how, p = a[0], a[1:]
            text = {
                "EVOLVE_LEVEL": lambda: f"Lv. {p[0]}",
                "EVOLVE_ITEM": lambda: f"Use {item_name[p[0]]}",
                "EVOLVE_TRADE": lambda: "Trade" if p[0] == "-1" else f"Trade holding {item_name[p[0]]}",
                "EVOLVE_HAPPINESS": lambda: "Level up with high friendship" + {"TR_MORNDAY": " (morning or day)", "TR_NITE": " (night)"}.get(p[0], ""),
                "EVOLVE_STAT": lambda: f"Lv. {p[0]} with Attack " + {"ATK_GT_DEF": "higher than", "ATK_LT_DEF": "lower than", "ATK_EQ_DEF": "equal to"}[p[1]] + " Defense",
            }[how]()
            EDGES.append({"a": e["k"], "b": p[-1].lower(), "t": text, "mg": 0})

        # sprites: Unown is drawn as Unown A (UnownPicPointers), in Unown's palette
        front, back = (unown_ptr[0], unown_ptr[1]) if pic_ptr[2 * i - 2][0] == "-1" else (pic_ptr[2 * i - 2][0], pic_ptr[2 * i - 1][0])
        (light, dark), (slight, sdark) = mon_pals[2 * i - 2], mon_pals[2 * i - 1]
        fw, _, rows = shades(re.sub(r"(\.animated)?\.2bpp\.lz$", ".png", pic_file[front]))
        _, _, brows = shades(re.sub(r"\.2bpp\.lz$", ".png", pic_file[back]))
        SPR[e["k"]] = [len(IM), len(IM) + 1, len(PL)]
        IM += [base64.b64encode(P.png(rows[:fw], light, dark)).decode(), base64.b64encode(P.png(brows, light, dark)).decode()]
        PL.append((b"\xff\xff\xff" + light + dark + b"\0\0\0").hex() + "|" + (b"\xff\xff\xff" + slight + sdark + b"\0\0\0").hex())
    DX.sort(key=lambda e: e["no"])

    # ---------- maps ----------
    map_rows = [args(l, "map") for l in lines("data/maps/maps.asm") if args(l, "map") and len(args(l, "map")) == 8]
    maps, group, number = {}, 0, 0
    for l in lines("constants/map_constants.asm"):
        if args(l, "newgroup"):
            group, number = group + 1, 0
        a = args(l, "map_const")
        if a and len(a) == 3:
            number += 1
            row = map_rows[len(maps)]
            assert a[0].replace("_", "") == row[0].upper().replace("_", ""), (a[0], row[0])
            maps[a[0]] = {"camel": row[0], "file": f"maps/{row[0]}.asm", "tileset": row[1], "env": row[2], "lm": row[3][9:],
                          "tod": row[6], "fish": row[7], "group": group, "num": number, "w": int(a[1]), "h": int(a[2]), "order": len(maps)}
    assert len(maps) == len(map_rows)
    lm_c = consts("constants/landmark_constants.asm", True)
    lm_labels = [args(l, "landmark")[2] for l in lines("data/maps/landmarks.asm") if args(l, "landmark") and len(args(l, "landmark")) == 3]
    lm_text = labelled("data/maps/landmarks.asm")
    landmark = {c[9:]: place(Y.quoted(lm_text[lm_labels[v]])[0]) for c, v in lm_c.items() if c.startswith("LANDMARK_") and v < len(lm_labels)}
    lm_index = {c[9:]: v for c, v in lm_c.items() if c.startswith("LANDMARK_")}

    def sub_of(c, lm):
        """A map other than the landmark's own: its name less the landmark's ("ROUTE_29_ROUTE_46_GATE" Route 46 Gate)."""
        rest = c[len(lm) + 1:] if c.startswith(lm + "_") else "" if c == lm else c
        return " ".join(w if re.fullmatch(r"B?\d+F", w) else w.capitalize() for w in rest.split("_") if w)

    # ---------- wild encounters ----------
    def table_of(entries):
        """[(species, rate, (lo, hi))] -> ROMDocs entries, one per species (rates summed, levels spanned)."""
        out = {}
        for sp, rate, (lo, hi) in entries:
            n = name[sp]
            if n in out:
                out[n][1] += rate
                out[n][2] = (min(out[n][2][0], lo), max(out[n][2][1], hi))
            else:
                out[n] = [n, rate, (lo, hi)]
        return [[n, round(r, 1) if round(r, 1) != int(r) else int(r), f"L{a}" if a == b else f"L{a}-{b}"] for n, r, (a, b) in out.values()]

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

    # engine/overworld/wildmons.asm: a 1-100 roll picks the first slot whose bracket is at or above it; surfing adds
    # 0-4 levels (35 / 30 / 20 / 10 / 5%)
    def brackets(label):
        cuts = [int(args(l, "mon_prob")[0]) for l in labelled("data/wild/probabilities.asm")[label] if args(l, "mon_prob")]
        return [b - a for a, b in zip([0] + cuts, cuts)]
    grass_slots, water_slots = brackets("GrassMonProbTable"), brackets("WaterMonProbTable")
    assert sum(grass_slots) == sum(water_slots) == 100

    def wild_file(rel, water, start=r"\s*def_(?:grass|water)_wildmons\s+(\w+)|\s*map_id\s+(\w+)"):
        out, cur = {}, None
        for l in lines(rel):
            m = re.match(start, l)
            if m:
                cur = m.group(1) or m.group(2)
                out[cur] = []
            elif cur and args(l, "db") and len(args(l, "db")) == 2 and args(l, "db")[1] in species:
                lv, sp = args(l, "db")
                out[cur].append((sp, int(lv)))
        res = {}
        for c, mons in out.items():
            slots = water_slots if water else grass_slots
            assert len(mons) == len(slots) * (1 if water else 3), (rel, c, len(mons))
            parts = [mons[j * len(slots):(j + 1) * len(slots)] for j in range(len(mons) // len(slots))]
            res[c] = [table_of([(sp, r, (lv, lv + 4 if water else lv)) for (sp, lv), r in zip(part, slots)]) for part in parts]
        return res

    for region in ("johto", "kanto"):
        for c, t in wild_file(f"data/wild/{region}_grass.asm", False).items():
            add(c, {"sub": "", "m": "Walk", "hm": "None", "g": timed(t)})
        for c, t in wild_file(f"data/wild/{region}_water.asm", True).items():
            add(c, {"sub": "", "m": "Surf", "hm": "Surf", "d": t[0], "n": "same"})
    for c, t in wild_file("data/wild/swarm_grass.asm", False).items():
        add(c, {"sub": "", "m": "Swarm", "hm": "None", "g": timed(t)})
    for c, t in wild_file("data/wild/swarm_water.asm", True).items():
        add(c, {"sub": "Surfing", "m": "Swarm", "hm": "Surf", "d": t[0], "n": "same"})

    # fishing (engine/events/fish.asm): a 0-255 roll picks the first entry whose threshold it is at or under; species 0
    # (time_group n) reads TimeFishGroups: its first Pokémon by morning and day, its second by night
    fish_labels = {m.group(1): [] for m in (re.match(r"^\.(\w+):", l) for l in lines("data/wild/fish.asm")) if m}
    pending, filled = [], False
    for l in lines("data/wild/fish.asm"):
        m = re.match(r"^\.(\w+):", l)
        if m:
            if filled:
                pending, filled = [], False
            pending.append(m.group(1))
            continue
        a = args(l, "db")
        if pending and a and len(a) in (2, 3) and "percent" in a[0]:
            filled = True
            for p in pending:
                fish_labels[p].append(a)
    time_fish = [args(l, "db") for l in labelled("data/wild/fish.asm")["TimeFishGroups"] if args(l, "db")]
    fish_groups = [args(l, "fishgroup")[1:] for l in labelled("data/wild/fish.asm")["FishGroups"] if args(l, "fishgroup")]
    group_c = consts("constants/map_data_constants.asm")

    def fish_table(group):
        """{"fish": [[rod, entries]]} by morning / day and by night."""
        out = []
        for night in (False, True):
            rods = []
            for rod, label in zip(("OLD ROD", "GOOD ROD", "SUPER ROD"), fish_groups[group_c[group] - 1]):
                prev, t = -1, []
                for a in fish_labels[label[1:]]:
                    thr = num(a[0])
                    if len(a) == 2:  # time_group n: "0, n" once the EQUS is expanded
                        tf = time_fish[int(a[1].split()[-1])]
                        sp, lv = (tf[2], tf[3]) if night else (tf[0], tf[1])
                    else:
                        sp, lv = a[1], a[2]
                    t.append((sp, (thr - prev) * 100 / 256, (int(lv), int(lv))))
                    prev = thr
                assert prev == 255, (group, rod)
                rods.append([rod, table_of(t)])
            out.append({"fish": rods})
        return out

    # where you can fish: a map with a fishing group and a water tile (FishFunction: the facing tile must be WATER_TILE)
    coll_c = consts("constants/collision_constants.asm", True)
    coll_kind = [args(l, "db")[0] for l in labelled("data/collision/collision_permissions.asm")["TileCollisionTable"] if args(l, "db")]
    water_coll = {c for c, v in coll_c.items() if c.startswith("COLL_") and v < len(coll_kind) and coll_kind[v].split("|")[0].strip() == "WATER_TILE"}
    ts = tilesets()

    def has_water(c):
        mp = maps[c]
        blk = ts["blk"].get(mp["camel"])
        if not blk or mp["tileset"] not in ts["coll"]:
            return False
        coll = ts["coll"][mp["tileset"]]
        return any(b < len(coll) and any("COLL_" + x in water_coll for x in coll[b])
                   for b in set(open(os.path.join(SRC, blk), "rb").read()))
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        if mp["fish"] != "FISHGROUP_NONE" and has_water(c):
            day, nite = fish_table(mp["fish"])
            g = {"d": day, "n": "same"} if day == nite else {"g": [[["Morning", "Day"], day], [["Night"], nite]]}
            add(c, {"sub": "", "m": "Fish", "hm": "Old / Good / Super Rod", **g})
            # GetFishGroupIndex: on a swarm day (wFishingSwarmFlag) these groups read their swarm table instead
            swarm = {"FISHGROUP_QWILFISH": "FISHGROUP_QWILFISH_SWARM", "FISHGROUP_REMORAID": "FISHGROUP_REMORAID_SWARM"}.get(mp["fish"])
            if swarm and fish_table(swarm) != [day, nite]:
                day, nite = fish_table(swarm)
                g = {"d": day, "n": "same"} if day == nite else {"g": [[["Morning", "Day"], day], [["Night"], nite]]}
                add(c, {"sub": "Swarm", "m": "Fish", "hm": "Old / Good / Super Rod", **g})

    # headbutt trees (a common and a rare table each; set 0 has none: GetTreeMons) and Rock Smash rocks
    tree_src = labelled("data/wild/treemons.asm")
    tree_sets = table("data/wild/treemons.asm", "TreeMons")
    rock_sets = table("data/wild/treemons.asm", "RockSmashMons")
    set_c = consts("constants/pokemon_data_constants.asm")

    def tree_tables(label):
        out, t = [], []
        for l in tree_src[label]:
            a = args(l, "db")
            if a == ["-1"]:
                out.append(table_of(t))
                t = []
            elif a and len(a) == 3:
                t.append((a[1], int(a[0]), (int(a[2]), int(a[2]))))
        return out
    on_rocks = False
    for l in lines("data/wild/treemon_maps.asm"):
        on_rocks = on_rocks or l.startswith("RockMonMaps")
        a = args(l, "treemon_map")
        if not a:
            continue
        if on_rocks:
            add(a[0], {"sub": "", "m": "Rock Smash", "hm": "Rock Smash", "d": tree_tables(rock_sets[set_c[a[1]]])[0], "n": "same"})
        elif set_c[a[1]] > 0:
            t = tree_tables(tree_sets[set_c[a[1]]])
            add(a[0], {"sub": "Normal trees", "m": "Headbutt", "hm": "Headbutt", "d": t[0], "n": "same"})
            add(a[0], {"sub": "Rare trees", "m": "Headbutt", "hm": "Headbutt", "d": t[1], "n": "same"})

    # Bug-Catching Contest: a 0-99 roll less each chance in turn (the -1 row ends the list)
    contest = [args(l, "db") for l in labelled("data/wild/bug_contest_mons.asm")["ContestMons"] if args(l, "db")]
    add("NATIONAL_PARK_BUG_CONTEST", {"sub": "", "m": "Bug Contest", "hm": "None", "n": "same",
                                      "d": table_of([(sp, int(p), (int(lo), int(hi))) for p, sp, lo, hi in contest if p != "-1"])})

    # gifts and one-time battles written plainly in map scripts
    statics = []  # (map, label, species, level, note)
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        for label, src in labelled(mp["file"]).items():
            for j, l in enumerate(src):
                for cmd, note in (("givepoke", "Prize (coins)" if "GAME_CORNER" in c else "Gift"), ("giveegg", "Gift Egg"),
                                  ("loadwildmon", "One-time battle")):
                    a = args(l, cmd)
                    if a and a[0] in species and not (j + 1 < len(src) and args(src[j + 1], "catchtutorial")):  # Route 29's demo
                        lvl = num(a[1], consts("constants/battle_constants.asm", True))
                        statics.append((c, label, a[0], lvl, note))
    for c, label, sp, lvl, note in statics:
        st = next((r for r in rows.get(c, []) if r["m"] == "Static"), None)
        if not st:
            add(c, {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"})
            st = rows[c][-1]
        if [name[sp], f"L{lvl}", note] not in st["d"]:
            st["d"].append([name[sp], f"L{lvl}", note])

    # areas: one per landmark, in the game's landmark order; a map other than the landmark's own is its "sub"
    areas = {}
    for c in sorted(rows, key=lambda c: (lm_index[maps[c]["lm"]], maps[c]["order"])):
        lm = maps[c]["lm"]
        area = areas.setdefault(lm, {"name": landmark[lm], "kind": KIND.get(maps.get(lm, maps[c])["env"], "land"), "rows": []})
        for r in rows[c]:
            r["sub"] = " ".join(x for x in (sub_of(c, lm), r["sub"]) if x)
            area["rows"].append(r)
    DATA = list(areas.values())
    for a in DATA:
        if a["kind"] != "city" and all(r["m"] in ("Surf", "Fish") for r in a["rows"]):
            a["kind"] = "water"
    area_index = {a["name"]: i for i, a in enumerate(DATA)}

    # roamers (engine/overworld/wildmons.asm InitRoamMons, started by maps/BurnedTowerB1F.asm; RoamMaps)
    init = "\n".join(labelled("engine/overworld/wildmons.asm")["InitRoamMons"])
    roam_sp = re.findall(r"ld a, (\w+)\n\s*ld \[wRoamMon\dSpecies\]", init)
    roam_lv = int(re.search(r"ld a, (\d+)\n\s*ld \[wRoamMon1Level\]", init).group(1))
    roam_maps = [args(l, "roam_map")[0] for l in lines("data/wild/roammon_maps.asm") if args(l, "roam_map")]
    route_no = sorted(int(landmark[maps[c]["lm"]].split()[-1]) for c in roam_maps)
    runs = [[route_no[0], route_no[0]]]
    for r in route_no[1:]:
        if r == runs[-1][1] + 1:
            runs[-1][1] = r
        else:
            runs.append([r, r])
    where = " and ".join(f"{a}–{b}" if a != b else str(a) for a, b in runs)
    ROAM = {sp.lower(): f"Roams Routes {where} at Lv. {roam_lv} once it flees the Burned Tower; never while you surf" for sp in roam_sp}

    # ---------- items ----------
    num_items = item_c["NUM_ITEMS"]
    attrs = [args(l, "item_attribute") for l in labelled("data/items/attributes.asm")["ItemAttributes"] if args(l, "item_attribute")]
    idesc = labelled("data/items/descriptions.asm")
    item_desc = [say(Y.quoted(idesc[d])) for d in table("data/items/descriptions.asm", "ItemDescriptions")]
    pocket_c = consts("constants/item_data_constants.asm")
    ITEMS, ikey = [], {}

    def add_item(c, k, n, cat, d, pr=0, mv=None):
        it = {"k": k, "n": n, "c": cat, "d": d, "loc": []}
        if pr:
            it["pr"] = pr
        if mv:
            it["mv"] = mv
        ITEMS.append(it)
        ikey[c] = it
    for c, v in sorted(item_c.items(), key=lambda x: x[1]):
        if 0 < v <= num_items and c in consts("constants/item_constants.asm") and not re.fullmatch(r"ITEM_[0-9A-F]{2}", c) \
                and item_names[v - 1] != "TERU-SAMA":  # unused slots
            a = attrs[v - 1]
            add_item(c, c.lower().replace("_", "-"), item_name[c], pocket_c[a[4]] - 1, item_desc[v - 1], num(a[0]))
    for kind, mv in tm_order:
        if kind != "mt":
            c = ("TM_" if kind == "tm" else "HM_") + mv
            add_item(c, tm_label(mv).lower(), f"{tm_label(mv)} {mname[mv]}", 3, MV[mkey[mv]]["d"], num(attrs[item_c[c] - 1][0]), mkey[mv])

    unknown = set()

    def found(item, c, how, note=""):
        it = ikey.get(item)
        if it is None or c not in maps:
            unknown.add(item)
            return False
        nm = landmark[maps[c]["lm"]]
        place_ = [nm, area_index.get(nm, -1), how, note]
        if how != "s" or place_ not in it["loc"]:  # a town's two clerks are one shop here
            it["loc"].append(place_)
        return True
    fruit = [args(l, "db")[0] for l in labelled("data/items/fruit_trees.asm")["FruitTreeItems"] if args(l, "db")]
    fruit_c = consts("constants/script_constants.asm")
    mart_c = consts("constants/mart_constants.asm")
    mart_labels = table("data/items/marts.asm", "Marts")
    mart_src = labelled("data/items/marts.asm")
    mart_items = {m: [args(l, "db")[0] for l in mart_src[m] if args(l, "db") and args(l, "db")[0] in ikey] for m in mart_labels}

    def script_gifts(src):
        """Items a script hands over: [(item, note)]."""
        out = []
        for l in src:
            for cmd in ("verbosegiveitem", "giveitem"):
                a = args(l, cmd)
                if a and a[0] not in ("ITEM_FROM_MEM", "USE_SCRIPT_VAR"):
                    qty = int(a[1]) if len(a) > 1 and a[1].isdigit() else 1
                    out.append((a[0], f"×{qty}" if qty > 1 else ""))
            a = args(l, "verbosegiveitemvar")  # Kurt's balls: as many as the apricorns you gave
            if a:
                out.append((a[0], ""))
        return out
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        for label, src in labelled(mp["file"]).items():
            for l in src:
                a = args(l, "itemball")
                if a:
                    found(a[0], c, "g", f"×{a[1]}" if len(a) > 1 and int(a[1]) > 1 else "")
                a = args(l, "hiddenitem")
                if a:
                    found(a[0], c, "h")
                a = args(l, "fruittree")
                if a:
                    found(fruit[fruit_c[a[0]] - 1], c, "b")
                a = args(l, "pokemart")
                if a and a[1] in mart_c:
                    for item in mart_items[mart_labels[mart_c[a[1]]]]:
                        found(item, c, "s", f"¥{ikey[item].get('pr', 0):,}")
            for item, note in script_gifts(src):
                found(item, c, "n", note)
    if unknown:
        print("items placed in maps but not in the item tables:", sorted(unknown))

    # ---------- the page's other constants ----------
    misc = consts("constants/misc_constants.asm", True)
    clock = lambda h, mm: f"{h % 12 or 12}:{mm} {'AM' if h % 24 < 12 else 'PM'}"
    span = lambda a, b: f"{clock(a, '00')} – {clock((b - 1) % 24, '59')}"
    DAYPARTS = [["Morning", span(misc["MORN_HOUR"], misc["DAY_HOUR"])], ["Day", span(misc["DAY_HOUR"], misc["NITE_HOUR"])],
                ["Night", span(misc["NITE_HOUR"], misc["MORN_HOUR"])]]

    ATLASDATA, ATLASIMGS = atlas(maps, landmark, lm_index, sub_of, rows, statics, ikey, name, species, fruit, fruit_c, ts, script_gifts)
    return {"DX": DX, "DATA": DATA, "ATLASDATA": ATLASDATA, "ATLASIMGS": ATLASIMGS, "MV": MV, "EDGES": EDGES, "SPR": SPR,
            "IM": IM, "PL": PL, "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
            "ITEMS": ITEMS, "ITCATS": ITCATS, "ITIMG": [], "DAYPARTS": DAYPARTS, "HACKNAME": "Crystal Legacy", "REGION": "",
            "KINDL": KINDL, "METHODS": METHODS, "CREDIT": CREDIT, "PACKDATE": PACKDATE, "PACKREV": PACKREV, "ROAM": ROAM}


# ---------- tilesets ----------

@functools.lru_cache(maxsize=None)
def tilesets():
    """What drawing a map needs, by TILESET_* constant: metatiles, collisions, tile pictures and palette maps."""
    ts_c = consts("constants/tileset_constants.asm")
    labels = [args(l, "tileset")[0] for l in labelled("data/tilesets.asm")["Tilesets"] if args(l, "tileset")]
    files = incbins("gfx/tilesets.asm")
    palmaps = incbins("gfx/tileset_palette_maps.asm")
    pal_bg = {k[7:]: v for k, v in ts_c.items() if k.startswith("PAL_BG_")}
    out = {"meta": {}, "coll": {}, "gfx": {}, "pal": {}}
    for t, v in ts_c.items():
        if not t.startswith("TILESET_") or v >= len(labels):
            continue
        lbl = labels[v]
        out["meta"][t] = open(os.path.join(SRC, files[lbl + "Meta"]), "rb").read()
        out["coll"][t] = [args(l, "tilecoll") for l in lines(files[lbl + "Coll"]) if args(l, "tilecoll")]
        out["gfx"][t] = files[lbl + "GFX"].replace(".2bpp.lz", ".png")
        # tilepal bank, 8 palettes: tile n's (bank, palette) in tile order (engine/tilesets/map_palettes.asm)
        out["pal"][t] = [(int(a[0]), pal_bg[x]) for a in (args(l, "tilepal") for l in lines(palmaps[lbl + "PalMap"])) if a for x in a[1:]]
    out["blk"] = {k[:-7]: v for k, v in incbins("data/maps/blocks.asm").items() if k.endswith("_Blocks")}
    return out


# ---------- the Atlas ----------

def atlas(maps, landmark, lm_index, sub_of, rows, statics, ikey, name, species, fruit, fruit_c, ts, script_gifts):
    """(ATLASDATA, ATLASIMGS) as pc_atlas.build makes them: every map drawn from its blocks, metatiles and tiles in the
    palettes LoadMapPals picks, the towns and routes placed on a Johto and a Kanto overview by their connections, pins."""
    events = import_romdocs.event_flags(SRC)  # the item finder: hidden items' event flags
    keep = [c for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]) if mp["camel"] in ts["blk"]]
    ids = {c: i for i, c in enumerate(keep)}

    # ---------- palettes, as LoadMapPals chooses them ----------
    tod_of = {"PALETTE_AUTO": 1, "PALETTE_DAY": 1, "PALETTE_NITE": 2, "PALETTE_MORN": 0, "PALETTE_DARK": 2}  # dark: after Flash
    bg = colours(lines("gfx/tilesets/bg_tiles.pal"))
    env_src = labelled("data/maps/environment_colors.asm")["EnvironmentColorsPointers"]
    env_ptr = [args(l, "dw")[0].lstrip(".") for l in env_src if args(l, "dw")]
    env_rows, cur = {}, None
    for l in env_src:
        m = re.match(r"^\.(\w+):", l)
        if m:
            cur = m.group(1)
            env_rows[cur] = []
        elif cur and args(l, "db"):
            env_rows[cur].append([num(x) for x in args(l, "db")])
    env_c = consts("constants/map_data_constants.asm")
    roof_pals = colours(lines("gfx/tilesets/roofs.pal"))
    # LoadSpecialMapPalette: these tilesets load 8 palettes of their own (cp TILESET_X / jr z, .x / call LoadX / ld hl, XPalette)
    tp = "\n".join(lines("engine/tilesets/tileset_palettes.asm"))
    tp_lbl = labelled("engine/tilesets/tileset_palettes.asm")
    special = {}
    for t, local in re.findall(r"cp (TILESET_\w+)\n\s*jr z, \.(\w+)", tp):
        load = re.compile(r"call (\w+)").search(tp, re.search(r"^\." + local + r":?$", tp, re.M).end()).group(1)
        src = re.search(r"ld hl, (\w+)", "\n".join(tp_lbl[load])).group(1)
        special[t] = colours(tp_lbl[src])
    mansion2 = colours(tp_lbl["MansionPalette2"])
    roof_tilesets = set(re.findall(r"cp (TILESET_\w+)\n\s*jr z, \.load_roof", "\n".join(lines("home/map.asm"))))
    roof_c = consts("data/maps/roofs.asm")
    group_roof = [args(l, "db")[0] for l in labelled("data/maps/roofs.asm")["MapGroupRoofs"] if args(l, "db")]
    roof_png = [re.search(r'"(.+)\.2bpp"', l).group(1) + ".png" for l in labelled("data/maps/roofs.asm")["Roofs"] if "INCBIN" in l]

    def palettes(c):
        """The map's 8 background palettes by day (or its fixed time of day)."""
        mp = maps[c]
        tod = tod_of[mp["tod"]]
        if mp["tileset"] in special and not (mp["tileset"] == "TILESET_ICE_PATH" and mp["env"] == "INDOOR"):  # Hall of Fame
            cols = special[mp["tileset"]]
            pals = [cols[i * 4:i * 4 + 4] for i in range(8)]
            if mp["tileset"] == "TILESET_MANSION":  # LoadMansionPalette: then yellow, water and roof from elsewhere
                pals[4], pals[3], pals[6] = mansion2[:4], cols[24:28], cols[32:36]
        else:
            idx = env_rows[env_ptr[env_c[mp["env"]]]][tod]
            pals = [bg[i * 4:i * 4 + 4] for i in idx]
        if mp["env"] in ("TOWN", "ROUTE"):  # the map group's roof colours: morning and day, or night
            g = mp["group"] * 4 + (2 if tod == 2 else 0)
            pals[6] = [pals[6][0]] + roof_pals[g:g + 2] + [pals[6][3]]
        return pals

    @functools.lru_cache(maxsize=None)
    def tiles(path):
        w, h, px = shades(path)
        return [[px[ty * 8 + y][tx * 8:tx * 8 + 8] for y in range(8)] for ty in range(h // 8) for tx in range(w // 8)]

    def render(c):
        """RGB bytes (w*32 x h*32) of a map. LoadTilesetGFX: tiles $00-$7e in VRAM bank 0, $80-$ff in bank 1; the
        palette map gives each tile id its bank and palette; a roofed tileset swaps the group's roof in at $0a."""
        mp = maps[c]
        w, h, t = mp["w"], mp["h"], mp["tileset"]
        meta, gfx, palmap, pals = ts["meta"][t], tiles(ts["gfx"][t]), ts["pal"][t], palettes(c)
        r = group_roof[mp["group"]] if mp["group"] < len(group_roof) else "-1"
        roof = tiles(roof_png[roof_c[r]]) if t in roof_tilesets and r in roof_c else None
        blocks = open(os.path.join(SRC, ts["blk"][mp["camel"]]), "rb").read().ljust(w * h, b"\0")
        blank = [[3] * 8] * 8
        tile_cache, block_cache = {}, {}

        def tile(n):
            if n not in tile_cache:
                bank, p = palmap[n] if n < len(palmap) else (0, 0)
                if bank == 0 and roof and 0x0a <= n < 0x0a + len(roof):
                    src = roof[n - 0x0a]
                else:
                    src = gfx[n] if n < len(gfx) and (bank == 0) == (n < 0x80) else blank
                tile_cache[n] = [b"".join(pals[p][3 - v] for v in row) for row in src]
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
        lm = maps[c]["lm"]
        return landmark[lm] + (" · " + sub_of(c, lm) if sub_of(c, lm) else "")

    # connections (data/maps/attributes.asm): direction, target, offset in blocks along the edge
    conns, cur = {}, None
    for l in lines("data/maps/attributes.asm"):
        a = args(l, "map_attributes")
        if a and len(a) == 4:
            cur = a[1]
            conns[cur] = []
        a = args(l, "connection")
        if a and cur and len(a) in (4, 5):
            conns[cur].append((a[0], a[2], num(a[3]) - (num(a[4]) if len(a) == 5 else 0)))  # 5: the legacy form, \4 - \5

    # trainers: parties by class and id; portraits per class, in the class's palette
    classes, ids_of, cls = {}, {}, None
    for l in lines("constants/trainer_constants.asm"):
        a = args(l, "trainerclass")
        if a:
            cls = a[0]
            classes[cls], n = len(classes), 1
        elif cls and args(l, "const"):
            ids_of[(cls, args(l, "const")[0])] = n
            n += 1
    class_names = [Y.proper(s) for s in li("data/trainers/class_names.asm", "TrainerClassNames")]
    groups = table("data/trainers/party_pointers.asm", "TrainerGroups", "dba")
    party_src = labelled("data/trainers/parties.asm")
    tr_pics = table("data/trainers/pic_pointers.asm", "TrainerPicPointers", "dba_pic")
    pic_file = incbins("gfx/pics.asm")
    tr_pals = pic_palettes("data/trainers/palettes.asm")
    trainers, portraits, portrait_of, trainer_of = [], [], {}, {}

    @functools.lru_cache(maxsize=None)
    def parties(cls):
        out = []
        for l in party_src[groups[classes[cls] - 1]]:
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
                path = re.sub(r"\.2bpp\.lz$", ".png", pic_file.get(tr_pics[i], "")) if i < len(tr_pics) else ""
                portrait_of[cls] = None
                if path and os.path.isfile(os.path.join(SRC, path)):
                    light, dark = tr_pals[classes[cls]]
                    portraits.append(base64.b64encode(P.png(shades(path)[2], light, dark)).decode())
                    portrait_of[cls] = len(portraits) - 1
            trainers.append({"mons": ps[n - 1]["mons"], "pic": portrait_of[cls]})
            trainer_of[(cls, n)] = len(trainers) - 1
        return f"{class_names[classes[cls] - 1]} {ps[n - 1]['name']}".strip(), trainer_of[(cls, n)]

    at = lambda x, y: (int(x) * STEP + STEP // 2, int(y) * STEP + STEP // 2)
    warps = {c: [(int(a[0]), int(a[1]), a[2], int(a[3])) for a in (args(l, "warp_event") for l in lines(maps[c]["file"])) if a and len(a) == 4]
             for c in keep}
    pin_count, out_maps = {}, []
    for c in keep:
        src, body, pins = lines(maps[c]["file"]), labelled(maps[c]["file"]), []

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
            a = args(l, "bg_event")
            if a and len(a) == 4 and a[2] == "BGEVENT_ITEM" and a[3] in body:
                h = next((args(x, "hiddenitem") for x in body[a[3]] if args(x, "hiddenitem")), None)
                if h:
                    item_pin(a[0], a[1], h[0], "h", flag=events.get(h[1]) if len(h) > 1 else None)
            a = args(l, "object_event")
            if not a or len(a) != 13 or a[11] not in body:
                continue
            x, y, kind, script = a[0], a[1], a[9], body[a[11]]
            if kind == "OBJECTTYPE_ITEMBALL":
                b = next((args(s, "itemball") for s in script if args(s, "itemball")), None)
                if b:
                    item_pin(x, y, b[0], "g", f"×{b[1]}" if len(b) > 1 and int(b[1]) > 1 else "")
            elif kind == "OBJECTTYPE_TRAINER":
                t = next((args(s, "trainer") for s in script if args(s, "trainer")), None)
                nm, tr = trainer(t[0], t[1]) if t else (None, None)
                if nm:
                    pins.append(["trainer", *at(x, y), nm, [], "Trainer battle", tr])
            elif kind == "OBJECTTYPE_SCRIPT":
                f = next((args(s, "fruittree") for s in script if args(s, "fruittree")), None)
                if f:
                    item_pin(x, y, fruit[fruit_c[f[0]] - 1], "b")
                for item, note in script_gifts(script):
                    item_pin(x, y, item, "n", note)
                fights = list(dict.fromkeys(tuple(args(s, "loadtrainer")) for s in script if args(s, "loadtrainer")))
                if fights:  # the first team written: a leader's first battle (then a rematch), the rival's first starter case
                    nm, tr = trainer(*fights[0])
                    if nm:
                        pins.append(["trainer", *at(x, y), nm, [], "Trainer battle" + (f" · first of {len(fights)} teams" if len(fights) > 1 else ""), tr])
                for mc, label, sp, lvl, note in statics:
                    if mc == c and label == a[11]:
                        pins.append(["pokemon", *at(x, y), name[sp], [], f"{note} · Lv. {lvl}"])
        for p in pins:
            pin_count[p[0]] = pin_count.get(p[0], 0) + 1
        mp = maps[c]
        room = sub_of(c, mp["lm"])
        m = {"id": ids[c], "key": c, "rom": [mp["group"], mp["num"]], "name": landmark[mp["lm"]], "w": mp["w"] * BLOCK, "h": mp["h"] * BLOCK, "crop": [0, 0], "part": 0,
             "links": [[DIRS[d], title(t), [ids[t]]] for d, t, _ in conns.get(c, []) if t in ids],
             "wl": 1 if c in rows else 0, "pins": pins, "im": ids[c]}
        if room:
            m["roomLabel"] = room
        out_maps.append(m)
    for m in out_maps:
        if m["wl"] and sum(1 for x in out_maps if x["name"] == m["name"] and x["wl"]) > 1:
            m["ws"] = list(dict.fromkeys(r["sub"] for r in rows[m["key"]]))

    # ---------- the overviews: towns and routes placed by their connections, Johto and Kanto by landmark ----------
    # a town or route with no connection (National Park and its contest copy, the ports, Battle Tower) is reached by its warps
    outdoor = [c for c in keep if maps[c]["env"] in ("TOWN", "ROUTE") and any(t in ids for _, t, _ in conns.get(c, []))]
    kanto_from = consts("constants/landmark_constants.asm", True)["KANTO_LANDMARK"]
    region = {c: "Johto" if lm_index[maps[c]["lm"]] < kanto_from else "Kanto" for c in keep}
    pos, comps = {}, []
    edges = {c: [] for c in outdoor}
    for c in outdoor:
        cw, ch = maps[c]["w"], maps[c]["h"]
        for d, t, off in conns.get(c, []):
            if t not in edges:
                continue
            tw, th = maps[t]["w"], maps[t]["h"]
            dx, dy = {"north": (off, -th), "south": (off, ch), "west": (-tw, off), "east": (cw, off)}[d]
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
        x0, y0 = min(pos[c][0] for c in comp), min(pos[c][1] for c in comp)
        shift = (placed_box[r][0] - x0, placed_box[r][3] + 8 - y0) if r in placed_box else (-x0, -y0)  # an island: below
        for c in comp:
            pos[c] = (pos[c][0] + shift[0], pos[c][1] + shift[1])
        for rr in set(region[c] for c in comp):
            part = [c for c in comp if region[c] == rr]
            xs = [pos[c][0] for c in part] + [pos[c][0] + maps[c]["w"] for c in part]
            ys = [pos[c][1] for c in part] + [pos[c][1] + maps[c]["h"] for c in part]
            old = placed_box.get(rr, [min(xs), min(ys), max(xs), max(ys)])
            placed_box[rr] = [min(old[0], min(xs)), min(old[1], min(ys)), max(old[2], max(xs)), max(old[3], max(ys))]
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
            w, h, rgb = render(c)
            open(os.path.join(tmp, f"{ids[c]:04d}.ppm"), "wb").write(b"P6 %d %d 255\n" % (w, h) + rgb)
        subprocess.run(["magick", "mogrify", "-format", "webp", "-define", "webp:lossless=true", "-define", "webp:method=6",
                        os.path.join(tmp, "*.ppm")], check=True)
        for c in keep:
            imgs.append(base64.b64encode(open(os.path.join(tmp, f"{ids[c]:04d}.webp"), "rb").read()).decode())
    print(f"atlas: {len(out_maps)} maps ({sum(1 for m in out_maps if 'world' in m)} on overviews: "
          f"{', '.join(sorted({m['region'] for m in out_maps if 'region' in m}))}), pins {pin_count}, {len(trainers)} trainers, "
          f"{len(portraits)} portraits, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures")
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": other}, imgs


def check(c):
    """Self-check against facts read by hand from the V1.3.1 source (the first three also found in the V1.3.1 ROM)."""
    chiko = next(e for e in c["DX"] if e["k"] == "chikorita")
    # data/pokemon/base_stats/chikorita.asm: 45 49 65 45 49 65 (hp atk def spd sat sdf), Grass, catch 45, exp 64, 5 egg cycles
    assert chiko["no"] == 152 and chiko["t"] == ["grass"] and chiko["s"] == [45, 49, 65, 49, 65, 45], chiko["s"]
    assert chiko["ca"] == 45 and chiko["ex"] == 64 and chiko["cy"] == 5 and chiko["g"] == {"f": 12.5} and chiko["eg"] == ["Monster", "Grass"]
    assert chiko["cat"] == "Leaf" and (chiko["h"], chiko["w"]) == (9, 64)  # 2'11", 14.0 lb
    assert {"a": "chikorita", "b": "bayleef", "t": "Lv. 16", "mg": 0} in c["EDGES"]
    assert len(c["DX"]) == 251 and [e["no"] for e in c["DX"]] == list(range(1, 252))
    cut = next(m for m in c["MV"].values() if m["n"] == "Cut")
    assert cut["t"] == "bug" and cut["p"] == "55" and cut["a"] == "95" and cut["k"] == "p"  # this hack makes Cut Bug type
    assert next(m for m in c["MV"].values() if m["n"] == "Shadow Ball")["k"] == "s"  # Ghost: special
    assert next(m for m in c["MV"].values() if m["n"] == "Bite")["k"] == "p"  # Dark: physical
    tm01 = next(i for i in c["ITEMS"] if i["k"] == "tm01")
    assert tm01["n"] == "TM01 Dynamicpunch" and c["MV"][tm01["mv"]]["n"] == "Dynamicpunch" and tm01["c"] == 3, tm01
    r29 = next(a for a in c["DATA"] if a["name"] == "Route 29")
    walk = next(r for r in r29["rows"] if r["m"] == "Walk")
    # johto_grass.asm ROUTE_29 morning: Pidgey 2, Sentret 2, Pidgey 3, Sentret 3, Rattata 2, Hoppip 3, Hoppip 3 by 30 30 20 10 5 4 1
    assert walk["g"][0] == [["Morning", "Day"], [["Pidgey", 50, "L2-3"], ["Sentret", 40, "L2-3"], ["Rattata", 5, "L2"], ["Hoppip", 5, "L3"]]], walk
    assert {p for labels, _ in walk["g"] for p in labels} == {"Morning", "Day", "Night"}
    for a in c["DATA"]:
        for r in a["rows"]:
            for t in ([t for _, t in r["g"]] if "g" in r else [r["d"]]):
                for tt in ([t] if isinstance(t, list) else [x for _, x in t["fish"]]):
                    if r["m"] != "Static":
                        assert abs(sum(e[1] for e in tt) - 100) < 0.6, (a["name"], r, tt)
    potion = next(i for i in c["ITEMS"] if i["k"] == "potion")
    assert ["Route 29", c["DATA"].index(r29), "g", ""] in potion["loc"] and potion["pr"] == 200  # maps/Route29.asm Route29Potion
    atlas = {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}
    nbt, r29m = atlas[("New Bark Town", None)], atlas[("Route 29", None)]
    assert nbt["region"] == r29m["region"] == "Johto" and (nbt["w"], nbt["h"]) == (10 * 32, 9 * 32)  # NEW_BARK_TOWN is 10 x 9 blocks
    assert r29m["world"][0] + r29m["w"] == nbt["world"][0] and r29m["world"][1] == nbt["world"][1]  # connection west, offset 0
    assert ["item", 48 * 16 + 8, 2 * 16 + 8, "potion", [], "g", ""] in r29m["pins"]  # object_event 48, 2 ... Route29Potion
    assert atlas[("Pallet Town", None)]["region"] == "Kanto"
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert all(any(a["name"] == m["name"] for a in c["DATA"]) for m in atlas.values() if m["wl"])
    assert len(c["ATLASIMGS"]) == len(atlas) and len(c["PL"]) == 251


def main():
    c = build()
    check(c)
    import_romdocs.import_guide(SLUG, {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    rows = sum(len(a["rows"]) for a in c["DATA"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {rows} encounter tables, {len(c['ITEMS'])} items "
          f"({locs} with places), {len(c['SPR'])} sprite sets, {len(c['MV'])} moves, {len(c['EDGES'])} evolutions")


if __name__ == "__main__":
    main()
