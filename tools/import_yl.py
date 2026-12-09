#!/usr/bin/env python3
"""Builds the Yellow Legacy and Static Yellow guide packs from the hacks' own source code.

  git clone -q https://github.com/cRz-Shadows/Pokemon_Yellow_Legacy.git data-src/yellowlegacy   # once
  git -C data-src/yellowlegacy checkout -q V1.0.10   # the release (tag on 3a5358e, published 2024-07-04)
  python3 tools/import_yl.py                         # writes data-src/packs/yellow-legacy/
  python3 -I tools/make_pack.py data-src/packs/yellow-legacy data-src/packs-out

  git clone -q https://github.com/CreamElDudJafar/StaticYellow.git data-src/staticyellow   # once
  git -C data-src/staticyellow checkout -q v1.6.5    # builds the Thor's "Pokemon Static Yellow.gbc" byte for byte
  python3 tools/import_yl.py staticyellow            # writes data-src/packs/static-yellow/

Like tools/import_pc.py: it reads the pokeyellow-based assembly (base stats, learnsets, wild tables, map objects,
scripts, pictures, blocksets...) and builds the constants a ROMDocs guide page holds, then hands them to
import_romdocs.import_guide. Read as the plain pokeyellow.gbc build (no _DEBUG, no _YELLOW_VC): the repository builds
no other variant. Gen 1 has one Special stat: it is shown as both Sp. Atk and Sp. Def. No shinies, abilities, held
items, eggs or times of day in Gen 1, so those are left out. Everything is drawn in the game's Game Boy Color palettes
(GBCBasePalettes, picked the way engine/gfx/palettes.asm picks them).
"""
import base64, functools, os, re, subprocess, sys, tempfile

import import_pc as P  # its pure helpers: code, args, value, png_shades (absolute paths), png
import import_romdocs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HACKS = {  # source folder in data-src: the pack. rev: +1 whenever this script's output changes, so installed copies update
    "yellowlegacy": {"slug": "yellow-legacy", "name": "Yellow Legacy", "date": "2024-07-04", "rev": 0,
                     "credit": "Pokédex, encounters, items, maps and sprites read from Yellow Legacy's source code "
                               "(github.com/cRz-Shadows/Pokemon_Yellow_Legacy, V1.0.10) by TheSmithPlays, cRz Shadows and contributors."},
    "staticyellow": {"slug": "static-yellow", "name": "Static Yellow", "date": "2025-10-25", "rev": 0,  # the v1.6.5 release
                     "credit": "Pokédex, encounters, items, maps and sprites read from Static Yellow's source code "
                               "(github.com/CreamElDudJafar/StaticYellow, v1.6.5) by CreamElDudJafar and contributors."},
}
HACK = "yellowlegacy"
SRC = os.path.join(ROOT, "data-src", HACK)
SLUG, CREDIT, PACKDATE, PACKREV = (HACKS[HACK][k] for k in ("slug", "credit", "date", "rev"))
BUILD = set()  # -D flags: none is pokeyellow.gbc, the build the release patches come from
ITCATS = ["Items", "Key Items", "TMs & HMs"]  # Gen 1 has no pockets: KeyItemFlags splits the bag, TMs/HMs are their own
KINDL = {"g": "Ground item", "h": "Hidden item", "n": "NPC gift", "s": "Shop"}
METHODS = ["Walk", "Surf", "Fish", "Static"]
BLOCK, STEP = 32, 16
DIRS = {"north": "North", "south": "South", "west": "West", "east": "East"}


# ---------- reading the source ----------

@functools.lru_cache(maxsize=None)
def lines(rel):
    """A file's lines as the build sees them: `IF DEF(X)` / `IF !DEF(X)` blocks kept or dropped by BUILD."""
    out, stack = [], []
    for line in open(os.path.join(SRC, rel), encoding="utf-8"):
        c = P.code(line).upper()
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


args, code, value = P.args, P.code, P.value


@functools.lru_cache(maxsize=None)
def consts(rel, defs=False):
    """{NAME: n} of every const list in a file (const_def / const / const_skip / const_next and the macros built on
    const: map_const, trainer_const, add_tm, add_hm). defs: also every `DEF X EQU <number expression>` (aliases,
    NUM_ITEMS, FIRST_INDOOR_MAP...), const_value being the count at that line."""
    out, n, macro, known = {}, 0, False, {}
    num = lambda e: value(re.sub(r"\b[A-Za-z_]\w*\b", lambda m: str(known.get(m.group(0), m.group(0))), e))  # const_def NUM_CITY_MAPS
    for l in lines(rel):
        c = code(l)
        w = c.split(None, 1)
        if not w or macro or w[0] == "MACRO":
            macro = (macro or w[:1] == ["MACRO"]) and w[:1] != ["ENDM"]
            continue
        if w[0] == "const_def":
            n = num(w[1]) if len(w) > 1 else 0
        elif w[0] == "const_next":
            n = num(w[1])
        elif w[0] == "const_skip":
            n += value(w[1]) if len(w) > 1 else 1
        elif w[0] in ("const", "map_const", "trainer_const", "add_tm", "add_hm"):
            name = w[1].split(",")[0].strip()
            out[{"add_tm": "TM_", "add_hm": "HM_"}.get(w[0], "") + name] = n
            n += 1
        elif re.match(r"DEF \w+ EQU ", c):
            k, e = re.match(r"DEF (\w+) EQU (.+)", c).groups()
            e = re.sub(r"\b[A-Za-z_]\w*\b", lambda m: str(n) if m.group(0) == "const_value" else str(out.get(m.group(0), m.group(0))), e)
            try:
                known[k] = value(e)
                if defs:
                    out[k] = known[k]
            except AssertionError:  # not a plain number (a string, or a name from another file)
                pass
    return out


def labelled(rel, cmd=None):
    """{label: [lines under it]} (top-level labels; local .labels stay in their parent). Labels written one after
    another share what follows."""
    out, cur = {}, []
    for l in lines(rel):
        m = re.match(r"^(\w+):{1,2}(.*)", l)
        if m:
            if any(code(x) for x in cur):
                cur = []
            out[m.group(1)] = cur
            l = m.group(2)
        cur.append(l)
    return out


def quoted(src):
    return [s for l in src for s in re.findall(r'"([^"]*)"', code(l))]


def proper(name):
    """The game's capitals as a guide writes names: "MT.MOON" Mt. Moon, "POKé BALL" Poké Ball, "HP UP" HP Up."""
    s = name.replace("@", "").replace("<PKMN>", "#MON").replace("#MON", "POKéMON").replace("#", "POKé").strip()
    s = re.sub(r"[A-Za-zé]+", lambda m: m.group(0) if m.group(0) in ("HP", "PP", "TM", "HM", "HQ") else
               m.group(0).lower() if m.start() and s[m.start() - 1] == "'" else m.group(0).capitalize(), s)
    return re.sub(r"\.(?=[A-Za-z]{2})", ". ", s)


def text(parts, end=""):
    """Text box lines as one sentence: a line ending in "-" runs on ("de-" "cent" is "decent")."""
    out = ""
    for p in parts:
        p = p.strip()
        if p:
            out = out[:-1] + p if out.endswith("-") else out + (" " if out else "") + p
    out = out.replace("<PKMN>", "#MON").replace("#MON", "Pokémon").replace("POKéMON", "Pokémon").replace("#", "Poké")
    return out + (end if out and out[-1] not in ".!?" else "")


def shades(path):
    """(width, height, rows of shades 0 black - 3 white) of a picture. Most are 2-bit grayscale (import_pc reads
    those); a few were saved as RGB or with colours: rgbgfx orders their colours by brightness, so this does too."""
    with open(path, "rb") as f:
        grey = f.read(26)[25] == 0  # IHDR colour type
    if grey:
        return P.png_shades(path)
    w, h = (int(x) for x in subprocess.run(["magick", "identify", "-format", "%w %h", path], capture_output=True, text=True, check=True).stdout.split())
    raw = subprocess.run(["magick", path, "-background", "white", "-alpha", "remove", "rgb:-"], capture_output=True, check=True).stdout
    lum = [(raw[i] * 299 + raw[i + 1] * 587 + raw[i + 2] * 114) / 1000 for i in range(0, len(raw), 3)]
    levels = sorted(set(lum))
    shade = {v: levels.index(v) for v in levels} if len(levels) == 4 else {v: round(v / 85) for v in levels}
    return w, h, [[shade[lum[y * w + x]] for x in range(w)] for y in range(h)]


def recolor(png, black):
    """P.png draws pure black: the palette's own black (GBC 3,3,3) instead, by swapping that palette entry."""
    return import_romdocs.shiny(png, "000000|" + black.hex())


def gbc_palettes():
    """GBCBasePalettes rows (white, light, dark, black) as 8-bit RGB, by PAL_* constant."""
    src = labelled("data/sgb/sgb_palettes.asm")["GBCBasePalettes"]
    rows = []
    for l in src:
        a = args(l, "RGB")
        if a:
            v = [int(x) for x in a]
            rows.append([bytes((c << 3) | (c >> 2) for c in v[i:i + 3]) for i in range(0, 12, 3)])
    pal_c = consts("constants/palette_constants.asm")
    return {i: r for i, r in enumerate(rows)} | {k: rows[v] for k, v in pal_c.items() if k.startswith("PAL_") and v < len(rows)}


def pic_files():
    """{label: picture file} of every `Label:: INCBIN "x.pic"` (gfx/pics.asm; Static Yellow has some in main.asm)."""
    return {m.group(1): m.group(2) + ".png" for f in ("gfx/pics.asm", "main.asm") if os.path.isfile(os.path.join(SRC, f))
            for m in (re.match(r'^(\w+)::\s*INCBIN "([^"]+)\.pic"', l) for l in lines(f)) if m}


# ---------- the game's tables ----------

def build():
    """Every constant import_guide reads, as a dict."""
    included = set()
    for root, _, files in os.walk(SRC):
        for f in files:
            if f.endswith(".asm"):
                included.update(re.findall(r'INCLUDE "([^"]+)"', open(os.path.join(root, f), encoding="utf-8").read()))
    gbc = gbc_palettes()

    # species: internal index (MonsterNames, dex entries, learnsets) and national number (base stats, palettes)
    mon_c = {k: v for k, v in consts("constants/pokemon_constants.asm", True).items() if v > 0}  # with aliases
    dex_c = consts("constants/pokedex_constants.asm")
    species = {k: v for k, v in mon_c.items() if "DEX_" + k in dex_c}  # MissingNo slots have no DEX_
    no = {k: dex_c["DEX_" + k] for k in species}
    by_dex = {v: k for k, v in no.items()}
    names = [proper(s) for s in re.findall(r'db "([^"]*)"', "\n".join(labelled("data/pokemon/names.asm")["MonsterNames"]))]
    name = {k: names[v - 1] for k, v in species.items()}

    def spec(x):
        """A species constant or an alias of one (STARTER_PIKACHU)."""
        return next((k for k, v in species.items() if v == mon_c.get(x, -1)), None) if x not in species else x

    # types: Gen 1 splits physical / special by type (constants/type_constants.asm: types from SPECIAL on)
    type_c = consts("constants/type_constants.asm")
    special_from = consts("constants/type_constants.asm", True)["SPECIAL"]
    tdefs, ptrs, rept = consts("constants/type_constants.asm", True), [], None
    for l in labelled("data/types/names.asm")["TypeNames"]:  # TypeNames, its REPT for the unused slots written out
        c = code(l)
        if c.startswith("REPT "):
            rept = (value(re.sub(r"\w+", lambda m: str(tdefs.get(m.group(0), m.group(0))), c[5:])), [])
        elif c == "ENDR":
            ptrs += rept[1] * rept[0]
            rept = None
        elif args(l, "dw"):
            (rept[1] if rept else ptrs).append(args(l, "dw")[0])
    tstr = {m.group(1): m.group(2) for m in (re.match(r'^(\.\w+):\s*db "([^"@]*)', l) for l in lines("data/types/names.asm")) if m}
    type_name = {t: tstr[ptrs[v]].lower() for t, v in type_c.items()}  # BIRD (this hack's status moves) shows as NORMAL

    # moves: "m<N>", N its place in the move table
    move_rows = [args(l, "move") for l in labelled("data/moves/moves.asm")["Moves"] if args(l, "move")]
    move_names = [proper(s) for s in quoted(labelled("data/moves/names.asm")["MoveNames"])]
    assert len(move_rows) == len(move_names), (len(move_rows), len(move_names))
    move_c = consts("constants/move_constants.asm")
    mkey = {c: f"m{v - 1}" for c, v in move_c.items() if 0 < v <= len(move_rows)}
    mname = {c: move_names[v - 1] for c, v in move_c.items() if 0 < v <= len(move_rows)}

    # TMs and HMs: constants/item_constants.asm add_tm / add_hm, in their order
    item_c = consts("constants/item_constants.asm")
    tms = [c[3:] for c, v in sorted(item_c.items(), key=lambda x: x[1]) if c.startswith("TM_")]
    hms = [c[3:] for c, v in sorted(item_c.items(), key=lambda x: x[1]) if c.startswith("HM_")]
    tm_label = {mv: f"TM{i:02d}" for i, mv in enumerate(tms, 1)} | {mv: f"HM{i:02d}" for i, mv in enumerate(hms, 1)}

    # item descriptions: ItemDescriptionPointers (engine/menus/item_descriptions.asm) lists items, then HMs, then TMs
    desc_text = labelled("data/text/item_descriptions.asm")
    desc_ptr = [args(l, "text_far")[0] for l in labelled("engine/menus/item_descriptions.asm")["ItemDescriptionPointers"] if args(l, "text_far")]
    num_items = consts("constants/item_constants.asm", True)["NUM_ITEMS"]
    item_names = [proper(s) for s in quoted(labelled("data/items/names.asm")["ItemNames"])]
    assert len(desc_ptr) == num_items + len(hms) + len(tms), len(desc_ptr)
    item_desc = lambda i: "" if desc_ptr[i] == "_UnusedItemDescription" else text(quoted(desc_text[desc_ptr[i]]))
    hm_desc = {mv: item_desc(num_items + i) for i, mv in enumerate(hms)}
    tm_desc = {mv: item_desc(num_items + len(hms) + i) for i, mv in enumerate(tms)}

    MV = {}
    for i, (mv, effect, power, mtype, acc, pp) in enumerate(move_rows):
        pw = value(power)
        MV[f"m{i}"] = {"n": move_names[i], "t": type_name[mtype],
                       "k": "o" if pw == 0 else "s" if type_c[mtype] >= special_from else "p",
                       "p": "—" if pw <= 1 else str(pw), "a": str(value(acc)), "pp": value(pp),
                       "d": tm_desc.get(mv) or hm_desc.get(mv) or "", "x": ""}  # Gen 1 describes a move only on its TM / HM

    # ---------- Pokédex ----------
    growth = {c: proper(c[7:].replace("_", " ")) for c in consts("constants/pokemon_data_constants.asm") if c.startswith("GROWTH_")}
    pic_file = pic_files()
    mon_pal = [code(l).split()[1] for l in labelled("data/pokemon/palettes.asm")["MonsterPalettes"] if re.match(r"\s*db\s+PAL_", l)]
    dex_ptr = [args(l, "dw")[0] for l in labelled("data/pokemon/dex_entries.asm")["PokedexEntryPointers"] if args(l, "dw")]
    dex_entry = labelled("data/pokemon/dex_entries.asm")
    dex_text = labelled("data/pokemon/dex_text.asm")
    evo_ptr = [args(l, "dw")[0] for l in labelled("data/pokemon/evos_moves.asm")["EvosMovesPointerTable"] if args(l, "dw")]
    evo_body = labelled("data/pokemon/evos_moves.asm")
    base_files = [re.search(r'"(.*)"', l).group(1) for l in lines("data/pokemon/base_stats.asm") if l.startswith("INCLUDE")]
    assert len(base_files) == len(species) == 151, (len(base_files), len(species))

    DX, EDGES, SPR, IM = [], [], {}, []
    for f in base_files:
        stmts, buf = [], ""
        for l in lines(f):  # statements, with `\` continuations joined
            buf += code(l).rstrip("\\") + " "
            if not code(l).endswith("\\"):
                if buf.strip():
                    stmts.append(buf.strip())
                buf = ""
        db = [s[3:].split(",") for s in stmts if s.startswith("db ")]
        sp = by_dex[dex_c[db[0][0].strip()]]
        hp, atk, df, spd, spc = (int(x) for x in db[1])
        t = [type_name[x.strip()] for x in db[2]]
        pics = [x.strip() for x in next(s for s in stmts if s.startswith("dw "))[3:].split(",")]
        lv1 = [x.strip() for x in db[5] if x.strip() != "NO_MOVE"]
        tmhm = [x.strip() for x in next(s for s in stmts if s.split()[0] == "tmhm")[4:].split(",") if x.strip()]  # Magikarp: none
        i = species[sp]
        cat, (ft, inch), wt, far = None, (0, 0), 0, None
        for l in dex_entry[dex_ptr[i - 1]]:
            if args(l, "db") and '"' in l:
                cat = proper(quoted([l])[0])
            elif args(l, "db"):
                ft, inch = (int(x) for x in args(l, "db"))
            elif args(l, "dw"):
                wt = value(args(l, "dw")[0])
            elif args(l, "text_far"):
                far = args(l, "text_far")[0]
        evo, lv, on = [], [[1, mkey[m]] for m in lv1], "evo"
        for l in evo_body[evo_ptr[i - 1]]:
            a = args(l, "db")
            if not a:
                continue
            if a == ["0"]:
                on = "lv" if on == "evo" else "end"
            elif on == "evo":
                evo.append(a)
            elif on == "lv":
                lv.append([int(a[0]), mkey[a[1]]])
        e = {"k": sp.lower(), "n": name[sp], "no": no[sp], "rn": 0, "mg": 0, "tg": "",
             "s": [hp, atk, df, spc, spc, spd], "ev": [0] * 6, "t": list(dict.fromkeys(t)),
             "ca": value(db[3][0]), "ex": value(db[4][0]), "gr": growth[db[6][0].strip()],
             "cat": cat, "h": round((ft * 12 + inch) * 0.254), "w": round(wt * 0.45359237),  # feet/inches, 0.1 lb -> dm, hg
             "tx": text(quoted(dex_text[far]), "."),  # `dex` ends the text with a period
             "lv": lv,
             "tm": [[tm_label[m], mkey[m]] for m in sorted(tmhm, key=lambda m: (tm_label[m][:2] == "HM", tm_label[m]))]}
        DX.append(e)
        for a in evo:
            if a[0] not in ("EVOLVE_LEVEL", "EVOLVE_ITEM", "EVOLVE_TRADE"):
                print(f"{sp}: skipped {a} in its evolutions, not an evolution method (a stray learnset line in the source)")
                continue
            how = f"Lv. {a[1]}" if a[0] == "EVOLVE_LEVEL" else f"Use {item_names[item_c[a[1]] - 1]}" if a[0] == "EVOLVE_ITEM" else "Trade"
            EDGES.append({"a": e["k"], "b": spec(a[-1]).lower(), "t": how, "mg": 0})

        # sprites: front and back in the Pokémon's GBC palette (MonsterPalettes by dex number, as the game shows it)
        white, light, dark, black = gbc[mon_pal[no[sp]]]
        SPR[e["k"]] = [len(IM), len(IM) + 1, None]
        for label in pics:
            _, _, rows = shades(os.path.join(SRC, pic_file[label]))
            IM.append(base64.b64encode(recolor(P.png(rows, light, dark), black)).decode())
    DX.sort(key=lambda e: e["no"])
    display = {k: name[k] for k in species}

    # ---------- maps ----------
    map_c = consts("constants/map_constants.asm")
    by_id = {}
    for k, v in map_c.items():  # the map, not a later const list in the same file (Static Yellow's FLYLOC_*)
        by_id.setdefault(v, k)
    dims = {a[0]: (int(a[1]), int(a[2])) for a in (args(l, "map_const") for l in lines("constants/map_constants.asm")) if a and len(a) == 3}
    first_indoor = consts("constants/map_constants.asm", True)["FIRST_INDOOR_MAP"]
    num_city = consts("constants/map_constants.asm", True)["NUM_CITY_MAPS"]
    maps, label_of = {}, {}
    for l in lines("maps.asm"):
        m = re.match(r'INCLUDE "data/maps/headers/(\w+)\.asm"', l)
        if m:
            hdr = lines(f"data/maps/headers/{m.group(1)}.asm")
            a = next(args(x, "map_header") for x in hdr if args(x, "map_header"))
            maps[a[1]] = {"label": a[0], "tileset": a[2],
                          "conns": [(c[0], c[2], value(c[3])) for c in (args(x, "connection") for x in hdr) if c]}
            label_of[a[0]] = a[1]
    blk, pending = {}, []
    for l in lines("maps.asm"):  # labels in a row share the next INCBIN
        pending += re.findall(r"^(\w+)_Blocks:", l)
        m = re.search(r'INCBIN "(maps/[^"]+)"', l)
        if m:
            blk.update((x, m.group(1)) for x in pending)
            pending = []
    for c, mp in maps.items():
        mp["blk"] = blk[mp["label"]]
        mp["id"] = map_c[c]
        obj = lines(f"data/maps/objects/{mp['label']}.asm")
        mp["warps"] = [(int(a[0]), int(a[1]), a[2], int(a[3])) for a in (args(l, "warp_event") for l in obj) if a]
        mp["objects"] = [a for a in (args(l, "object_event") for l in obj) if a]

    # area names: the town map's (ExternalMapEntries for towns and routes, InternalMapEntries for the rest)
    tm_src = labelled("data/maps/town_map_entries.asm")
    names_src = labelled("data/maps/names.asm")
    place = {k: proper(quoted(v)[0]) for k, v in names_src.items() if quoted(v)}
    place_order = list(names_src)
    external = [args(l, "external_map")[2] for l in tm_src["ExternalMapEntries"] if args(l, "external_map")]
    internal = [(map_c[a[0]], a[3]) for a in (args(l, "internal_map") for l in tm_src["InternalMapEntries"]) if a]

    def landmark_label(c):
        i = map_c[c]
        return external[i] if i < first_indoor else next(lbl for top, lbl in internal if i <= top)
    area_of = {c: place[landmark_label(c)] for c in maps}

    def words(s):
        return re.sub(r"[^a-z0-9]", "", s.lower().replace("<pkmn>", "pokemon").replace("#", "poke").replace("poké", "poke"))

    def sub_of(c):
        """A map other than the area's own: its name less the area's ("MT_MOON_B1F" in Mt. Moon is "B1F")."""
        if i_of(c) < first_indoor:
            return ""
        w, lm = c.split("_"), words(quoted(names_src[landmark_label(c)])[0])
        for k in range(len(w), 0, -1):
            if words("".join(w[:k])) == lm:
                w = w[k:]
                break
        return " ".join(x if re.fullmatch(r"B?\d+F", x) else proper(x) for x in w)
    i_of = lambda c: map_c[c]

    # ---------- wild encounters ----------
    # a 0-255 roll picks the first slot whose threshold it is at or under (data/wild/probabilities.asm)
    cuts = [value(args(l, "db")[0]) for l in labelled("data/wild/probabilities.asm")["WildMonEncounterSlotChances"] if args(l, "db")]
    slots = [(b - a) * 100 / 256 for a, b in zip([-1] + cuts, cuts)]
    assert len(slots) == 10 and sum(slots) == 100, slots

    def table(entries):
        """[(species, rate, level)] -> ROMDocs entries, one per species (rates summed, levels spanned)."""
        out = {}
        for sp, rate, lo in entries:
            n = display[sp]
            if n in out:
                out[n][1] += rate
                out[n][2] = (min(out[n][2][0], lo), max(out[n][2][1], lo))
            else:
                out[n] = [n, rate, (lo, lo)]
        return [[n, round(r, 1) if round(r, 1) != int(r) else int(r), f"L{a}" if a == b else f"L{a}-{b}"] for n, r, (a, b) in out.values()]

    rows = {}

    def add(c, row):
        rows.setdefault(c, []).append(row)
    wild_ptr = [args(l, "dw")[0] for l in labelled("data/wild/grass_water.asm")["WildDataPointers"] if args(l, "dw")]
    wild = {}
    for f in (x for x in included if x.startswith("data/wild/maps/")):
        for label, src in labelled(f).items():
            part = None
            for l in src:
                a = re.match(r"\s*def_(grass|water)_wildmons", l)
                if a:
                    part = a.group(1)
                    wild.setdefault(label, {})[part] = []
                elif part and args(l, "db"):
                    lv, sp = args(l, "db")
                    wild[label][part].append((sp, int(lv)))
    surf_maps = set()
    for i, label in enumerate(wild_ptr):
        c = by_id.get(i)
        if c not in maps:
            continue
        for part, entries in wild.get(label, {}).items():
            if entries:
                assert len(entries) == 10, (label, part)
                t = table([(sp, r, lv) for (sp, lv), r in zip(entries, slots)])
                add(c, {"sub": "", "m": "Walk" if part == "grass" else "Surf", "hm": "None" if part == "grass" else "Surf", "d": t, "n": "same"})
                if part == "water":
                    surf_maps.add(c)

    # fishing (engine/items/item_effects.asm): Old and Good Rod bite half the time and pick one of two Pokémon evenly,
    # anywhere; the Super Rod picks from the map's four slots by the thresholds in engine/items/super_rod.asm
    if "OldRodData:" in "\n".join(lines("data/wild/old_rod.asm")):
        # Static Yellow: every rod has its own groups by map (`dbw MAP, .Group`; `.Group: db count` then `db level,
        # species`); ReadSuperRodData bites 3 times in 4, then picks one of the group's entries evenly
        rods = []
        for rod_name, f in (("OLD ROD", "old_rod"), ("GOOD ROD", "good_rod"), ("SUPER ROD", "super_rod")):
            by_map, groups, cur = {}, {}, None
            for l in lines(f"data/wild/{f}.asm"):
                m = re.match(r"\s*(\.\w+):", l)
                if m:
                    cur = groups.setdefault(m.group(1), [])
                elif args(l, "dbw"):
                    by_map[args(l, "dbw")[0]] = args(l, "dbw")[1]
                elif cur is not None and args(l, "db") and len(args(l, "db")) == 2:
                    cur.append((args(l, "db")[1], int(args(l, "db")[0])))
            rods.append((rod_name, {c: [(sp, 100 / len(groups[g]), lv) for sp, lv in groups[g]] for c, g in by_map.items()}))
        for c in sorted({c for _, t in rods for c in t}, key=lambda c: map_c[c]):
            if c in maps:
                fish = [[n, table(t[c])] for n, t in rods if c in t]
                add(c, {"sub": "", "m": "Fish", "hm": " / ".join(n.title()[:-4] for n, _ in fish) + " Rod", "d": {"fish": fish}, "n": "same"})
    else:
        rod = lambda f: [(a[1], 50, int(a[0])) for a in (args(l, "db") for l in lines(f)) if a]
        old, good = rod("data/wild/old_rod.asm"), rod("data/wild/good_rod.asm")
        cuts = [int(x, 16) for x in re.findall(r"cp \$(\w+)", "\n".join(labelled("engine/items/super_rod.asm")["GenerateRandomFishingEncounter"]))]
        super_slots = [(b - a) * 100 / 256 for a, b in zip([0] + cuts, cuts + [256])]
        super_rod = {}
        for l in labelled("data/wild/super_rod.asm")["SuperRodFishingSlots"]:
            a = args(l, "db")
            if a and len(a) == 9:
                super_rod[a[0]] = [(a[1 + 2 * j], super_slots[j], int(a[2 + 2 * j])) for j in range(4)]
        for c in sorted(set(super_rod) | surf_maps, key=lambda c: map_c[c]):
            if c in maps:
                fish = [["OLD ROD", table(old)], ["GOOD ROD", table(good)]] + ([["SUPER ROD", table(super_rod[c])]] if c in super_rod else [])
                add(c, {"sub": "", "m": "Fish", "hm": "Old / Good / Super Rod", "d": {"fish": fish}, "n": "same"})

    # ---------- scripts: who says what (text pointers), gifts, one-time battles, marts ----------
    script_files = {}
    for f in sorted(x for x in included if x.startswith("scripts/")):
        lbl = re.sub(r"_\d+$", "", os.path.basename(f)[:-4])
        if lbl in label_of:
            script_files.setdefault(label_of[lbl], []).append(f)

    def text_spot(c, label):
        """(x, y) of the person whose text is `label` or reaches it (farcall / call / jp), or None."""
        mp, texts, bodies = maps[c], {}, {}
        for f in script_files.get(c, []):
            bodies.update(labelled(f))
            for l in lines(f):
                a = args(l, "dw_const")
                if a and len(a) == 2:
                    texts.setdefault(a[0], a[1])
        for t, const in texts.items():
            if t == label or any(re.search(r"\b(?:farcall|callfar|call|jp|jr)\s+" + label + r"\b", code(l)) for l in bodies.get(t, [])):
                for o in mp["objects"]:
                    if o[5] == const:
                        return int(o[0]), int(o[1])
        return None

    gifts, statics = [], []  # (map, script label, item / species, quantity / level, note)
    for c, files in script_files.items():
        for f in files:
            for label, src in labelled(f).items():
                src = [code(l) for l in src]
                for j, l in enumerate(src):
                    near = src[max(0, j - 8):j]
                    if l == "ldh [hOaksAideRewardItem], a" and near[-1].startswith("ld a, "):  # engine/events/oaks_aide.asm
                        need = next((src[k - 1][6:] for k in range(j - 1, max(0, j - 8), -1) if src[k] == "ldh [hOaksAideRequirement], a"), "?")
                        gifts.append((c, label, near[-1][6:], 1, f"Oak's aide, for {need} Pokémon owned"))
                    if l in ("call GiveItem", "call GivePokemon"):
                        a = next((args(x, "lb") for x in reversed(near) if args(x, "lb")), None)
                        if a and a[0] == "bc":
                            if l == "call GiveItem":
                                gifts.append((c, label, a[1], int(a[2]), f"×{a[2]}" if int(a[2]) > 1 else ""))
                            elif spec(a[1]):
                                statics.append((c, label, spec(a[1]), int(a[2]), "Gift"))
                    elif l in ("ld [wCurOpponent], a", "call AddPartyMon"):
                        x = next((x[6:] for x in reversed(near) if x.startswith("ld a, ")), "")
                        sp = spec(x) if x != "RESTLESS_SOUL" else None  # Pokémon Tower's ghost Marowak: not a catch
                        lvl = next((src[k - 1][6:] for k in range(max(1, j - 8), min(len(src), j + 4))
                                    if src[k] == "ld [wCurEnemyLVL], a" and src[k - 1].startswith("ld a, ")), None)
                        scripted = any("wBattleType" in x for x in src[max(0, j - 8):j + 4])  # the catching demos
                        if sp and lvl and lvl.isdigit() and not scripted:
                            statics.append((c, label, sp, int(lvl), "Gift" if l == "call AddPartyMon" else "One-time battle"))
    for c, mp in maps.items():
        for o in mp["objects"]:
            if len(o) == 8 and spec(o[6]):
                statics.append((c, None, spec(o[6]), int(o[7]), "One-time battle"))

    # Celadon's prize corner (data/events/prizes.asm, levels in prize_mon_levels.asm)
    prizes = labelled("data/events/prizes.asm")
    prize_lv = {a[0]: int(a[1]) for a in (args(l, "db") for l in lines("data/events/prize_mon_levels.asm")) if a and len(a) == 2}
    prize_items = []
    for ent, cost in (args(l, "dw") for l in prizes["PrizeDifferentMenuPtrs"] if args(l, "dw")):
        what = [args(l, "db")[0] for l in prizes[ent] if args(l, "db") and '"' not in l]
        coins = [int(args(l, "bcd2")[0]) for l in prizes[cost] if args(l, "bcd2")]
        for w, n in zip(what, coins):
            if spec(w):
                statics.append(("GAME_CORNER_PRIZE_ROOM", None, spec(w), prize_lv[w], f"Prize Corner · {n:,} coins"))
            else:
                prize_items.append((w, f"{n:,} coins"))

    for c, label, sp, lvl, note in statics:
        st = next((r for r in rows.get(c, []) if r["m"] == "Static"), None)
        if not st:
            add(c, {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"})
            st = rows[c][-1]
        if [display[sp], f"L{lvl}", note] not in st["d"]:
            st["d"].append([display[sp], f"L{lvl}", note])

    # areas: one per town-map name, in the game's name order; a map other than the area's own is its "sub"
    areas = {}
    for c in sorted(rows, key=lambda c: (place_order.index(landmark_label(c)), map_c[c])):
        lbl = landmark_label(c)
        kind = "city" if lbl in external[:num_city] else "land" if lbl in external else "cave"
        area = areas.setdefault(lbl, {"name": place[lbl], "kind": kind, "rows": []})
        for r in rows[c]:
            r["sub"] = " ".join(x for x in (sub_of(c), r["sub"]) if x)
            area["rows"].append(r)
    DATA = list(areas.values())
    for a in DATA:
        if a["kind"] != "city" and all(r["m"] in ("Surf", "Fish") for r in a["rows"]):
            a["kind"] = "water"
    area_index = {a["name"]: i for i, a in enumerate(DATA)}

    # ---------- items ----------
    prices = [int(args(l, "bcd3")[0]) for l in labelled("data/items/prices.asm")["ItemPrices"] if args(l, "bcd3")]
    tm_prices = [int(args(l, "nybble")[0]) * 1000 for l in lines("data/items/tm_prices.asm") if args(l, "nybble")]
    key_flags = [args(l, "dbit")[0] == "TRUE" for l in labelled("data/items/key_items.asm")["KeyItemFlags"] if args(l, "dbit")]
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
        if 0 < v <= num_items and item_names[v - 1] != "?????" and not c.endswith("BADGE") and not re.fullmatch(r"ITEM_\w\w", c):  # unused slots
            add_item(c, c.lower().replace("_", "-"), item_names[v - 1], 1 if key_flags[v - 1] else 0, item_desc(v - 1), prices[v - 1])
    for i, mv in enumerate(tms, 1):
        add_item("TM_" + mv, f"tm{i:02d}", f"TM{i:02d} {mname[mv]}", 2, tm_desc[mv], tm_prices[i - 1], mkey[mv])
    for i, mv in enumerate(hms, 1):
        add_item("HM_" + mv, f"hm{i:02d}", f"HM{i:02d} {mname[mv]}", 2, hm_desc[mv], 0, mkey[mv])

    unknown = set()

    def found(item, c, how, note=""):
        it = ikey.get(item)
        if it is None or c not in maps:
            unknown.add(item)
            return False
        place_ = [area_of[c], area_index.get(area_of[c], -1), how, note]
        if how != "s" or place_ not in it["loc"]:
            it["loc"].append(place_)
        return True
    hidden = {}
    hid_src = labelled("data/events/hidden_objects.asm")
    for l in hid_src["HiddenObjectMaps"]:
        a = args(l, "dbw")
        if a and a[0] in maps:
            for h in (args(x, "hidden_object") for x in hid_src[a[1]]):
                if h and h[3] == "HiddenItems":
                    hidden.setdefault(a[0], []).append((int(h[0]), int(h[1]), h[2]))
    marts = []  # (map, label, [items])
    for c, files in script_files.items():
        for f in files:
            for label, src in labelled(f).items():
                for l in src:
                    a = args(l, "script_mart")
                    if a:
                        marts.append((c, label, list(dict.fromkeys(a))))
    for c in sorted(maps, key=lambda c: map_c[c]):
        mp = maps[c]
        for o in mp["objects"]:
            if len(o) == 7 and o[6] != "0":  # 0: a person, not an item ball
                found(o[6], c, "g")
        for x, y, item in hidden.get(c, []):
            found(item, c, "h")
    for c, label, item, qty, note in gifts:
        found(item, c, "n", note)
    for c, label, items in marts:
        for item in items:
            found(item, c, "s", f"¥{ikey[item].get('pr', 0):,}" if item in ikey else "")
    for item, note in prize_items:
        found(item, "GAME_CORNER_PRIZE_ROOM", "s", note)
    if unknown:
        print("items placed in maps but not in the item tables:", sorted(unknown))

    ATLASDATA, ATLASIMGS = atlas(maps, map_c, dims, first_indoor, num_city, gbc, area_of, sub_of, rows, hidden, gifts,
                                 statics, ikey, display, spec, text_spot)
    # the item finder: a hidden item is picked up once bit i of wObtainedHiddenItemsFlags is set, i its place in
    # HiddenItemCoords (hidden_item map, x, y); the flags' address is import_romdocs.FLAGS_AT's, from the .sym
    order = [a for a in (args(l, "hidden_item") for l in lines("data/events/hidden_item_coords.asm")) if a and len(a) == 3]
    index = {}
    for i, (mc, x, y) in enumerate(order):
        index.setdefault((map_c[mc], int(x), int(y)), i)
    for mp in ATLASDATA["maps"]:
        for pin in mp["pins"]:
            if pin[0] == "item" and pin[5] == "h":
                f = index.get((mp["rom"][0], (pin[1] - STEP // 2) // STEP, (pin[2] - STEP // 2) // STEP))
                if f is not None:
                    pin.append(f)
    return {"DX": DX, "DATA": DATA, "ATLASDATA": ATLASDATA, "ATLASIMGS": ATLASIMGS, "MV": MV, "EDGES": EDGES, "SPR": SPR,
            "IM": IM, "PL": [], "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
            "ITEMS": ITEMS, "ITCATS": ITCATS, "ITIMG": [], "DAYPARTS": [], "HACKNAME": HACKS[HACK]["name"], "REGION": "",
            "KINDL": KINDL, "METHODS": METHODS, "CREDIT": CREDIT, "PACKDATE": PACKDATE, "PACKREV": PACKREV}


# ---------- the Atlas ----------

def atlas(maps, map_c, dims, first_indoor, num_city, gbc, area_of, sub_of, rows, hidden, gifts, statics, ikey, display, spec, text_spot):
    """(ATLASDATA, ATLASIMGS) as pc_atlas.build makes them: every map drawn from its blockset and tiles in the GBC
    palette SetPal_Overworld picks, the towns and routes placed on one Kanto overview by their connections, and pins."""
    ts_c = consts("constants/tileset_constants.asm")
    ts_labels = [args(l, "tileset")[0] for l in labelled("data/tilesets/tileset_headers.asm")["Tilesets"] if args(l, "tileset")]
    files, pending = {}, []
    for l in lines("gfx/tilesets.asm"):
        pending += re.findall(r"^(\w+)::", l)
        m = re.search(r'INCBIN "([^"]+)"', l)
        if m:
            files.update((x, m.group(1)) for x in pending)
            pending = []
    keep = sorted((c for c in maps if dims[c][0] and os.path.isfile(os.path.join(SRC, maps[c]["blk"]))), key=lambda c: map_c[c])
    ids = {c: i for i, c in enumerate(keep)}

    # where an indoor map is: wLastMap, the outdoor map whose warps lead in (through other indoor maps if need be)
    into = {}
    for c in keep:
        for _, _, dest, _ in maps[c]["warps"]:
            into.setdefault(dest, []).append(c)

    @functools.lru_cache(maxsize=None)
    def outside(c, seen=()):
        if map_c[c] < first_indoor:
            return c
        for o in into.get(c, []):
            if o not in seen:
                r = outside(o, seen + (c,))
                if r:
                    return r
        return None

    def palette(c):
        """SetPal_Overworld: 4 colours of the GBC base palette for this map."""
        i, ts = map_c[c], maps[c]["tileset"]
        if ts == "CEMETERY":
            return gbc["PAL_GREYMON"]
        if ts == "CAVERN" or map_c["CERULEAN_CAVE_2F"] <= i <= map_c["CERULEAN_CAVE_1F"] or c == "BRUNOS_ROOM":
            return gbc["PAL_CYANMON"] if c.startswith("SEAFOAM_ISLANDS") else gbc["PAL_CAVE"]
        if c == "LORELEIS_ROOM":
            return gbc["PAL_PALLET"]  # xor a, then the town path's inc a: palette 1
        if c in ("TRADE_CENTER", "COLOSSEUM"):
            return gbc["PAL_GREYMON"]
        o = map_c[outside(c) or c] if i >= first_indoor else i
        return gbc[o + 1] if o < num_city else gbc["PAL_ROUTE"]  # a town's palette is its map id + 1

    @functools.lru_cache(maxsize=None)
    def tiles(path):
        _, h, px = shades(os.path.join(SRC, path.replace(".2bpp", ".png")))
        return [[px[ty * 8 + y][tx * 8:tx * 8 + 8] for y in range(8)] for ty in range(h // 8) for tx in range(16)]

    def render(c):
        (w, h), mp = dims[c], maps[c]
        label = ts_labels[ts_c[mp["tileset"]]]
        gfx, bst = tiles(files[label + "_GFX"]), open(os.path.join(SRC, files[label + "_Block"]), "rb").read()
        pal = palette(c)
        # UndergroundPathNorthSouth.blk is 4 blocks short (the game reads on into the next data): drawn as block 0
        blocks = open(os.path.join(SRC, mp["blk"]), "rb").read().ljust(w * h, b"\0")
        cache = {}

        def block(b):
            if b not in cache:
                ts = [gfx[t] if t < len(gfx) else [[3] * 8] * 8 for t in bst[b * 16:b * 16 + 16]]
                cache[b] = [b"".join(pal[3 - v] for tx in range(4) for v in ts[ty * 4 + tx][y]) for ty in range(4) for y in range(8)]
            return cache[b]
        out = []
        for by in range(h):
            row = [block(blocks[by * w + bx]) for bx in range(w)]
            out += [b"".join(r[y] for r in row) for y in range(BLOCK)]
        return w * BLOCK, h * BLOCK, b"".join(out)

    def title(c):
        return area_of[c] + (" · " + sub_of(c) if sub_of(c) else "")

    # trainers: parties by class and number; portraits in PAL_MEWMON (DeterminePaletteID of species 0)
    class_c = consts("constants/trainer_constants.asm")
    class_names = [proper(s) for s in quoted(labelled("data/trainers/names.asm")["TrainerNames"])]
    party_src = labelled("data/trainers/parties.asm")
    party_ptr = [args(l, "dw")[0] for l in party_src["TrainerDataPointers"] if args(l, "dw")]
    pic_ptr = [args(l, "pic_money")[0] for l in labelled("data/trainers/pic_pointers_money.asm")["TrainerPicAndMoneyPointers"] if args(l, "pic_money")]
    pic_file = pic_files()
    trainers, portraits, portrait_of, trainer_of = [], [], {}, {}

    def parties(cls):
        out, cur = [], []
        for l in party_src[party_ptr[class_c[cls] - 1]]:
            a = args(l, "db")
            for x in a or []:
                if x == "0":
                    out.append(cur)
                    cur = []
                else:
                    cur.append(x)
        return out

    def trainer(cls, n):
        cls = cls[4:]
        if (cls, n) not in trainer_of:
            ps = parties(cls)
            if not 0 < n <= len(ps):
                return None, None
            p = ps[n - 1]
            mons = [[display[spec(s)], str(value(lv))] for lv, s in zip(p[1::2], p[2::2])] if p[0] == "$FF" else \
                [[display[spec(s)], str(value(p[0]))] for s in p[1:]]
            i = class_c[cls] - 1
            if cls not in portrait_of:
                path = pic_file.get(pic_ptr[i])
                portrait_of[cls] = None
                if path and os.path.isfile(os.path.join(SRC, path)):
                    _, _, px = shades(os.path.join(SRC, path))
                    _, light, dark, black = gbc["PAL_MEWMON"]
                    portraits.append(base64.b64encode(recolor(P.png(px, light, dark), black)).decode())
                    portrait_of[cls] = len(portraits) - 1
            trainers.append({"mons": mons, "pic": portrait_of[cls]})
            trainer_of[(cls, n)] = len(trainers) - 1
        name = class_names[class_c[cls] - 1]
        return ("Rival" if re.fullmatch(r"Rival\d", name) else name), trainer_of[(cls, n)]

    at = lambda x, y: (int(x) * STEP + STEP // 2, int(y) * STEP + STEP // 2)
    gift_at = {}
    for c, label, item, qty, note in gifts:
        gift_at.setdefault(c, []).append((text_spot(c, label), item, note))
    static_at = {}
    for c, label, sp, lvl, note in statics:
        if label:
            static_at.setdefault(c, []).append((text_spot(c, label), sp, lvl, note))

    pin_count, out_maps = {}, []
    for c in keep:
        mp, pins = maps[c], []

        def item_pin(x, y, item, how, note=""):
            if item in ikey:
                pins.append(["item", *at(x, y), ikey[item]["k"], [], how, note])
        for x, y, dest, n in mp["warps"]:
            if dest == "LAST_MAP":
                dest = next((o for o in into.get(c, []) if o in ids), None)
            if dest not in ids:
                continue
            px, py = at(x, y)
            if any(p[0] == "warp" and p[4][0] == ids[dest] and abs(p[1] - px) + abs(p[2] - py) <= 2 * STEP for p in pins):
                continue  # a two-tile doorway is one entrance
            tw = maps[dest]["warps"][n - 1] if 0 < n <= len(maps[dest]["warps"]) else None
            pins.append(["warp", px, py, title(dest), [ids[dest]] + (list(at(tw[0], tw[1])) if tw else []), "Entrance"])
        for o in mp["objects"]:
            if len(o) == 7:
                item_pin(o[0], o[1], o[6], "g")
            elif len(o) == 8 and o[6].startswith("OPP_"):
                name, tr = trainer(o[6], value(o[7]))
                if name:
                    pins.append(["trainer", *at(o[0], o[1]), name, [], "Trainer battle", tr])
            elif len(o) == 8 and spec(o[6]):
                pins.append(["pokemon", *at(o[0], o[1]), display[spec(o[6])], [], f"One-time battle · Lv. {o[7]}"])
        for x, y, item in hidden.get(c, []):
            item_pin(x, y, item, "h")
        for spot, item, note in gift_at.get(c, []):
            if spot:
                item_pin(*spot, item, "n", note)
        for spot, sp, lvl, note in static_at.get(c, []):
            if spot:
                pins.append(["pokemon", *at(*spot), display[sp], [], f"{note} · Lv. {lvl}"])
        for p in pins:
            pin_count[p[0]] = pin_count.get(p[0], 0) + 1
        w, h = dims[c]
        m = {"id": ids[c], "key": c, "rom": [maps[c]["id"]], "name": area_of[c], "w": w * BLOCK, "h": h * BLOCK, "crop": [0, 0], "part": 0,
             "links": [[DIRS[d], title(t), [ids[t]]] for d, t, _ in mp["conns"] if t in ids],
             "wl": 1 if c in rows else 0, "pins": pins, "im": ids[c]}
        if sub_of(c):
            m["roomLabel"] = sub_of(c)
        out_maps.append(m)
    for m in out_maps:
        if m["wl"] and sum(1 for x in out_maps if x["name"] == m["name"] and x["wl"]) > 1:
            m["ws"] = list(dict.fromkeys(r["sub"] for r in rows[m["key"]]))

    # the overview: towns and routes placed by their connections (offsets in blocks, as the connection macro takes them)
    outdoor = [c for c in keep if map_c[c] < first_indoor]
    pos, todo = {outdoor[0]: (0, 0)}, [outdoor[0]]
    while todo:
        a = todo.pop()
        (aw, ah) = dims[a]
        for d, t, off in maps[a]["conns"]:
            if t in pos or t not in outdoor:
                continue
            tw, th = dims[t]
            dx, dy = {"north": (off, -th), "south": (off, ah), "west": (-tw, off), "east": (aw, off)}[d]
            pos[t] = (pos[a][0] + dx, pos[a][1] + dy)
            todo.append(t)
    x0, y0 = min(p[0] for p in pos.values()), min(p[1] for p in pos.values())
    for m in out_maps:
        if m["key"] in pos:
            m["world"] = [(pos[m["key"]][0] - x0) * BLOCK, (pos[m["key"]][1] - y0) * BLOCK]
            m["region"] = "Kanto"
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
    print(f"atlas: {len(out_maps)} maps ({len(pos)} on the Kanto overview), pins {pin_count}, {len(trainers)} trainers, "
          f"{len(portraits)} portraits, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures")
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": other}, imgs


def check(c):
    """Self-check against facts read by hand from the V1.0.10 source."""
    pika = next(e for e in c["DX"] if e["k"] == "pikachu")
    # data/pokemon/base_stats/pikachu.asm: 60 55 50 90 70 (hp atk def spd spc), Electric, catch 190, exp 82
    assert pika["no"] == 25 and pika["t"] == ["electric"] and pika["s"] == [60, 55, 50, 70, 70, 90], pika["s"]
    assert pika["ca"] == 190 and pika["ex"] == 82 and pika["gr"] == "Medium Fast" and pika["cat"] == "Mouse"
    assert pika["h"] == 4 and pika["w"] == 59, (pika["h"], pika["w"])  # 1'4", 13.0 lb
    assert [1, "m83"] in pika["lv"] and ["HM05", "m147"] in pika["tm"], pika["lv"]  # Thundershock at 1; HM05 Flash
    assert len(c["DX"]) == 151 and [e["no"] for e in c["DX"]] == list(range(1, 152))
    assert {"a": "pikachu", "b": "raichu", "t": "Use Thunderstone", "mg": 0} in c["EDGES"], [e for e in c["EDGES"] if e["a"] == "pikachu"]
    assert {"a": "kadabra", "b": "alakazam", "t": "Lv. 42", "mg": 0} in c["EDGES"]  # a trade evolution made a level one
    assert c["MV"]["m83"]["n"] == "Thundershock" and c["MV"]["m83"]["k"] == "s"
    lick = next(m for m in c["MV"].values() if m["n"] == "Lick")
    assert lick["t"] == "ghost" and lick["k"] == "s"  # this hack puts Ghost on the special side
    tm01 = next(i for i in c["ITEMS"] if i["k"] == "tm01")
    assert tm01["n"] == "TM01 Mega Punch" and c["MV"][tm01["mv"]]["n"] == "Mega Punch" and tm01["pr"] == 3000, tm01
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    walk = next(r for r in r1["rows"] if r["m"] == "Walk")["d"]
    # data/wild/maps/Route1.asm by the slot chances 51 51 39 25 25 25 13 13 11 3 (/256): Pidgey in slots 0 1 4 5 6
    assert walk == [["Pidgey", 64.5, "L2-5"], ["Rattata", 30.1, "L2-4"], ["Spearow", 5.5, "L5-6"]], walk
    for a in c["DATA"]:
        for r in a["rows"]:
            for t in ([r["d"]] if isinstance(r["d"], list) else [x for _, x in r["d"]["fish"]]):
                if r["m"] != "Static":
                    assert abs(sum(e[1] for e in t) - 100) < 0.6, (a["name"], r, t)
    potion = next(i for i in c["ITEMS"] if i["k"] == "potion")
    assert ["Viridian Forest", next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Viridian Forest"), "h", ""] in potion["loc"]
    assert any(l[0] == "Viridian City" and l[2] == "s" for l in potion["loc"]), potion["loc"]
    atlas = {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}
    pallet, r1m = atlas[("Pallet Town", None)], atlas[("Route 1", None)]
    assert (pallet["w"], pallet["h"]) == (10 * 32, 9 * 32) and r1m["world"][1] + r1m["h"] == pallet["world"][1]  # Route 1 north, offset 0
    assert r1m["world"][0] == pallet["world"][0]
    vf = atlas[("Viridian Forest", None)]
    assert ["item", 1 * 16 + 8, 18 * 16 + 8, "potion", [], "h", ""] in [p[:7] for p in vf["pins"]]  # hidden_object 1, 18, POTION; then its flag
    assert any(p[0] == "trainer" and p[3] == "Bug Catcher" for p in vf["pins"])
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert len(c["ATLASIMGS"]) == len(atlas) and not c["PL"]


def check_staticyellow(c):
    """Self-check against facts read by hand from the v1.6.5 source."""
    dx = {e["k"]: e for e in c["DX"]}
    assert len(c["DX"]) == 151 and [e["no"] for e in c["DX"]] == list(range(1, 152))
    pika = dx["pikachu"]  # data/pokemon/base_stats/pikachu.asm: 60 55 50 90 70 (hp atk def spd spc), catch 190, exp 82
    assert pika["s"] == [60, 55, 50, 70, 70, 90] and pika["t"] == ["electric"] and pika["ca"] == 190 and pika["ex"] == 82, pika
    assert pika["lv"][:2] == [[1, "m83"], [1, "m44"]] and ["HM03", "m56"] in pika["tm"], (pika["lv"], pika["tm"])  # Surf by HM03
    # evos_moves.asm: Kadabra keeps EVOLVE_TRADE and gains EVOLVE_LEVEL 44
    assert [e["t"] for e in c["EDGES"] if e["a"] == "kadabra"] == ["Trade", "Lv. 44"]
    tm01 = next(i for i in c["ITEMS"] if i["k"] == "tm01")
    assert tm01["n"] == "TM01 Mega Punch" and tm01["pr"] == 3000, tm01
    area = {a["name"]: a for a in c["DATA"]}
    # data/wild/maps/Route1.asm by the slot chances 51 51 39 25 25 25 13 13 11 3 (/256): Pidgey in slots 0 1 4 5 6
    walk = next(r for r in area["Route 1"]["rows"] if r["m"] == "Walk")["d"]
    assert walk == [["Pidgey", 64.5, "L2-5"], ["Rattata", 25, "L2-3"], ["Spearow", 10.5, "L4-6"]], walk
    # data/wild/*_rod.asm: Pallet Town's groups (old .Group1: Magikarp 5, Poliwag 5; super .Group1: Staryu 10 twice,
    # Tentacool 10, Slowpoke 20), each entry equally likely
    fish = dict(next(r for r in area["Pallet Town"]["rows"] if r["m"] == "Fish")["d"]["fish"])
    assert fish["OLD ROD"] == [["Magikarp", 50, "L5"], ["Poliwag", 50, "L5"]], fish
    assert fish["SUPER ROD"] == [["Staryu", 50, "L10"], ["Tentacool", 25, "L10"], ["Slowpoke", 25, "L20"]], fish
    # CeruleanCaveB1F: object_event 3, 13, SPRITE_MEW, ..., MEW, 70
    assert any(["Mew", "L70", "One-time battle"] in r["d"] for r in area["Cerulean Cave"]["rows"] if r["m"] == "Static")
    for a in c["DATA"]:
        for r in a["rows"]:
            for t in ([r["d"]] if isinstance(r["d"], list) else [x for _, x in r["d"]["fish"]]):
                if r["m"] != "Static":
                    assert abs(sum(e[1] for e in t) - 100) < 0.6, (a["name"], r, t)
    atlas = {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}
    pallet, r1m = atlas[("Pallet Town", None)], atlas[("Route 1", None)]
    assert r1m["world"][1] + r1m["h"] == pallet["world"][1] and r1m["world"][0] == pallet["world"][0]  # Route 1 north, offset 0
    vf = atlas[("Viridian Forest", None)]
    assert ["item", 1 * 16 + 8, 18 * 16 + 8, "potion", [], "h", ""] in [p[:7] for p in vf["pins"]]  # hidden_object 1, 18, POTION; then its flag
    assert ["item", 25 * 16 + 8, 11 * 16 + 8, "potion", [], "g", ""] in vf["pins"]  # object_event 25, 11, ... POTION
    assert any(p[0] == "trainer" and p[3] == "Bug Catcher" for p in vf["pins"])
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert len(c["ATLASIMGS"]) == len(atlas) and not c["PL"]
    print("  checks passed")


def main(args):
    global HACK, SRC, SLUG, CREDIT, PACKDATE, PACKREV
    if args[:1] and args[0] not in HACKS or len(args) > 1:
        sys.exit(__doc__)
    HACK = args[0] if args else HACK
    SRC = os.path.join(ROOT, "data-src", HACK)
    SLUG, CREDIT, PACKDATE, PACKREV = (HACKS[HACK][k] for k in ("slug", "credit", "date", "rev"))
    c = build()
    check(c) if HACK == "yellowlegacy" else globals()["check_" + HACK](c)
    import_romdocs.import_guide(SLUG, {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    rows = sum(len(a["rows"]) for a in c["DATA"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {rows} encounter tables, {len(c['ITEMS'])} items "
          f"({locs} with places), {len(c['SPR'])} sprite sets, {len(c['MV'])} moves, {len(c['EDGES'])} evolutions")


if __name__ == "__main__":
    main(sys.argv[1:])
