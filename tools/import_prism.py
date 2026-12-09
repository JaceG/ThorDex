#!/usr/bin/env python3
"""Builds the Pokémon Prism guide pack from the game's own source code (github.com/ricccec/pokeprism).

  git clone -q https://github.com/ricccec/pokeprism.git data-src/pokeprism   # once: v0.95.0254, commit aafe54a
  make -C data-src/pokeprism nodebug   # RGBDS 0.6.1: makes the .2bpp / .bin / .pal / dimensions files read here
  python3 tools/import_prism.py        # writes data-src/packs/prism/
  python3 -I tools/make_pack.py data-src/packs/prism data-src/packs-out

Like tools/import_cl.py (whose readers it uses): it reads the pokecrystal-based assembly (base stats, learnsets, wild
tables, map scripts, marts, pictures, tilesets...) and builds the constants a ROMDocs guide page holds, then hands them
to import_romdocs.import_guide. Prism keeps Gen 2's engine but adds abilities, a physical / special split per move,
new types (Gas, Sound, Tri, Prism...), new evolution methods and six regions. Its tilesets carry a GBC attribute byte
per tile (palette, VRAM bank, flips), as Polished Crystal's do. Maps are drawn by day; a dark cave as after Flash.
"""
import base64, functools, os, re, subprocess, tempfile

import import_cl as C  # its readers (lines, num, labelled, incbins, say, colours...) read C.SRC: set below
import import_pc as P  # png, args, code, join
import import_romdocs
import import_yl as Y  # quoted

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data-src", "pokeprism")
C.SRC = SRC  # before any of import_cl's (cached) readers runs
SLUG = "prism"
CREDIT = ("Pokédex, encounters, items, maps and sprites read from Pokémon Prism's source code "
          "(github.com/ricccec/pokeprism, v0.95.0254), the game by Koolboyman and RainbowDevs.")
PACKDATE = "2023-08-24"  # v0.95.0254's build date: the default date its clock screen offers (CalendarTimeSet)
PACKREV = 0  # +1 whenever this script's output changes, so installed copies update
ITCATS = ["Items", "Key Items", "Poké Balls", "TMs & HMs"]  # the pockets: ITEM, KEY_ITEM, BALL, TM_HM
KINDL = {"g": "Ground item", "h": "Hidden item", "n": "NPC gift", "s": "Shop", "b": "Fruit tree"}
METHODS = ["Walk", "Surf", "Fish", "Headbutt", "Rock Smash", "Static"]
KIND = {"TOWN": "city", "ROUTE": "land", "CAVE": "cave", "DUNGEON": "cave", "INDOOR": "city", "GATE": "land", "PERM_5": "land"}
REGIONS = ["Naljo", "Rijon", "Johto", "Kanto", "Sevii", "Tunod", "Mystery Zone"]  # RegionCheck's order
BLOCK, STEP = 32, 16
DIRS = {"north": "North", "south": "South", "west": "West", "east": "East"}
TOD = {"PALETTE_AUTO": 1, "PALETTE_DAY": 1, "PALETTE_NITE": 2, "PALETTE_MORN": 0, "PALETTE_DARK": 2}  # dark: after Flash

args, code = P.args, P.code
lines, num, labelled, incbins, say = C.lines, C.num, C.labelled, C.incbins, C.say


# ---------- reading the source ----------

@functools.lru_cache(maxsize=None)
def consts(rel, first=0):
    """{NAME: n} of a file's const lists as RGBDS counts them: const_def and `const_value = n` restart the count, const
    adds one (`const skip` names nothing), shift_const is a bit; `X EQU <number>` too. first: const_value as the file
    starts (constants.asm INCLUDEs some after `const_def` + `const NO_X`, so they start at 1)."""
    out, n = {}, first
    for l in lines(rel):
        c = code(l)
        m = re.fullmatch(r"const_value\s*=\s*(.+)", c)
        if c == "const_def":
            n = 0
        elif m:
            n = num(m.group(1), out, n)
        elif re.match(r"(shift_)?const\s", c):
            w = c.split()[1]
            if w != "skip":
                out[w] = 1 << n if c.startswith("shift") else n
            n += 1
        else:
            m = re.fullmatch(r"(\w+)\s+EQU\s+(.+)", c)
            if m:
                try:
                    out[m.group(1)] = num(m.group(2), out, n)
                except (ValueError, SyntaxError, TypeError, NameError):  # a string, or a name from another file
                    pass
    return out


def names(rel):
    """The `add_name "..."` strings of a file, as plain text."""
    return [P.gb(s) for s in re.findall(r'^\s*add_name\s+"([^"]*)"', "\n".join(lines(rel)), re.M)]


def dws(rel):
    """The `dw X` lines of a file that starts with its pointer table (move_descriptions.asm: its label is a comment)."""
    out = []
    for l in lines(rel):
        if re.match(r"^\w+:", l) and out:
            break
        if args(l, "dw"):
            out.append(args(l, "dw")[0])
    return out


@functools.lru_cache(maxsize=None)
def included(rel):
    """{label: [lines under it]} of a file and every file it INCLUDEs (an asm file that only INCLUDEs others)."""
    out = {}
    for l in lines(rel):
        m = re.match(r'\s*INCLUDE "(.+\.asm)"', l)
        if m and os.path.isfile(os.path.join(SRC, m.group(1))):
            out.update(labelled(m.group(1)))
    return out


def flat(rel):
    """[(label or None, line)] of a file and the files it INCLUDEs, in order: data that runs on past its next label
    (TangelaEvosAttacks falls through to Tangrowth's)."""
    out = []
    for l in lines(rel):
        m = re.match(r'\s*INCLUDE "(.+\.asm)"', l)
        if m:
            out += flat(m.group(1))
            continue
        m = re.match(r"^(\w+):{1,2}(.*)", l)
        out.append((m.group(1), m.group(2)) if m else (None, l))
    return out


def tiles2bpp(rel, columns=None):
    """8x8 tiles of a .2bpp file, each 8 rows of colour indices 0 (white) - 3 (black). columns: a pic's width in tiles,
    which the game stores column by column: then the picture's rows instead."""
    d = open(os.path.join(SRC, rel), "rb").read()
    tiles = [[[((d[i + 2 * y + 1] >> (7 - x) & 1) << 1) | (d[i + 2 * y] >> (7 - x) & 1) for x in range(8)] for y in range(8)]
             for i in range(0, len(d) - 15, 16)]
    if columns is None:
        return tiles
    w = columns
    return [[tiles[tx * w + ty][y][x] for tx in range(w) for x in range(8)] for ty in range(w) for y in range(8)]


def pal_lines(src):
    """Every colour of `RGB` lines and of the .pal files lines INCLUDE (after a label too), as 8-bit RGB bytes."""
    out = []
    for l in src:
        m = re.search(r'INCLUDE "(.+\.pal)"', l)
        out += C.colours(lines(m.group(1))) if m else C.colours([l])
    return out


def pic(rows, light, dark):
    """A picture's colour-index rows as a base64 PNG in its palette (P.png takes shades: 3 white - 0 black)."""
    return base64.b64encode(P.png([[3 - v for v in r] for r in rows], light, dark)).decode()


# ---------- the game's tables ----------

def build():
    """Every constant import_guide reads, as a dict."""
    pk = consts("constants/pokemon_constants.asm", 1)
    order = [code(l).split()[1] for l in lines("constants/pokemon_constants.asm") if code(l).startswith("const ")]
    species = {s: pk[s] for s in order if s != "EGG" and pk[s] <= pk["NUM_POKEMON"]}  # EGG sits before LIBABEEL
    pnames = [P.gb(s) for s in re.findall(r'db "([^"]*)"', "\n".join(lines("data/pokemon_names.asm")))]
    name = {s: pnames[v - 1] for s, v in species.items()}
    assert len(species) == 253 and name["LIBABEEL"] == "Libabeel" and name["HO_OH"] == "Ho-Oh", (len(species), name["LIBABEEL"])
    data_c = consts("constants/pokemon_data_constants.asm")

    # types: TypeNames (engine/print_types.asm) by type constant; NORMAL is the 0 before the INCLUDE
    type_c = dict(consts("constants/type_constants.asm", 1), NORMAL=0)
    tsrc = labelled("engine/print_types.asm")["TypeNames"]
    tstr = {m.group(1): m.group(2) for m in (re.match(r'^\.(\w+):\s*db "([^"@]*)', l) for l in tsrc) if m}
    tptr = [args(l, "dw")[0].lstrip(".") for l in tsrc if args(l, "dw")]
    type_name = {t: tstr[tptr[v]].lower() for t, v in type_c.items() if 0 <= v < len(tptr)}
    # Sweet Kiss and Moonlight are written with FAIRY, the egg group (6): the game reads type 6, Bird
    type_name.update({t: tstr[tptr[v]].lower() for t, v in data_c.items() if t not in type_name and 0 <= v < len(tptr)})

    # moves: "m<N>", N its place in the move table; a category of its own each (PHYSICAL, SPECIAL, STATUS)
    move_rows = [args(l, "move") for l in lines("battle/moves/moves.asm") if args(l, "move") and len(args(l, "move")) == 8]
    move_names = names("battle/moves/move_names.asm")
    md = labelled("battle/moves/move_descriptions.asm")
    move_desc = [say(Y.quoted(md[d])) for d in dws("battle/moves/move_descriptions.asm")]
    move_c = consts("constants/move_constants.asm", 1)
    assert len(move_rows) == move_c["NUM_ATTACKS"] <= len(move_names) and len(move_desc) >= len(move_rows), (len(move_rows), len(move_names), len(move_desc))
    mkey = {c: f"m{v - 1}" for c, v in move_c.items() if 0 < v <= len(move_rows) and not c.startswith("NUM_")}
    mname = {c: move_names[v - 1] for c, v in move_c.items() if 0 < v <= len(move_rows)}
    MV = {}
    for i, (_, _, power, mtype, cat, acc, pp, chance) in enumerate(move_rows):
        pw, ac = num(power), num(acc)  # accuracy and chance are percentages (BattleRandomPercentage)
        MV[f"m{i}"] = {"n": move_names[i], "t": type_name[mtype], "k": {"PHYSICAL": "p", "SPECIAL": "s"}.get(cat, "o"),
                       "p": "—" if pw <= 1 else str(pw), "a": str(ac) if ac else "—", "pp": num(pp), "d": move_desc[i],
                       "x": f"{num(chance)}% chance of the extra effect." if num(chance) else ""}

    # TMs and HMs: add_tm / add_hm make TM_X / HM_X numbers of their own (the TM pocket isn't items), no tutors
    tm_order = re.findall(r"^\s*add_(tm|hm)\s+(\w+)", "\n".join(lines("constants/item_constants.asm")), re.M)
    tmnum = {mv: (kind, sum(1 for k, _ in tm_order[:j + 1] if k == kind)) for j, (kind, mv) in enumerate(tm_order)}
    tm_label = lambda mv: tmnum[mv][0].upper() + f"{tmnum[mv][1]:02d}"
    tm_moves = [args(l, "db")[0] for l in labelled("data/tmmoves.asm")["TMHMMoves"] if args(l, "db")]
    tm_move = {mv: tm_moves[j] for j, (_, mv) in enumerate(tm_order)}  # the move it teaches (TMHMMoves: PSYCHIC_M)

    # items: the const list after NO_ITEM (constants.asm), up to the first restart
    item_c, n = {}, 1
    for l in lines("constants/item_constants.asm"):
        c = code(l)
        if c.startswith("const_value") or c == "const_def":
            break
        if c.startswith("const "):
            item_c[c.split()[1]] = n
            n += 1
    item_names = names("items/item_names.asm")
    item_name = {c: item_names[v - 1] for c, v in item_c.items() if v <= len(item_names)}

    # abilities: two per species, neither hidden; names and descriptions by ABILITY_* (ABILITY_NONE is 0)
    abil_c = consts("constants/ability_constants.asm")
    abil_names = names("battle/ability_names.asm")
    ad = labelled("battle/ability_descriptions.asm")
    abil_desc = [say(Y.quoted(ad[d])) for d in C.table("battle/ability_descriptions.asm", "AbilityDescriptions")]

    # ---------- Pokédex ----------
    egg_word = {m.group(1): m.group(2) for m in (re.match(r'\s*const (\w+)\s*;.*\("(.+)"\)', l) for l in lines("constants/pokemon_data_constants.asm")) if m}
    growth = {c: c.replace("_", " ").title() for c in ("MEDIUM_FAST", "SLIGHTLY_FAST", "SLIGHTLY_SLOW", "MEDIUM_SLOW", "FAST", "SLOW", "ERRATIC", "FLUCTUATING")}
    evo_ptr = C.table("data/evos_attacks_pointers.asm", "EvosAttacksPointers")
    evo_flat = flat("data/evos_attacks.asm")
    evo_at = {lb: i for i, (lb, _) in enumerate(evo_flat) if lb}
    egg_ptr = C.table("data/egg_move_pointers.asm", "EggMovePointers")
    egg_body = labelled("data/egg_moves.asm")
    dex_ptr = C.table("data/pokedex/entry_pointers.asm", "PokedexDataPointerTable")
    dex_file = {k: v for i in range(1, 5) for k, v in incbins(f"data/pokedex/entries_{i}.asm").items()}
    dex_order = [args(l, "db")[0] for l in labelled("data/pokedex/dex_order.asm")["NaljoPokedexOrder"] if args(l, "db")]
    base_files = [re.search(r'"(.*)"', l).group(1) for l in lines("data/base_stats.asm") if l.startswith("INCLUDE")]
    tmhm_rows = [args(l, "tmhm") or [] for l in lines("data/tmhmlearnsets.asm") if re.match(r"\s*tmhm\b", l)]

    # pictures: the first frame of front.2bpp (dimensions.asm: its width in tiles) and back.2bpp (6x6), by column
    pic_ptr = [args(l, "dba")[0] for l in lines("gfx/pics/pic_pointers.asm") if args(l, "dba")]
    pic_file = incbins("gfx/pics.asm")
    pal = pal_lines(lines("gfx/pics/palette_pointers.asm"))
    mon_pals = [pal[j:j + 2] for j in range(4, len(pal), 2)]  # 4: the 000 filler and its shiny

    DX, EDGES, SPR, IM, PL = [], [], {}, [], []
    for sp, i in sorted(species.items(), key=lambda x: x[1]):
        f = base_files[i - 1]
        db = [args(l, "db") for l in lines(f) if args(l, "db")]
        assert db[0] == [sp] and len(db) == 14, (f, db)
        hp, atk, df, spe, sat, sdf = (int(x) for x in db[1])
        held, gender, hatch, abil = (db[5][0], db[6][0]), int(db[7][0]), int(db[9][0]), db[11]
        eggs = next(args(l, "dn") for l in lines(f) if args(l, "dn") and "dimensions" not in l)
        dex = lines(dex_file[dex_ptr[i - 1]])
        cat, *body = Y.quoted(dex)  # ctxt "Seed" ; species name / done / dw height, weight / two pages of text
        h, w = (int(x) for x in next(args(l, "dw") for l in dex if args(l, "dw")))  # already metric: dm, hg
        # learnsets and evolutions: `db 0` ends the evolutions (an EVOLVE_MAPGROUP's map list ends with -1), then
        # the level-up moves; read on through labels, as the game does
        evo, lv, on, j = [], [], "evo", evo_at[evo_ptr[i - 1]]
        while on != "end":
            l = evo_flat[j][1]
            j += 1
            a = args(l, "db")
            if args(l, "map") and evo:
                evo[-1].append([m for m in args(l, "map") if m])  # Magneton's list ends in a comma
            if not a:
                continue
            if a == ["0"]:
                on = "lv" if on == "evo" else "end"
            elif on == "evo" and a[0] == "-1":
                evo[-1].append(a[1])
            elif on == "evo":
                evo.append(a)
            else:
                lv.append([int(a[0]), mkey[a[1]]])
        eggm = []
        for l in egg_body.get(egg_ptr[i - 1], []):
            a = args(l, "db")
            if a == ["$ff"]:
                break
            if a:
                eggm.append(mkey[a[0]])
        tms = [m for m in tmhm_rows[i - 1] if m in tmnum]
        ab = []
        for x in abil:
            if abil_c[x] and abil_names[abil_c[x] - 1] not in [y[0] for y in ab]:
                ab.append([abil_names[abil_c[x] - 1], abil_desc[abil_c[x]], 0])
        e = {"k": sp.lower(), "n": name[sp], "no": dex_order.index(sp) + 1, "rn": 0, "mg": 0, "tg": "",
             "s": [hp, atk, df, sat, sdf, spe], "ev": [0] * 6, "t": list(dict.fromkeys(type_name[x] for x in db[2])), "ab": ab,
             # GetGender: female when the Attack and Speed DVs (0-255) are at or under the ratio
             "g": {"none": True} if gender == 255 else {"f": 0 if gender == 0 else 100 if gender == 254 else round((gender + 1) * 100 / 256, 1)},
             "eg": list(dict.fromkeys(egg_word[x] for x in eggs)), "cy": hatch, "fr": data_c["BASE_HAPPINESS"],
             "ex": num(db[4][0]), "ca": num(db[3][0]), "gr": growth[db[13][0]], "cat": P.gb(cat), "h": h, "w": w,
             "tx": say(body), "lv": lv,
             "tm": [[tm_label(m), mkey[tm_move[m]]] for m in sorted(tms, key=lambda m: (tmnum[m][0] == "hm", tmnum[m][1]))],
             "tu": [], "eggm": eggm}
        if isinstance(e["g"].get("f"), float) and e["g"]["f"].is_integer():
            e["g"]["f"] = int(e["g"]["f"])
        # battle/engine/core/load_enemy_mon.asm: an item 25% of the time ($40 / 256), item 2 when a percentage roll is under 8
        hi = {}
        for item, pct in zip(held, (25 * 0.92, 25 * 0.08)):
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
                "EVOLVE_ITEM_MALE": lambda: f"Use {item_name[p[0]]} (male)",
                "EVOLVE_ITEM_FEMALE": lambda: f"Use {item_name[p[0]]} (female)",
                # .trade: a link trade, or a Trade Stone used on it; either way holding the item when there is one
                "EVOLVE_TRADE": lambda: "Trade, or use a Trade Stone" if p[0] == "$ff" else
                f"Trade holding {item_name[p[0]]}, or use a Trade Stone while it holds one",
                "EVOLVE_HAPPINESS": lambda: f"Level up with high friendship ({data_c['HAPPINESS_TO_EVOLVE']}+)"
                + {"TR_MORNDAY": " by morning or day", "TR_NITE": " at night"}.get(p[0], ""),
                "EVOLVE_STAT": lambda: f"Lv. {p[0]} with Attack " + {"ATK_GT_DEF": "higher than", "ATK_LT_DEF": "lower than", "ATK_EQ_DEF": "equal to"}[p[1]] + " Defense",
                "EVOLVE_HOLD_NIGHT": lambda: f"Level up at night holding {item_name[p[0]]}",
                "EVOLVE_MOVE": lambda: f"Level up knowing {mname[p[0]]}",
                # .sylveon: the five stat experience totals add up to $8000 or more, and it knows a Fairy-type move
                "EVOLVE_SYLVEON": lambda: f"Level up knowing a Fairy-type move, with {data_c['SYLVEON_NEEDED_STATEXP']:,} stat experience or more (all stats together)",
                "EVOLVE_MAPGROUP": lambda: "Level up in " + " / ".join(dict.fromkeys(MAPS_NAMED[m] for m in p[0])),
            }[how]()
            EDGES.append({"a": e["k"], "b": p[-1].lower(), "t": text, "mg": 0})

        # sprites: the first frame of the front picture, the back picture, then the palettes (light, dark)
        front = pic_file[pic_ptr[2 * i - 2]].replace(".lz", "")
        back = pic_file[pic_ptr[2 * i - 1]].replace(".lz", "")
        fw = int(next(args(l, "dn") for l in lines(os.path.dirname(front) + "/dimensions.asm") if args(l, "dn"))[0])
        (light, dark), (slight, sdark) = mon_pals[2 * i - 2], mon_pals[2 * i - 1]
        SPR[e["k"]] = [len(IM), len(IM) + 1, len(PL)]
        IM += [pic(tiles2bpp(front, fw)[:fw * 8], light, dark), pic(tiles2bpp(back, 6), light, dark)]
        PL.append((b"\xff\xff\xff" + light + dark + b"\0\0\0").hex() + "|" + (b"\xff\xff\xff" + slight + sdark + b"\0\0\0").hex())
    DX.sort(key=lambda e: e["no"])

    # ---------- maps ----------
    maps = MAPS
    landmark, lm_index, region_of, sub_of = LANDMARKS["name"], LANDMARKS["index"], LANDMARKS["region"], LANDMARKS["sub_of"]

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

    # engine/wildmons.asm ChooseWildEncounter: a 0-99 roll picks the first slot whose `prob` bracket is at or above it;
    # surfing adds 0-4 levels (35 / 30 / 20 / 10 / 5%). The game reads only its region's file (RegionCheck by
    # landmark), so a table filed under another region never shows.
    cw = labelled("engine/wildmons.asm")["ChooseWildEncounter"]

    def probs(label):
        i = next(j for j, l in enumerate(cw) if l.strip().startswith("." + label))
        out = []
        for l in cw[i + 1:]:
            if args(l, "prob"):
                out.append(int(args(l, "prob")[0]))
            elif out:
                break
        return out
    grass_slots, water_slots = probs("GrassMonTable"), probs("WaterMonTable")
    assert sum(grass_slots) == sum(water_slots) == 100 and len(grass_slots) == 7 and len(water_slots) == 3
    dropped = []
    for r, region in enumerate(REGIONS):
        stem = region.split()[0].lower()
        for water in (False, True):
            cur, mons = None, {}
            for l in lines(f"data/wild/{stem}_{'water' if water else 'grass'}.asm"):
                if args(l, "wildmap"):
                    cur = args(l, "wildmap")[0]
                    mons[cur] = []
                elif cur and args(l, "db") and len(args(l, "db")) == 2 and args(l, "db")[1] in species:
                    mons[cur].append((args(l, "db")[1], int(args(l, "db")[0])))
            for c, ms in mons.items():
                slots = water_slots if water else grass_slots
                assert len(ms) == len(slots) * (1 if water else 3), (stem, c, len(ms))
                if c not in maps or region_of(c) != r:
                    dropped.append(f"{c} ({stem} {'water' if water else 'grass'})")
                    continue
                parts = [ms[j * len(slots):(j + 1) * len(slots)] for j in range(len(ms) // len(slots))]
                t = [table_of([(sp, p, (lv, lv + 4 if water else lv)) for (sp, lv), p in zip(part, slots)]) for part in parts]
                add(c, {"sub": "", "m": "Surf", "hm": "Surf", "d": t[0], "n": "same"} if water else
                    {"sub": "", "m": "Walk", "hm": "None", "g": timed(t)})
    if dropped:
        print("wild tables the game never reads (map in another region's file):", dropped)

    # fishing (engine/fish.asm): a 0-255 roll picks the first entry whose threshold it is at or under; a map fishes
    # by its header's fishing group where the facing tile is water (FishFunction: GetTileCollision = WATERTILE)
    fish_src = labelled("data/wild/fish.asm")
    fish_groups = [args(l, "fish_group")[1].lstrip(".") for l in fish_src["FishGroups"] if args(l, "fish_group")]
    fish_rows, cur = {}, None
    for l in fish_src["FishGroups"]:
        m = re.match(r"^\.(\w+)", l)
        if m:
            cur = m.group(1)
            fish_rows[cur] = []
        elif cur and args(l, "db"):
            fish_rows[cur].append(args(l, "db"))
    fish_c = consts("constants/misc_constants.asm")

    def fish_table(group):
        rods = []
        for rod, suffix in (("OLD ROD", "Old"), ("GOOD ROD", "Good"), ("SUPER ROD", "Super")):
            prev, t = -1, []
            for thr, sp, lvl in fish_rows[f"{fish_groups[fish_c[group] - 1]}_{suffix}"]:
                t.append((sp, (num(thr) - prev) * 100 / 256, (int(lvl), int(lvl))))
                prev = num(thr)
            assert prev == 255, (group, rod)
            rods.append([rod, table_of(t)])
        return {"fish": rods}
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        if mp["fish"] != "FISHGROUP_NONE" and has_water(c):
            add(c, {"sub": "", "m": "Fish", "hm": "Old / Good / Super Rod", "d": fish_table(mp["fish"]), "n": "same"})

    # Headbutt (engine/events_2.asm TreeMonEncounter: a normal and a rare table per set) and Rock Smash rocks
    # (RockMonEncounter: a 40% chance, then the set's first table); TreeMons is indexed by the set number
    ev2 = labelled("engine/events_2.asm")
    tree_sets = [args(l, "dw")[0] for l in ev2["TreeMons"] if args(l, "dw")]

    def tree_tables(label):
        out, t = [], []
        for l in ev2[label]:
            a = args(l, "db")
            if a == ["-1"]:
                out.append(table_of(t))
                t = []
            elif a and len(a) == 3:
                t.append((a[1], int(a[0]), (int(a[2]), int(a[2]))))
        return out
    for label, rock in (("TreeMonMaps", False), ("RockMonMaps", True)):
        for l in ev2[label]:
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
        for label, src in map_labels(c).items():
            for l in src:
                for cmd, note in (("givepoke", "Gift"), ("giveegg", "Gift Egg"), ("loadwildmon", "One-time battle")):
                    a = args(l, cmd)
                    if a and a[0] in species:  # givepoke 0 / loadwildmon 0: a species picked at run time
                        statics.append((c, label, a[0], int(a[1]), note))
    for c, label, sp, lvl, note in statics:
        st = next((r for r in rows.get(c, []) if r["m"] == "Static"), None)
        if not st:
            add(c, {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"})
            st = rows[c][-1]
        if [name[sp], f"L{lvl}", note] not in st["d"]:
            st["d"].append([name[sp], f"L{lvl}", note])

    # areas: one per landmark name, in the game's landmark order; a map other than the landmark's own is its "sub"
    areas = {}
    # a map with no landmark of its own (SPECIAL_MAP, index 0) goes after the game's landmarks, not before Naljo
    for c in sorted(rows, key=lambda c: (lm_index[maps[c]["lm"]] or len(lm_index), maps[c]["order"])):
        nm = landmark(c)
        area = areas.setdefault(nm, {"name": nm, "kind": KIND.get(maps[c]["env"], "land"), "rows": []})
        for r in rows[c]:
            r["sub"] = " ".join(x for x in (sub_of(c), r["sub"]) if x)
            area["rows"].append(r)
    DATA = list(areas.values())
    for a in DATA:
        if a["kind"] != "city" and all(r["m"] in ("Surf", "Fish") for r in a["rows"]):
            a["kind"] = "water"
    area_index = {a["name"]: i for i, a in enumerate(DATA)}

    # the roamer (engine/wildmons.asm InitRoamMons, a special the Firelight Caverns' end runs; RoamMaps): never on water
    init = "\n".join(labelled("engine/wildmons.asm")["InitRoamMons"])
    roam_sp, roam_lv = re.search(r"ld \[hl\], (\w+) ;species", init).group(1), int(re.search(r"ld a, (\d+)\n\s*ld \[hld\], a ;level", init).group(1))
    roam_maps = [args(l, "roam_map")[0] for l in labelled("engine/wildmons.asm")["RoamMaps"] if args(l, "roam_map")]
    route_no = sorted({int(landmark(c).split()[-1]) for c in roam_maps})
    runs = [[route_no[0], route_no[0]]]
    for r in route_no[1:]:
        if r == runs[-1][1] + 1:
            runs[-1][1] = r
        else:
            runs.append([r, r])
    where = ", ".join(f"{a}–{b}" if a != b else str(a) for a, b in runs)
    starter = next(c for c in maps if any("special InitRoamMons" in l for l in lines(maps[c]["file"])))
    ROAM = {roam_sp.lower(): f"Roams Routes {where} at Lv. {roam_lv} once it is revived in the {landmark(starter)}; never while you surf"}

    # ---------- items ----------
    attrs = [args(l, "item_attribute") for l in labelled("items/item_attributes.asm")["ItemAttributes"] if args(l, "item_attribute")]
    idesc = labelled("items/item_descriptions.asm")
    item_desc = [say(Y.quoted(idesc[d])) for d in C.table("items/item_descriptions.asm", "ItemDescriptions")]
    pocket_c = consts("constants/item_constants.asm")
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
        if not re.fullmatch(r"ITEM_[0-9A-F]{2}|SPECIAL_ITEM", c):  # unused slots
            a = attrs[v - 1]
            add_item(c, c.lower().replace("_", "-"), item_name[c], pocket_c[a[5]] - 1, item_desc[v - 1], num(a[1]))
    for kind, mv in tm_order:
        c = f"{kind.upper()}_{mv}"
        add_item(c, tm_label(mv).lower(), f"{tm_label(mv)} {mname[tm_move[mv]]}", 3, MV[mkey[tm_move[mv]]]["d"], 0, mkey[tm_move[mv]])

    unknown = set()

    def found(item, c, how, note=""):
        it = ikey.get(item)
        if it is None or c not in maps:
            unknown.add(item)
            return False
        nm = landmark(c)
        place_ = [nm, area_index.get(nm, -1), how, note]
        if how != "s" or place_ not in it["loc"]:  # a town's two clerks are one shop here
            it["loc"].append(place_)
        return True

    # shops (engine/mart.asm GetMart): Marts by mart id, GoldTokenMarts for MART_GOLDTOKEN (Gold Tokens, one of each),
    # BattleTowerMart (Battle Points), BattleArcadePrizesAndCosts (Arcade Tickets; 0 is the Mystery Ticket's 300)
    mart_c = consts("constants/mart_constants.asm")
    mart_src = labelled("items/marts.asm")

    def shop(kind, mid):
        """[(item, note)] a clerk sells."""
        if kind == "MART_BATTLETOWER":
            return [(a[0], f"{a[1]} BP") for a in (args(l, "db") for l in mart_src["BattleTowerMart"]) if a and len(a) == 2]
        if kind == "MART_BATTLEARCADE":
            return [(a[0], f"{int(a[1]) or 300} Arcade Tickets") for a in (args(l, "db") for l in mart_src["BattleArcadePrizesAndCosts"]) if a and len(a) == 2]
        if kind == "MART_GOLDTOKEN":
            label = C.table("items/marts.asm", "GoldTokenMarts")[num(mid, mart_c)]
            return [(a[0], f"{a[1]} Gold Token" + ("s" if a[1] != "1" else "")) for a in (args(l, "dbbw") for l in mart_src[label]) if a]
        label = C.table("items/marts.asm", "Marts")[num(mid, mart_c)]
        return [(a[0], f"¥{ikey[a[0]].get('pr', 0):,}") for a in (args(l, "db") for l in mart_src[label]) if a and a[0] in ikey]

    def script_gifts(src):
        """Items a script hands over: [(item, note)]."""
        out = []
        for l in src:
            for cmd in ("verbosegiveitem", "giveitem"):
                a = args(l, cmd)
                if a and a[0] in ikey:
                    qty = int(a[1]) if len(a) > 1 and a[1].isdigit() else 1
                    out.append((a[0], f"×{qty}" if qty > 1 else ""))
            for cmd in ("givetm", "givetmnomessage"):
                a = args(l, cmd)  # givetm TM_SURF + RECEIVED_TM
                if a and a[0].split()[0] in ikey:
                    out.append((a[0].split()[0], ""))
        return out
    ft = flat("engine/fruit_trees.asm")  # FruitTreeItems runs on past EndApricornTrees
    start = next(i for i, (lb, _) in enumerate(ft) if lb == "FruitTreeItems")
    end = next(i for i, (lb, _) in enumerate(ft) if i > start and lb and lb != "EndApricornTrees")
    fruit = [args(l, "db")[0] for _, l in ft[start:end] if args(l, "db")]
    fruit_c = consts("constants/map_constants.asm")
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        body = map_labels(c)
        for l in lines(mp["file"]):
            o = person(l)
            if o:
                kind, a = o["type"], o["args"]
                if kind == "PERSONTYPE_ITEMBALL":
                    found(a[11], c, "g", f"×{a[10]}" if a[10].isdigit() and int(a[10]) > 1 else "")
                elif kind == "PERSONTYPE_TMHMBALL":
                    found(a[10], c, "g")
                elif kind == "PERSONTYPE_FRUITTREE":
                    found(fruit[fruit_c[a[11]] - 1], c, "b")
                elif kind == "PERSONTYPE_MART":
                    for item, note in shop(a[11], a[12]):
                        found(item, c, "s", note)
            a = args(l, "signpost")
            if a and len(a) == 4 and a[2] == "SIGNPOST_ITEM":
                h = hidden_item(body, a[3])
                if h:
                    found(h, c, "h")
            a = args(l, "pokemart")
            if a:
                for item, note in shop(a[0], a[1]):
                    found(item, c, "s", note)
        for label, src in body.items():
            for item, note in script_gifts(src):
                found(item, c, "n", note)
    if unknown:
        print("items placed in maps but not in the item tables:", sorted(unknown))

    ATLASDATA, ATLASIMGS = atlas(rows, statics, ikey, name, species, fruit, fruit_c, script_gifts)
    return {"DX": DX, "DATA": DATA, "ATLASDATA": ATLASDATA, "ATLASIMGS": ATLASIMGS, "MV": MV, "EDGES": EDGES, "SPR": SPR,
            "IM": IM, "PL": PL, "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
            "ITEMS": ITEMS, "ITCATS": ITCATS, "ITIMG": [], "DAYPARTS": [], "HACKNAME": "Prism", "REGION": "",
            "KINDL": KINDL, "METHODS": METHODS, "CREDIT": CREDIT, "PACKDATE": PACKDATE, "PACKREV": PACKREV, "ROAM": ROAM}


# ---------- maps, landmarks and events ----------

def read_maps():
    """{MAP_CONST: {...}}: map_header (maps/map_headers.asm, by group) joined to map_header_2 (its constant) and the
    group's mapgroup sizes (constants/map_dimension_constants.asm: height, then width)."""
    dims, group = {}, 0
    for l in lines("constants/map_dimension_constants.asm"):
        if code(l) == "newgroup" or code(l).startswith("newgroup "):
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


MAPS = {}  # filled by load(), not on import: tools/import_orange.py imports this file's helpers for another source
MAPS_NAMED = {}  # filled by read_landmarks(): a map's name as a guide writes it


def read_landmarks():
    """Names (LandmarkNames by landmark), the landmark order, regions (RegionCheck's thresholds) and sub-names."""
    lm_c, n, reg = {}, 0, []
    for l in lines("constants/landmark_constants.asm"):
        c = code(l)
        if c == "const_def":
            n = 0
        elif c.startswith("const "):
            lm_c[c.split()[1]] = n
            n += 1
        elif c.startswith("region_def "):
            reg.append(n)  # REGION_X starts at the next landmark (\1_LANDMARK EQU const_value)
    text = {m.group(1): m.group(2) for m in (re.match(r'^(\w+):\s*db "([^"@]*)', l) for l in lines("engine/landmarks.asm")) if m}
    table = [text[x] for x in C.table("engine/landmarks.asm", "LandmarkNames")]
    assert len(table) == len(lm_c) and len(reg) == len(REGIONS), (len(table), len(lm_c))

    def own(c):
        return " ".join(w if re.fullmatch(r"B?\d+F", w) else w.capitalize() for w in c.split("_") if w)

    def name(c):
        lm = MAPS[c]["lm"]
        return own(c) if lm == "SPECIAL_MAP" else table[lm_c[lm]]  # SPECIAL_MAP: the map you came from; here its own

    def sub_of(c):
        """A map other than the landmark's own: its name less the landmark's ("ROUTE_71_WEST" West, as two landmarks
        are both named Route 71)."""
        lm = MAPS[c]["lm"]
        if lm == "SPECIAL_MAP":
            return ""
        return named(c)[1]

    def named(c):
        """(the map's whole name, the part that isn't the landmark's)."""
        for base in (re.sub(r"\W+", "_", name(c).upper()), MAPS[c]["lm"]):
            if c == base:
                return name(c), ""
            if c.startswith(base + "_"):
                return name(c) + " " + own(c[len(base) + 1:]), own(c[len(base) + 1:])
        return own(c), own(c)

    def region(c):
        i = lm_c[MAPS[c]["lm"]]
        return max(0, sum(1 for r in reg if i >= r) - 1)
    for c in MAPS:
        MAPS_NAMED[c] = name(c) if MAPS[c]["lm"] == "SPECIAL_MAP" else named(c)[0]
    return {"name": name, "index": lm_c, "region": region, "sub_of": sub_of}


LANDMARKS = {}


def load():
    MAPS.update(read_maps())
    LANDMARKS.update(read_landmarks())


@functools.lru_cache(maxsize=None)
def script_files():
    """{label: file} of every map script (maps/map_scripts.asm INCLUDEs a map's file, and a few quest files)."""
    out = {}
    for l in lines("maps/map_scripts.asm"):
        m = re.match(r'\s*INCLUDE "(.+\.asm)"', l)
        if m:
            for lb in labelled(m.group(1)):
                out[lb] = m.group(1)
    return out


@functools.lru_cache(maxsize=None)
def map_labels(c):
    """{label: lines} of a map's script file, and of the quest files it names a label of
    (LaurelForestPokemonOnly_CaterpieQuest.asm)."""
    out = dict(labelled(MAPS[c]["file"]))
    words = set(re.findall(r"\w+", "\n".join(lines(MAPS[c]["file"]))))
    for lb, f in extra_labels().items():
        if lb in words:
            out.update(labelled(f))
    return out


@functools.lru_cache(maxsize=None)
def extra_labels():
    """{label: file} of the script files that aren't a map's own."""
    own = {m["file"] for m in MAPS.values()}
    return {lb: f for lb, f in script_files().items() if f not in own}


def person(l):
    """A person_event line: sprite, y, x, movement, ry, rx, hour, daytime, colour, type, then the type's arguments."""
    a = args(l, "person_event")
    return {"y": a[1], "x": a[2], "type": a[9], "args": a} if a and len(a) >= 13 else None


def hidden_item_flag(body, label):
    """A SIGNPOST_ITEM's event flag: `Label: dw EVENT_X / db ITEM`."""
    src = body.get(label) or (labelled(script_files()[label])[label] if label in script_files() else [])
    return next((args(x, "dw")[0] for x in src if args(x, "dw")), None)


def hidden_item(body, label):
    """A SIGNPOST_ITEM's item: `Label: dw EVENT_X / db ITEM`."""
    src = body.get(label) or (labelled(script_files()[label])[label] if label in script_files() else [])
    return next((args(x, "db")[0] for x in src if args(x, "db")), None)


# ---------- tilesets ----------

@functools.lru_cache(maxsize=None)
def tilesets():
    """What drawing a map needs, by TILESET_* constant: metatiles, attributes, collisions and tiles (LoadTilesetGFX:
    tiles $00-$7e from the first 128 in VRAM bank 0, from the next 128 in bank 1), and the collision table."""
    ts_c = consts("constants/tilemap_constants.asm")
    labels = [args(l, "tileset")[0] for l in lines("tilesets/tileset_headers.asm") if args(l, "tileset")]
    files = {k: v.replace(".lz", "") for k, v in incbins("tilesets/tilesets.asm").items()}
    out = {"meta": {}, "attr": {}, "coll": {}, "gfx": {}}
    for t, v in ts_c.items():
        if not t.startswith("TILESET_") or v >= len(labels):
            continue
        lbl = labels[v]
        out["meta"][t] = open(os.path.join(SRC, files[lbl + "Meta"]), "rb").read()
        out["attr"][t] = open(os.path.join(SRC, files[lbl + "Attr"]), "rb").read()
        out["coll"][t] = open(os.path.join(SRC, files[lbl + "Coll"]), "rb").read()
        out["gfx"][t] = tiles2bpp(files[lbl + "GFX"])
    out["blk"] = {k[:-10]: v.replace(".lz", "") for k, v in incbins("maps/blockdata.asm").items() if k.endswith("_BlockData")}
    kinds = [x for l in lines("tilesets/collision.asm") for x in re.findall(r"(LANDTILE|WATERTILE|WALLTILE)", code(l))]
    out["water"] = {i for i, k in enumerate(kinds) if k == "WATERTILE"}  # TileCollisionTable, by collision value
    return out


def has_water(c):
    """A tile the game calls water (a fishing rod's facing tile) anywhere in the map."""
    ts, mp = tilesets(), MAPS[c]
    blk = ts["blk"].get(mp["camel"])
    coll = ts["coll"].get(mp["tileset"])
    if not blk or coll is None:
        return False
    return any(coll[b * 4 + i] in ts["water"] for b in set(open(os.path.join(SRC, blk), "rb").read()) for i in range(4) if b * 4 + i < len(coll))


# ---------- the Atlas ----------

def atlas(rows, statics, ikey, name, species, fruit, fruit_c, script_gifts):
    """(ATLASDATA, ATLASIMGS) as pc_atlas.build makes them: every map drawn from its blocks, metatiles, attributes and
    tiles in the palettes LoadMapPals picks, the towns and routes placed on one overview per region by their
    connections, pins for warps, items, trainers and gifts."""
    events = import_romdocs.event_flags(SRC)  # the item finder: hidden items' event flags
    maps, ts = MAPS, tilesets()
    landmark, region_of, sub_of = LANDMARKS["name"], LANDMARKS["region"], LANDMARKS["sub_of"]
    keep = [c for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]) if mp["camel"] in ts["blk"]]
    ids = {c: i for i, c in enumerate(keep)}

    # ---------- palettes, as LoadMapPals chooses them ----------
    color = labelled("engine/color.asm")
    bg = C.colours(lines("tilesets/bg.pal"))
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
    perm_c = consts("constants/map_constants.asm")
    roof_pals = C.colours(lines("tilesets/roof.pal"))
    # LoadSpecialMapPalette: the Trainer House tileset's 8 palettes; Tunod, Espo Forest and Olcan Isle 8 per time of
    # day (Olcan Isle's own map: olcan_isle.pal); LoadMapPals then loads no roof colours for Espo Forest and Olcan Isle
    sp_file = {m.group(1): m.group(2) for m in (re.match(r'^\.(\w+):\s*INCLUDE "(.+)"', l) for l in color["LoadSpecialMapPalette"]) if m}
    special = {"TILESET_TRAINER_HOUSE": ("battle_room_palette", False), "TILESET_TUNOD": ("tunod_palette", True),
               "TILESET_ESPO_FOREST": ("espo_forest_palette", True), "TILESET_OLCAN_ISLE": ("tunod_palette", True)}
    no_roof_pal = {"TILESET_ESPO_FOREST", "TILESET_OLCAN_ISLE"}
    roof_tilesets = set(re.findall(r"db (TILESET_\w+)", "\n".join(labelled("home/map.asm")["LoadTileset"])))
    roof_src = labelled("tilesets/roofs.asm")
    group_roof = [num(args(l, "db")[0]) for l in roof_src["MapGroupRoofs"] if args(l, "db")]
    roof_png = [re.search(r'"(.+)"', l).group(1) for l in roof_src["Roofs"] if "INCBIN" in l]

    def palettes(c):
        """The map's 8 background palettes by day (or its fixed time of day)."""
        mp = maps[c]
        tod = TOD[mp["tod"]]
        if mp["tileset"] in special:
            label, by_time = special[mp["tileset"]]
            if c == "OLCAN_ISLE" and mp["tileset"] == "TILESET_OLCAN_ISLE":
                label = "olcan_isle_palette"
            cols = C.colours(lines(sp_file[label]))[(tod * 32 if by_time else 0):]
            pals = [cols[i * 4:i * 4 + 4] for i in range(8)]
        else:
            idx = perm_rows[perm_ptr[perm_c[mp["env"]]]][tod]
            pals = [bg[i * 4:i * 4 + 4] for i in idx]
        if mp["tileset"] not in no_roof_pal:  # every map: the map group's roof colours over palette 6's middle two
            g = mp["group"] * 4 + (2 if tod == 2 else 0)
            pals[6] = [pals[6][0]] + roof_pals[g:g + 2] + [pals[6][3]]
        return pals

    @functools.lru_cache(maxsize=None)
    def roof_tiles(r):
        return tiles2bpp(roof_png[r])

    def render(c):
        """RGB bytes (w*32 x h*32) of a map. A tile's attribute byte: palette (bits 0-2), VRAM bank (3), flips (5, 6);
        a roofed tileset swaps the group's 9 roof tiles in at $0a (LoadMapGroupRoof)."""
        mp = maps[c]
        w, h, t = mp["w"], mp["h"], mp["tileset"]
        meta, attr, gfx, pals = ts["meta"][t], ts["attr"][t], ts["gfx"][t], palettes(c)
        # past the end of MapGroupRoofs the game reads Roofs' own bytes and copies WRAM: those maps keep their tiles
        r = group_roof[mp["group"]] if mp["group"] < len(group_roof) else -1
        roof = roof_tiles(r) if t in roof_tilesets and 0 <= r < len(roof_png) else None
        blocks = open(os.path.join(SRC, ts["blk"][mp["camel"]]), "rb").read().ljust(w * h, b"\0")
        blank = [[0] * 8] * 8  # ByteFill clears the tiles first: a tile past the picture is white
        tile_cache, block_cache = {}, {}

        def tile(n, a):
            k = (n, a & 0x6f)
            if k not in tile_cache:
                bank, p = (a >> 3) & 1, pals[a & 7]
                if bank == 0 and roof and 0x0a <= n < 0x0a + len(roof):
                    src = roof[n - 0x0a]
                else:
                    i = n + 0x80 * bank
                    src = gfx[i] if n < 0x7f and i < len(gfx) else blank
                rows_ = [b"".join(p[v] for v in (r_[::-1] if a & 0x20 else r_)) for r_ in src]
                tile_cache[k] = rows_[::-1] if a & 0x40 else rows_
            return tile_cache[k]

        def block(b):
            if b not in block_cache:
                tt = [tile(meta[b * 16 + i], attr[b * 16 + i]) if b * 16 + i < len(meta) else tile(0, 0) for i in range(16)]
                block_cache[b] = [b"".join(tt[ty * 4 + tx][y] for tx in range(4)) for ty in range(4) for y in range(8)]
            return block_cache[b]
        out = []
        for by in range(h):
            row = [block(blocks[by * w + bx]) for bx in range(w)]
            out += [b"".join(r_[y] for r_ in row) for y in range(BLOCK)]
        return w * BLOCK, h * BLOCK, b"".join(out)

    def title(c):
        return landmark(c) + (" · " + sub_of(c) if sub_of(c) else "")

    # connections (maps/second_map_headers.asm): direction, target, offset in blocks along the edge (\4 - \5)
    conns, cur = {}, None
    for l in lines("maps/second_map_headers.asm"):
        a = args(l, "map_header_2")
        if a:
            cur = a[1]
            conns[cur] = []
        a = args(l, "connection")
        if a and cur and len(a) == 7:
            conns[cur].append((a[0], a[1], num(a[3]) - num(a[4])))

    # trainers: parties by class and id; portraits per class (and palette: Palette Patrollers wear their own)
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
    class_names = names("trainers/class_names.asm")
    groups = C.table("trainers/trainer_pointers.asm", "TrainerGroups")
    party_src = included("trainers/trainers.asm")
    tr_pics = [args(l, "dba")[0] for l in lines("gfx/pics/trainer_pic_pointers.asm") if args(l, "dba")]
    pic_file = incbins("gfx/pics.asm")
    tr_pals = [pal_lines([l]) if "INCLUDE" in l else None for l in lines("gfx/trainers/palette_pointers.asm")
               if "INCLUDE" in l or "ds 4" in l]  # by class (TRAINER_NONE: the player's)
    pp = color["GetPalletPatrollerPointer"]
    which = [num(x) for l in pp if args(l, "db") for x in args(l, "db")]
    patroller_pals = pal_lines(pp)
    trainers, portraits, portrait_of, trainer_of = [], [], {}, {}

    @functools.lru_cache(maxsize=None)
    def parties(cls):
        out = []
        for l in party_src.get(groups[classes[cls] - 1], []):
            m = re.match(r'\s*db\s+"([^"]*)@"', l)
            if m:
                out.append({"name": P.gb(m.group(1)), "mons": []})
            a = args(l, "db")
            if out and a and len(a) >= 2 and a[0].isdigit() and a[1] in species:
                out[-1]["mons"].append([name[a[1]], a[0]])
        return out

    def trainer(cls, tid):
        n = ids_of.get((cls, tid)) or (int(tid) if tid.isdigit() else 0)
        ps = parties(cls) if cls in classes and 0 < classes[cls] <= len(groups) and groups[classes[cls] - 1] != "NULL" else []
        if not 0 < n <= len(ps):
            return None, None
        if (cls, n) not in trainer_of:
            if cls == "PATROLLER":  # GetPalletPatrollerPointer: .WhichPatroller by id, two colours each
                k = which[n - 1] if n <= len(which) else 0
                light, dark = patroller_pals[k * 2:k * 2 + 2]
            else:
                light, dark = (tr_pals[classes[cls]] or [b"\x80\x80\x80"] * 2)[:2]
            key = (cls, light, dark)
            if key not in portrait_of:
                i = classes[cls] - 1
                path = pic_file.get(tr_pics[i], "").replace(".lz", "") if i < len(tr_pics) else ""
                portrait_of[key] = None
                if path and os.path.isfile(os.path.join(SRC, path)):
                    portraits.append(pic(tiles2bpp(path, 7), light, dark))
                    portrait_of[key] = len(portraits) - 1
            trainers.append({"mons": ps[n - 1]["mons"], "pic": portrait_of[key]})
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
                h = hidden_item(body, a[3])
                if h:
                    item_pin(a[1], a[0], h, "h", flag=events.get(hidden_item_flag(body, a[3])))
            o = person(l)
            if not o:
                continue
            x, y, kind, a = o["x"], o["y"], o["type"], o["args"]
            script = body.get(a[11], [])
            if kind == "PERSONTYPE_ITEMBALL":
                item_pin(x, y, a[11], "g", f"×{a[10]}" if a[10].isdigit() and int(a[10]) > 1 else "")
            elif kind == "PERSONTYPE_TMHMBALL":
                item_pin(x, y, a[10], "g")
            elif kind == "PERSONTYPE_FRUITTREE":
                item_pin(x, y, fruit[fruit_c[a[11]] - 1], "b")
            elif kind in ("PERSONTYPE_TRAINER", "PERSONTYPE_GENERICTRAINER"):
                t = next((args(s, "trainer") for s in script if args(s, "trainer")), None)
                nm, tr = trainer(t[1], t[2]) if t else (None, None)
                if nm:
                    pins.append(["trainer", *at(x, y), nm, [], "Trainer battle", tr])
            elif kind == "PERSONTYPE_SCRIPT":
                for item, note in script_gifts(script):
                    item_pin(x, y, item, "n", note)
                fights = list(dict.fromkeys(tuple(args(s, "loadtrainer")) for s in script if args(s, "loadtrainer")))
                if fights:  # the first team written: a leader's first battle, the rival's first starter case
                    nm, tr = trainer(*fights[0])
                    if nm:
                        pins.append(["trainer", *at(x, y), nm, [], "Trainer battle" + (f" · first of {len(fights)} teams" if len(fights) > 1 else ""), tr])
                for mc, label, sp, lvl, note in statics:
                    if mc == c and label == a[11]:
                        pins.append(["pokemon", *at(x, y), name[sp], [], f"{note} · Lv. {lvl}"])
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
        for c in comp:  # a connected piece is one region's (Naljo's Route 68 runs on to Rijon's South Rijon Gate)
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
            w, h, rgb = render(c)
            open(os.path.join(tmp, f"{ids[c]:04d}.ppm"), "wb").write(b"P6 %d %d 255\n" % (w, h) + rgb)
        subprocess.run(["magick", "mogrify", "-format", "webp", "-define", "webp:lossless=true", "-define", "webp:method=6",
                        os.path.join(tmp, "*.ppm")], check=True)
        for c in keep:
            imgs.append(base64.b64encode(open(os.path.join(tmp, f"{ids[c]:04d}.webp"), "rb").read()).decode())
    print(f"atlas: {len(out_maps)} maps ({sum(1 for m in out_maps if 'world' in m)} on overviews: "
          f"{', '.join(sorted({m['region'] for m in out_maps if 'region' in m}))}), pins {pin_count}, {len(trainers)} trainers, "
          f"{len(portraits)} portraits, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures")
    regions = [r for r in REGIONS if any(m.get("region") == r for m in out_maps)]  # the game's order: Naljo first
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": other, "regions": regions}, imgs


def check(c):
    """Self-check against facts read by hand from the v0.95.0254 source."""
    dx = {e["k"]: e for e in c["DX"]}
    assert len(c["DX"]) == 253 and [e["no"] for e in c["DX"]] == list(range(1, 254)) and dx["libabeel"]["no"] == 253
    # data/base_stats/chikorita.asm: 45 49 65 45 49 65 (hp atk def spd sat sdf), Grass, catch 45, exp 64, gender 31,
    # 20 egg cycles, Overgrow twice, PLANT + MONSTER; entries/Chikorita.asm "Leaf", dw 9, 64; 7th in NaljoPokedexOrder
    chiko = dx["chikorita"]
    assert chiko["no"] == 7 and chiko["t"] == ["grass"] and chiko["s"] == [45, 49, 65, 49, 65, 45], chiko
    assert chiko["ca"] == 45 and chiko["ex"] == 64 and chiko["cy"] == 20 and chiko["g"] == {"f": 12.5} and chiko["eg"] == ["Grass", "Monster"]
    assert chiko["ab"] == [["Overgrow", "Boosts grass moves in a pinch.", 0]] and chiko["cat"] == "Leaf" and (chiko["h"], chiko["w"]) == (9, 64)
    assert chiko["tx"] == "It loves to bask in the sunlight. It uses the leaf on its head to seek out warm places."
    assert chiko["hi"] == [["Miracle Seed", 2, ""]]  # item 2: 25% x 8%
    assert dx["shinx"]["ab"] == [["Rivalry", "Same-gender foe boosts strength.", 0], ["Intimidate", "Lowers foe's attack on entrance.", 0]]
    assert dx["koffing"]["t"] == ["poison", "gas"] and dx["koffing"]["no"] == 113
    mv = {m["n"]: m for m in c["MV"].values()}
    assert mv["Prism Spray"]["t"] == "prism" and mv["Prism Spray"]["k"] == "s" and mv["Prism Spray"]["p"] == "100"
    assert mv["Pound"]["k"] == "p" and mv["Psychic"]["k"] == "s" and mv["Psychic"]["x"] == "10% chance of the extra effect."
    assert mv["Sweet Kiss"]["t"] == "bird" and mv["Sweet Kiss"]["k"] == "o"  # written FAIRY (egg group 6); the ROM's byte is 6 too
    tm29 = next(i for i in c["ITEMS"] if i["k"] == "tm29")  # add_tm PSYCHIC teaches TMHMMoves' PSYCHIC_M
    assert tm29["n"] == "TM29 Psychic" and c["MV"][tm29["mv"]]["n"] == "Psychic" and tm29["c"] == 3
    # one evolution of each of Prism's kinds (data/movesets/*.asm)
    edge = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edge[("chikorita", "bayleef")] == "Lv. 16"
    assert edge[("eevee", "leafeon")].startswith("Level up in Laurel Forest Main / Laurel Forest Beach")
    assert edge[("eevee", "sylveon")].startswith("Level up knowing a Fairy-type move, with 32,768 stat experience")
    assert edge[("eevee", "umbreon")] == "Level up with high friendship (220+) at night"
    assert edge[("gligar", "gliscor")] == "Level up at night holding Razor Fang"
    assert edge[("kirlia", "gallade")] == "Use Dawn Stone (male)" and edge[("snorunt", "froslass")] == "Use Dawn Stone (female)"
    assert edge[("piloswine", "mamoswine")] == "Level up knowing AncientPower"
    assert edge[("onix", "steelix")] == "Trade holding Metal Coat, or use a Trade Stone while it holds one"
    assert edge[("kadabra", "alakazam")] == "Trade, or use a Trade Stone"
    assert edge[("tyrogue", "hitmontop")] == "Lv. 20 with Attack equal to Defense", edge[("tyrogue", "hitmontop")]
    # wild tables, one per method, by hand from the source
    area = {a["name"]: a for a in c["DATA"]}
    row = lambda a, m, sub="": next(r for r in area[a]["rows"] if r["m"] == m and r["sub"] == sub)
    # naljo_grass.asm ROUTE_70 morning: Sentret 3, Caterpie 3, Pidgey 3, Sentret 2, Paras 3, Pidgey 4, Metapod 5 by 30 30 20 10 5 4 1
    walk = row("Route 70", "Walk")["g"]
    assert walk[0] == [["Morning", "Day"], [["Sentret", 40, "L2-3"], ["Caterpie", 30, "L3"], ["Pidgey", 24, "L3-4"], ["Paras", 5, "L3"], ["Metapod", 1, "L5"]]], walk
    assert walk[1][0] == ["Night"] and ["Ralts", 24, "L3-4"] in walk[1][1]
    # naljo_water.asm CAPER_RIDGE: Tentacool 10, Tentacool 12, Feebas 15 by 60 30 10, surfing adds 0-4 levels
    assert row("Caper Ridge", "Surf")["d"] == [["Tentacool", 90, "L10-16"], ["Feebas", 10, "L15-19"]]
    # fish.asm .Shore_Old (FISHGROUP_SHORE): 85 percent + 1 = 217 -> 218 / 256 Magikarp, 38 / 256 Feebas
    assert dict(row("Caper Ridge", "Fish")["d"]["fish"])["OLD ROD"] == [["Magikarp", 85.2, "L10"], ["Feebas", 14.8, "L10"]]
    # events_2.asm TreeMons3 (ROUTE_34, set 3) and RockMons2 (ROUTE_85, set 7)
    assert row("Route 34", "Headbutt", "Normal trees")["d"] == [["Taillow", 50, "L50"], ["Spinarak", 15, "L50"], ["Ariados", 15, "L50"], ["Exeggcute", 20, "L50"]]
    assert row("Route 85", "Rock Smash")["d"] == [["Slugma", 90, "L25"], ["Magcargo", 10, "L30"]]
    assert ["Larvitar", "L5", "Gift"] in row("Acqua Mines", "Static", "Acqua Start")["d"]  # AcquaStart.asm givepoke LARVITAR, 5
    assert c["ROAM"]["varaneous"].startswith("Roams Routes 69–79, 81–82, 85 at Lv. 50")
    for a in c["DATA"]:
        for r in a["rows"]:
            for t in ([t for _, t in r["g"]] if "g" in r else [r["d"]]):
                for tt in ([t] if isinstance(t, list) else [x for _, x in t["fish"]]):
                    if r["m"] != "Static":
                        assert abs(sum(e[1] for e in tt) - 100) < 0.6, (a["name"], r, tt)
    old_rod = next(i for i in c["ITEMS"] if i["k"] == "old-rod")  # marts.asm SpurgeMartGoldTokenExchange: OLD_ROD, 2
    assert ["Spurge City", list(area).index("Spurge City") if "Spurge City" in area else -1, "s", "2 Gold Tokens"] in old_rod["loc"], old_rod
    potion = next(i for i in c["ITEMS"] if i["k"] == "potion")
    assert potion["pr"] == 300 and any(l[0] == "Caper Ridge" and l[2:] == ["s", "¥300"] for l in potion["loc"])  # CaperMartItems
    # the Atlas
    atlas = {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}
    caper, r70 = atlas[("Caper Ridge", None)], atlas[("Route 70", None)]
    assert caper["region"] == r70["region"] == "Naljo" and (caper["w"], caper["h"]) == (20 * 32, 9 * 32)  # mapgroup CAPER_RIDGE, 9, 20
    # connection north, ROUTE_70, Route70, 5, 0, 10, CAPER_RIDGE: Route 70 sits on top, 5 blocks right
    assert r70["world"][0] == caper["world"][0] + 5 * 32 and r70["world"][1] + r70["h"] == caper["world"][1]
    assert ["item", 7 * 16 + 8, 29 * 16 + 8, "gold-token", [], "h", ""] in [p[:7] for p in r70["pins"]]  # then its flag  # signpost 29, 7, SIGNPOST_ITEM
    start = atlas[("Acqua Mines", "Acqua Start")]  # person_event SPRITE_POKE_BALL, 8, 16, ... ITEMBALL, 1, MAX_REVIVE
    assert ["item", 16 * 16 + 8, 8 * 16 + 8, "max-revive", [], "g", ""] in start["pins"]
    assert ["pokemon", 32 * 16 + 8, 17 * 16 + 8, "Larvitar", [], "Gift · Lv. 5"] in start["pins"]
    gym = atlas[("Oxalis City", "Oxalis Gym")]  # loadtrainer JOSIAH, JOSIAH_GYM; josiah.asm's first team
    josiah = next(p for p in gym["pins"] if p[0] == "trainer" and p[3] == "Leader Josiah")
    assert c["ATLASDATA"]["trainers"][josiah[6]]["mons"] == [["Charmander", "10"], ["Slugma", "12"]]
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert all(any(a["name"] == m["name"] for a in c["DATA"]) for m in atlas.values() if m["wl"])
    assert len(c["ATLASIMGS"]) == len(c["ATLASDATA"]["maps"]) == 448 and len(c["PL"]) == 253
    print("  checks passed")


def main():
    load()
    c = build()
    check(c)
    import_romdocs.import_guide(SLUG, {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    rows = sum(len(a["rows"]) for a in c["DATA"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {rows} encounter tables, {len(c['ITEMS'])} items "
          f"({locs} with places), {len(c['SPR'])} sprite sets, {len(c['MV'])} moves, {len(c['EDGES'])} evolutions")


if __name__ == "__main__":
    main()
