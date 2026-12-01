#!/usr/bin/env python3
"""Builds the Polished Crystal guide pack from the game's own source code (github.com/Rangi42/polishedcrystal).

  git clone https://github.com/Rangi42/polishedcrystal.git data-src/polishedcrystal   # once
  git -C data-src/polishedcrystal fetch --depth 1 origin master && git -C data-src/polishedcrystal checkout FETCH_HEAD
  python3 tools/import_pc.py                     # writes data-src/packs/polished-crystal/
  python3 -I tools/make_pack.py data-src/packs/polished-crystal data-src/packs-out

It reads the assembly data files (base stats, learnsets, wild tables, map scripts, marts, pictures...) and builds
the same constants a ROMDocs guide page holds (DX, DATA, MV, EDGES, ITEMS, SPR...), then hands them to
import_romdocs.import_guide, so the pack is laid out exactly like the ROMDocs ones. Read as the standard build
(no FAITHFUL, MONOCHROME, DEBUG...): see BUILD.
"""
import base64, functools, os, re, struct, sys, zlib

import pc_atlas

import import_romdocs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data-src", "polishedcrystal")
SLUG = "polished-crystal"
BUILD = set()  # -D flags of the build the guide describes: none is the standard "polishedcrystal-*.gbc"
CREDIT = ("Pokédex, encounters, items and sprites read from Polished Crystal's source code "
          "(github.com/Rangi42/polishedcrystal, development build f027515) by Rangi42 and contributors.")
PACKDATE = "2026-12-01"
PACKREV = 1  # +1 whenever this script's output changes (1: the Atlas), so installed copies update
REGION_WORD = {"alolan": "Alola", "galarian": "Galar", "hisuian": "Hisui", "paldean": "Paldea",
               "paldean_fire": "Paldea Fire", "paldean_water": "Paldea Water"}
NAME_FIX = {"Dudunsparc": "Dudunsparce"}  # the game's name field holds 10 letters
STATS = ["HP", "Atk", "Def", "SAt", "SDf", "Spe"]  # ROMDocs' order: hp atk def spa spd spe
KIND = {"TOWN": "city", "ROUTE": "land", "ISOLATED": "land", "CAVE": "cave", "DUNGEON": "cave", "INDOOR": "city", "GATE": "land"}
ITCATS = ["Items", "Medicine", "Poké Balls", "TMs & HMs", "Berries", "Key Items", "Apricorns"]  # pockets, then apricorns
KINDL = {"g": "Ground item", "h": "Hidden item", "n": "NPC gift", "s": "Shop", "b": "Fruit tree"}
METHODS = ["Walk", "Surf", "Fish", "Headbutt", "Rock Smash", "Swarm", "Hidden Grotto", "Bug Contest", "Static"]


# ---------- reading the source ----------

def use(src, build=()):
    """Read another checkout of this engine from now on (tools/import_lav.py): its folder and -D flags."""
    global SRC, BUILD
    SRC, BUILD = src, set(build)
    lines.cache_clear()


@functools.lru_cache(maxsize=None)
def lines(rel):
    """A source file's lines as the build sees them: `if DEF(X)` / `if !DEF(X)` blocks kept or dropped by BUILD."""
    out, stack = [], []  # stack: True/False for a DEF test, None for any other `if` (kept as is)
    for line in open(os.path.join(SRC, rel), encoding="utf-8"):
        code = line.split(";")[0].strip()
        m = re.fullmatch(r"if\s+(!?)DEF\((\w+)\)", code)
        if m:
            stack.append((m.group(2) in BUILD) != (m.group(1) == "!"))
            continue
        if re.match(r"if\b", code):
            stack.append(None)
        elif code == "else" and stack:
            if stack[-1] is not None:
                stack[-1] = not stack[-1]
                continue
        elif code == "endc" and stack:
            if stack.pop() is not None:
                continue
        if all(s is not False for s in stack):
            out.append(line.rstrip("\n"))
    return tuple(out)


def code(line):
    """A line without its comment (strings in this data never hold a ';')."""
    return line.split(";")[0].strip()


def args(line, cmd):
    """The comma-separated arguments of `cmd a, b, c` (None if the line isn't that command)."""
    m = re.match(r"\s*" + cmd + r"\s+(.*)", code(line))
    return [a.strip() for a in m.group(1).split(",")] if m else None


def enum(rel, first, stop=None):
    """{NAME: n} of a `const` list: from the `const FIRST` line on, numbered from its const_def (const_skip counts
    too), to the line matching `stop` (default: the list's end, a blank line or a DEF NUM_)."""
    out, n, on = {}, 0, False
    for line in lines(rel):
        c = code(line)
        if not on and c.startswith("const_def"):
            n = value(c.split()[1]) if len(c.split()) > 1 else 0
        on = on or c == "const " + first
        if not on:
            if c.startswith("const ") or c.startswith("const_skip"):
                n += int(c.split()[1]) if c.startswith("const_skip") and len(c.split()) > 1 else 1
            continue
        if re.search(stop, line) if stop else (not c and not line.strip() or c.startswith("DEF NUM_") or c.startswith("const_def")):
            break
        if c.startswith("const_skip"):
            n += int(c.split()[1]) if len(c.split()) > 1 else 1
        elif c.startswith("const "):
            out[c.split()[1]] = n
            n += 1
    return out


def labels(rel, start):
    """The labels a pointer table lists (dw / dba / dr), from `start:` to the next label."""
    out, on = [], False
    for line in lines(rel):
        if re.match(r"^" + start + r":", line):
            on = True
        elif on and re.match(r"^\w+:", line):
            break
        elif on:
            m = re.match(r"\s*(?:dw|dba|dr)\s+(\w+)", line)
            if m:
                out.append(m.group(1))
    return out


def strings(rel):
    """{label: [quoted strings under it]} for a file of texts (descriptions, names, Pokédex entries)."""
    out, cur = {}, None
    for line in lines(rel):
        m = re.match(r"^(\w+):{1,2}(.*)", line)
        if m:
            if cur is None or cur:
                cur = []  # labels written one after another share one text
            out[m.group(1)], line = cur, m.group(2)
        if cur is not None and not line.startswith("SECTION"):
            cur += re.findall(r'"([^"]*)"', code(line))
    return out


def li(rel, start):
    """The `li "..."` list after `start:`."""
    out, on = [], False
    for line in lines(rel):
        if re.match(r"^" + start + r":", line):
            on = True
        elif on and re.match(r"^\w+:", line):
            break
        elif on and re.match(r'\s*li\s+"', line):
            out.append(re.search(r'"([^"]*)"', line).group(1))
    return out


def gb(text):
    """The game's characters as plain text ("#MON": Lavender's capitals)."""
    return text.replace("#MON", "Pokémon").replace("#", "Poké").replace("¯", " ").replace("<BOLDP>", "P").replace("@", "").strip()


def join(parts):
    """Lines of a text box as one sentence: "catch-" + "ing" is "catching"."""
    out = ""
    for p in (gb(p) for p in parts):
        if not p:
            continue
        if out.endswith("-") and p[:1].islower() and p.split()[0].rstrip(".,") not in ("type", "types", "colored", "like", "strike"):
            out = out[:-1] + p
        else:
            out += ("" if not out or out.endswith("-") else " ") + p
    return out


def value(expr):
    """A plain number expression: 70 percent + 1, $ff, 12."""
    e = expr.replace("percent", "* 255 // 100").replace("$", "0x")
    assert re.fullmatch(r"[\dxa-fA-F\s+\-*/()]+", e), expr
    return eval(e, {"__builtins__": {}})


# ---------- pictures ----------

def png_shades(rel):
    """(width, height, rows) of a grayscale PNG, each pixel a shade 0 (black) - 3 (white). An indexed PNG of 4 colours
    (pokecrystal's pictures, tools/import_cl.py) gives 3 - its colour index: rgbgfx keeps the PNG's colour order.
    An 8-bit RGB(A) one (some of Lavender's, tools/import_lav.py) is laid on white and its colours ordered by
    brightness, as rgbgfx orders them (tools/import_yl.py's shades())."""
    data = open(os.path.join(SRC, rel), "rb").read()
    chunks = import_romdocs.png_chunks(data[:data.rindex(b"IEND") + 8])  # some editors write bytes after the end
    w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", dict(chunks)[b"IHDR"])
    assert (ctype in (0, 3) and depth in (1, 2, 4, 8) or ctype in (2, 4, 6) and depth == 8) and inter == 0, rel
    raw = zlib.decompress(b"".join(d for k, d in chunks if k == b"IDAT"))
    bpp = {0: 1, 3: 1, 2: 3, 4: 2, 6: 4}[ctype] if depth == 8 else 1  # bytes per pixel step of the row filter
    stride = (w * depth * bpp + 7) // 8
    prev, rows, i = bytearray(stride), [], 0
    for _ in range(h):
        f, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        for x in range(stride):  # undo the PNG row filter
            a, b, c = line[x - bpp] if x >= bpp else 0, prev[x], prev[x - bpp] if x >= bpp else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = line
        if ctype in (2, 4, 6):
            rows.append(line)
            continue
        top = (1 << depth) - 1
        px = [(line[x * depth // 8] >> (8 - depth - x * depth % 8)) & top for x in range(w)]
        assert ctype == 0 or max(px) <= 3, rel
        rows.append([3 - v if ctype == 3 else v * 3 // top for v in px])
    if ctype in (2, 4, 6):
        def lum(r, x):
            p = r[x * bpp:x * bpp + bpp]
            rgb_, alpha = (p[:3] if ctype != 4 else p[:1] * 3), p[-1] if ctype != 2 else 255
            v = (rgb_[0] * 299 + rgb_[1] * 587 + rgb_[2] * 114) / 1000
            return v * alpha / 255 + 255 * (1 - alpha / 255)
        lums = [[lum(r, x) for x in range(w)] for r in rows]
        levels = sorted({v for r in lums for v in r})
        shade = {v: levels.index(v) for v in levels} if len(levels) == 4 else {v: round(v / 85) for v in levels}
        rows = [[shade[v] for v in r] for r in lums]
    return w, h, rows


def rgb(rel, skip=0, count=None):
    """The RGB lines of a .pal file as 8-bit (r, g, b) bytes."""
    out = [bytes((v << 3) | (v >> 2) for v in map(int, args(l, "RGB"))) for l in lines(rel) if args(l, "RGB")]
    return out[skip:skip + count if count else None]


def png(rows, light, dark):
    """An indexed PNG of shade rows: white, light, dark, black (the colours PL lists, so shiny() swaps them), then a
    transparent white for the white around the picture, so white inside it (a belly) stays white."""
    colors = [b"\xff\xff\xff", light, dark, b"\x00\x00\x00", b"\xff\xff\xff"]
    h, w = len(rows), len(rows[0])
    out = [[3 - v for v in r] for r in rows]
    todo = [(y, x) for y in range(h) for x in range(w) if (y in (0, h - 1) or x in (0, w - 1)) and rows[y][x] == 3]
    while todo:  # flood the white from the edges
        y, x = todo.pop()
        if 0 <= y < h and 0 <= x < w and out[y][x] == 0:
            out[y][x] = 4
            todo += [(y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)]
    raw = b"".join(b"\0" + bytes(r) for r in out)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 3, 0, 0, 0))
            + chunk(b"PLTE", b"".join(colors)) + chunk(b"tRNS", b"\xff\xff\xff\xff\0") + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# ---------- the game's tables ----------

def build(G=None):
    """Every constant import_guide reads, as a dict. G: what another game on this engine does its own way
    (tools/import_lav.py), each left out is Polished Crystal's: name, move_name, place (text to names), base
    (base_stats), evos_attacks, dex_no, first_mart, maps (the maps to read), keep_row (a wild table the game can
    show), map_lines (a map's script lines as the game can reach them), map_key (a map constant as its room is
    named), atlas (more for pc_atlas.build)."""
    G = G or {}
    nm = G.get("name", gb)
    # species: index order; EGG and the unused $100 are not Pokémon
    species = enum("constants/pokemon_constants.asm", "BULBASAUR", r"DEF NUM_SPECIES")
    by_index = {v: n for n, v in species.items()}
    num_species = max(species.values())  # Annihilape in Polished Crystal
    variants = [tuple(args(l, "dp")) for l in lines("data/pokemon/variant_forms.asm")[
        next(i for i, l in enumerate(lines("data/pokemon/variant_forms.asm")) if l.startswith("VariantSpeciesAndFormTable")):] if args(l, "dp")]
    ext = [(by_index.get(i), None) for i in range(1, num_species + 1)] + variants  # the order of every "ext" table
    names = [NAME_FIX.get(nm(s), nm(s)) for s in re.findall(r'rawchar "([^"]*)"', "\n".join(lines("data/pokemon/names.asm")))][1:]

    def key(sp, form=None):
        if form is None:
            return sp.lower()
        suffix = re.sub(r"_FORM$", "", form)
        suffix = suffix[len(sp) + 1:] if suffix.startswith(sp + "_") else suffix
        return sp.lower() + "_" + suffix.lower()

    def name(sp, form=None):
        base = names[species[sp] - 1]
        if form is None:
            return base
        s = key(sp, form)[len(sp) + 1:]
        return f"{base} ({REGION_WORD.get(s, s.replace('_', ' ').title())})"

    variant_set = set(variants)

    def resolve(sp, form=None):
        """A species and form as written in data (cosmetic forms too) -> its DX key."""
        return key(sp, form) if (sp, form) in variant_set else key(sp)

    # names of things
    types = enum("constants/type_constants.asm", "NORMAL", r"DEF NUM_TYPES")
    type_names = {}
    tl = labels("data/types/names.asm", "TypeNames")
    ts = strings("data/types/names.asm")
    for t, v in types.items():
        type_names[t] = gb(ts[tl[v]][0]).lower()
    egg_names = [nm(ts[l][0]) for l in labels("data/types/names.asm", "EggGroupNames")]
    bio = strings("data/pokedex_bio.asm")
    growth = [nm(bio[l][0]) for l in labels("data/pokedex_bio.asm", "GrowthRateNames")]
    colors = [nm(bio[l][0]) for l in labels("data/pokedex_bio.asm", "BodyColorNames")]
    growth_c = enum("constants/pokemon_data_constants.asm", "GROWTH_MEDIUM_FAST")
    egg_c = enum("constants/pokemon_data_constants.asm", "EGG_MONSTER")
    hatch_c = enum("constants/pokemon_data_constants.asm", "HATCH_FASTEST")
    color_c = enum("constants/pokemon_data_constants.asm", "BODY_COLOR_RED", r"assert|DEF NUM_")

    abil = enum("constants/ability_constants.asm", "NO_ABILITY", r"DEF NUM_ABILITIES")
    an, ad = strings("data/abilities/names.asm"), strings("data/abilities/descriptions.asm")
    abil_name = {a: nm(an[l][0]) for a, l in zip(abil, labels("data/abilities/names.asm", "AbilityNames"))}
    abil_desc = {a: join(ad[l]) for a, l in zip(abil, labels("data/abilities/descriptions.asm", "AbilityDescriptions"))}

    # moves: "m<N>", N its place in the move table
    move_rows = [args(l, "move") for l in lines("data/moves/moves.asm") if args(l, "move") and len(args(l, "move")) == 8]
    move_names = [G.get("move_name", str)(x) for x in li("data/moves/names.asm", "MoveNames")]
    md = strings("data/moves/descriptions.asm")
    move_desc = [join(md[l]) for l in labels("data/moves/descriptions.asm", "MoveDescriptions")]
    if move_names[0] == "?":  # an older engine lists NO_MOVE first (tools/import_lav.py)
        move_names, move_desc = move_names[1:], move_desc[1:]
    move_desc = move_desc[:len(move_rows)]  # then a filler for $00
    assert len(move_rows) == len(move_names) == len(move_desc), (len(move_rows), len(move_names), len(move_desc))
    move_c = enum("constants/move_constants.asm", "NO_MOVE", r"DEF NUM_ATTACKS")
    for l in lines("constants/move_constants.asm"):  # BRICK_BREAK is ROCK_SMASH's move in this build
        m = re.match(r"\s*DEF (\w+) EQU (\w+)$", code(l))
        if m and m.group(2) in move_c:
            move_c[m.group(1)] = move_c[m.group(2)]
    mkey = {c: f"m{v - 1}" for c, v in move_c.items() if v}
    mname = {c: move_names[v - 1] for c, v in move_c.items() if v}
    MV = {}
    for i, (_, _, power, mtype, acc, pp, chance, cat) in enumerate(move_rows):
        MV[f"m{i}"] = {"n": move_names[i], "t": type_names[mtype], "k": {"PHYSICAL": "p", "SPECIAL": "s"}.get(cat, "o"),
                       "p": "—" if value(power) <= 1 else str(value(power)), "a": "—" if acc == "-1" else str(value(acc)),
                       "pp": value(pp), "d": move_desc[i], "x": f"{value(chance)}% chance of the extra effect." if value(chance) else ""}

    # TMs, HMs and tutors: *_TMNUM -> the move it teaches
    tmnum, n = {}, 0
    kinds, tm_const = {}, {}
    for l in lines("constants/tmhm_constants.asm"):
        m = re.match(r"\s*add_(tm|hm|mt)\s+(\w+)", l)
        if m:
            n += 1
            tmnum[m.group(2)], kinds[n], tm_const[n] = n, m.group(1), m.group(2)
        m = re.match(r"\s*DEF (\w+)_TMNUM\s+EQU\s+(\w+)_TMNUM", l)
        if m:
            tmnum[m.group(1)] = tmnum[m.group(2)]
    tm_moves = [code(l).split()[1] for l in lines("data/moves/tmhm_moves.asm") if re.match(r"\s*db\s+\w+", l)]
    num_tms = sum(1 for k in kinds.values() if k == "tm")

    def tm_label(n):
        return f"TM{n:02d}" if kinds[n] == "tm" else f"HM{n - num_tms:02d}"

    # items: names, pockets, prices, descriptions
    item_c = {k: v for k, v in enum("constants/item_constants.asm", "NO_ITEM", r"DEF NUM_ITEMS").items() if v > 0}
    item_names = li("data/items/names.asm", "ItemNames")  # index 0 is the Park Ball (NO_ITEM)
    item_name = {k: nm(item_names[v]) for k, v in item_c.items()}
    key_c = enum("constants/item_constants.asm", "BICYCLE", r"DEF NUM_KEY_ITEMS")
    key_names = li("data/items/key_names.asm", "KeyItemNames")
    key_name = {k: nm(key_names[v]) for k, v in key_c.items()}
    apri_c = enum("constants/item_constants.asm", "RED_APRICORN")
    apri_names = li("data/items/apricorn_names.asm", "ApricornNames")
    apri_names = apri_names[1:] if apri_names[0] == "?" else apri_names  # an older engine lists a "?" first
    apri_name = {k: nm(apri_names[v - 1]) for k, v in apri_c.items()}

    # landmarks and maps
    lm_c = enum("constants/landmark_constants.asm", "SPECIAL_MAP", r"DEF NUM_LANDMARKS")
    lm_s = strings("data/maps/landmarks.asm")
    lm_labels = [args(l, "landmark")[2] for l in lines("data/maps/landmarks.asm") if args(l, "landmark") and len(args(l, "landmark")) == 3]
    landmark = {c: G.get("place", gb)(" ".join(lm_s[lm_labels[v]])) for c, v in lm_c.items()}

    map_consts = [args(l, "map_const")[0] for l in lines("constants/map_constants.asm") if args(l, "map_const") and len(args(l, "map_const")) == 3]
    map_rows = [args(l, "map") for l in lines("data/maps/maps.asm") if args(l, "map") and len(args(l, "map")) == 8]
    assert len(map_consts) == len(map_rows), (len(map_consts), len(map_rows))
    maps = {}
    paired = {a[1]: a[0] for a in (args(l, "map_attributes") for l in lines("data/maps/attributes.asm")) if a}  # names may differ
    for i, (c, row) in enumerate(zip(map_consts, map_rows)):
        assert c.replace("_", "") == row[0].upper().replace("_", "") or paired.get(c) == row[0] or c not in G.get("maps", {c}), (c, row[0])
        maps[c] = {"file": f"maps/{row[0]}.asm", "env": row[2], "lm": row[4], "order": i}
    if "maps" in G:
        maps = {c: mp for c, mp in maps.items() if c in G["maps"]}
    map_lines = G.get("map_lines", lambda c: lines(maps[c]["file"]))

    # ---------- Pokédex ----------
    base_files = [re.search(r'"(.*)"', l).group(1) for l in lines("data/pokemon/base_stats.asm") if l.startswith("INCLUDE")]
    evo_ptr = labels("data/pokemon/evos_attacks_pointers.asm", "EvosAttacksPointers")
    egg_ptr = labels("data/pokemon/egg_move_pointers.asm", G.get("egg_pointers", "EggSpeciesMovesPointers"))
    dex_ptr = labels("data/pokemon/dex_entry_pointers.asm", "PokedexDataPointerTable")
    body = [args(l, "body_data") for l in lines("data/pokemon/body_data.asm") if re.match(r"\s*body_data\s+\d", l)]
    for t in (base_files, evo_ptr, egg_ptr, dex_ptr, body):
        assert len(t) == len(ext), (len(t), len(ext))
    dex_text = strings("data/pokemon/dex_entries.asm")

    blocks = G.get("evos_attacks", evos_attacks)(mkey)  # learnsets and evolutions, by label
    egg_blocks, cur = {}, None
    for l in lines("data/pokemon/egg_moves.asm"):
        m = re.match(r"^(\w+):", l)
        if m:
            cur = m.group(1)
            egg_blocks[cur] = []
        elif cur and re.match(r"\s*db\s+[A-Z]", l):
            egg_blocks[cur].append(mkey[code(l).split()[1]])

    # pictures: PokemonPicPointers lists species, then cosmetic forms, then variants; palettes go by ext index
    pics = [args(l, "pics")[0] for l in lines("data/pokemon/pic_pointers.asm") if args(l, "pics")]
    pic_files, pending = {}, []
    for l in lines("gfx/pokemon.asm"):
        pending += re.findall(r"^(\w+):", l)
        m = re.search(r'INCBIN "(gfx/pokemon/\w+)/(\w+)\.', l)
        if m:
            for x in pending:
                pic_files[x] = f"{m.group(1)}/{m.group(2)}.png"  # front.animated.2bpp.lzp is made from front.png
            pending = []
    pal_files = re.findall(r'INCLUDE "(gfx/pokemon/\w+/(?:normal|shiny)\.pal)"', "\n".join(lines("data/pokemon/palettes.asm")))
    pals = list(zip(pal_files[0::2], pal_files[1::2]))
    assert len(pals) == len(ext), (len(pals), len(ext))
    DX, EDGES, SPR, IM, PL = [], [], {}, [], []
    entry = {}
    for i, (sp, form) in enumerate(ext):
        if sp is None or sp == "EGG":
            continue
        k = key(sp, form)
        b = G.get("base", base_stats)(base_files[i])
        s, held, gender, hatch, ab, eggs, ev = b["s"], b["held"], b["gender"], b["hatch"], b["ab"], b["eggs"], b["ev"]
        t = [type_names[x] for x in b["t"]]
        tms = sorted({tmnum[x] for x in b["tm"]})
        h, w, _, color = body[i]
        dex = dex_text[dex_ptr[i]]
        abilities = []
        for j, x in enumerate(ab):
            if x != "NO_ABILITY" and abil_name[x] not in [y[0] for y in abilities]:  # NO_ABILITY: Lavender's Goomy, Mudkip...
                abilities.append([abil_name[x], abil_desc[x], 1 if j == 2 else 0])
        e = {"k": k, "n": name(sp, form), "no": G["dex_no"](sp) if "dex_no" in G else species[sp] if species[sp] < 0xff else species[sp] - 2, "rn": 0, "mg": 0, "tg": "",
             "s": s, "ev": ev, "t": list(dict.fromkeys(t)), "ab": abilities,
             "g": {"none": True} if gender == "GENDER_UNKNOWN" else {"f": float(gender[8:].replace("_", ".")) if "_" in gender[8:] else int(gender[8:])},
             "eg": list(dict.fromkeys(egg_names[egg_c[x] - 1] for x in eggs)), "fr": value_of("BASE_HAPPINESS"),
             "ex": value(b["ex"]), "ca": value(b["ca"]), "gr": growth[growth_c[b["growth"]]],
             "co": colors[color_c["BODY_COLOR_" + color]], "cat": nm(dex[0]), "h": int(h), "w": int(w), "tx": join(dex[1:]),
             "lv": blocks[evo_ptr[i]]["lv"],
             "tm": [[tm_label(n), mkey[tm_moves[n - 1]]] for n in tms if kinds[n] != "mt"],
             "tu": [mkey[tm_moves[n - 1]] for n in tms if kinds[n] == "mt"],
             "eggm": egg_blocks[egg_ptr[i]] if egg_ptr[i] in egg_blocks else []}
        if hatch != "HATCH_UNKNOWN":
            e["cy"] = (hatch_c[hatch] + 1) * 5  # engine/events/daycare.asm: (rate + 1) * 5 egg cycles
        if held[0] == "ALWAYS_ITEM_2":
            e["hi"] = [[item_name[held[1]], 100, ""]]
        else:  # engine/battle/core.asm: item 1 at 50%, item 2 at 5% (60% / 20% with Compound Eyes, Super Luck or Amulet Coin)
            hi = {}
            for item, pct in zip(held, (50, 5)):
                if item != "NO_ITEM":
                    hi[item_name[item]] = hi.get(item_name[item], 0) + pct
            if hi:
                e["hi"] = [[n, p, "60% / 20% with Compound Eyes, Super Luck or an Amulet Coin"] for n, p in hi.items()]
        entry[k] = (i, sp, form, e)
        DX.append(e)

        # sprites: front (its first frame) and back, in the normal palette; shiny swaps the two colours
        pic = pics[i] if i < num_species else pics[len(pics) - len(variants) + i - num_species]
        light, dark = rgb(pals[i][0])
        slight, sdark = rgb(pals[i][1])
        fw, _, front = png_shades(pic_files[pic + "Frontpic"])
        _, _, back_rows = png_shades(pic_files[pic + "Backpic"])
        SPR[k] = [len(IM), len(IM) + 1, len(PL)]
        IM += [base64.b64encode(png(front[:fw], light, dark)).decode(), base64.b64encode(png(back_rows, light, dark)).decode()]
        PL.append((b"\xff\xff\xff" + light + dark + b"\0\0\0").hex() + "|" + (b"\xff\xff\xff" + slight + sdark + b"\0\0\0").hex())

    DX.sort(key=lambda e: (e["no"], entry[e["k"]][0]))  # national order, each form after its species

    # evolutions, in the guide's words
    for k, (i, sp, form, e) in entry.items():
        for ev in blocks[evo_ptr[i]]["evo"]:
            how, p = ev[0], ev[1:]
            to_form = None
            if how in ("EVOLVE_STAT", "EVOLVE_HOLDING"):
                target = p[2:]
            else:
                target = p[1:]
            to_sp = target[0]
            if len(target) > 1:
                to_form = None if target[1] == "PLAIN_FORM" else form if target[1] == "NO_FORM" else target[1]
            when = {"TR_MORNDAY": " (morning or day)", "TR_EVENITE": " (evening or night)"}.get(p[-2] if how == "EVOLVE_HOLDING" else p[0], "")
            text = {
                "EVOLVE_LEVEL": lambda: f"Lv. {p[0]}",
                "EVOLVE_ITEM": lambda: f"Use {item_name[p[0]]}",
                "EVOLVE_TRADE": lambda: "Trade, or use the Linking Cord" if p[0] == "LINKING_CORD" else f"Trade holding {item_name[p[0]]}",
                "EVOLVE_HOLDING": lambda: f"Level up holding {item_name[p[0]]}" + when,
                "EVOLVE_HAPPINESS": lambda: "Level up with high friendship" + when,
                "EVOLVE_STAT": lambda: f"Lv. {p[0]} with Attack " + {"ATK_GT_DEF": "higher than", "ATK_LT_DEF": "lower than", "ATK_EQ_DEF": "equal to"}[p[1]] + " Defense",
                "EVOLVE_LOCATION": lambda: f"Level up at {landmark[p[0]]}",
                "EVOLVE_MOVE": lambda: f"Level up knowing {mname[p[0]]}",
                "EVOLVE_CRIT": lambda: "Land 3 critical hits in one battle",
                "EVOLVE_PARTY": lambda: f"Level up with {names[species[p[0]] - 1]} in the party",
            }[how]()
            EDGES.append({"a": k, "b": resolve(to_sp, to_form), "t": text, "mg": 0})

    by_key = {e["k"]: e for e in DX}
    display = lambda sp, form=None: by_key[resolve(sp, form)]["n"]

    # ---------- wild encounters ----------
    badge_levels = [value(code(l).split()[1]) for l in lines("data/wild/badge_base_levels.asm") if re.match(r"\s*db\s+\d", l)]

    def level(expr):
        """(min, max): a fixed level, or one that follows the badge count (engine: capped at 2 and 99)."""
        m = re.fullmatch(r"LEVEL_FROM_BADGES\s*([+-])\s*(\d+)", expr.strip())
        if not m:
            return value(expr), value(expr)
        d = int(m.group(2)) * (1 if m.group(1) == "+" else -1)
        clamp = lambda v: min(max(v, 2), 99)
        return clamp(min(badge_levels) + d), clamp(max(badge_levels) + d)

    def mon(parts):
        """species[, form] args -> display name."""
        return display(parts[0], parts[1] if len(parts) > 1 else None)

    def table(entries):
        """[(name, rate, (lo, hi))] -> ROMDocs entries, one per species (rates summed, levels spanned)."""
        out = {}
        for n, rate, (lo, hi) in entries:
            if n in out:
                out[n][1] += rate
                out[n][2] = (min(out[n][2][0], lo), max(out[n][2][1], hi))
            else:
                out[n] = [n, rate, (lo, hi)]
        return [[n, round(r, 1) if r != int(r) else int(r), f"L{lo}" if lo == hi else f"L{lo}-{hi}"] for n, r, (lo, hi) in out.values()]

    def wild_tables(rel, slots, timed):
        """{map: [table] or [morn, day, nite]} from a def_grass_wildmons / def_water_wildmons file."""
        out, cur = {}, None
        for l in lines(rel):
            a = args(l, "def_(?:grass|water)_wildmons")
            if a:
                cur = a[0]
                out[cur] = []
            elif cur and args(l, "wildmon"):
                w = args(l, "wildmon")
                out[cur].append((mon(w[1:]), level(w[0])))
        res = {}
        for m, mons in out.items():
            assert len(mons) == len(slots) * (3 if timed else 1), (rel, m, len(mons))
            parts = [mons[j * len(slots):(j + 1) * len(slots)] for j in range(3 if timed else 1)]
            res[m] = [table([(n, rate, lv) for (n, lv), rate in zip(part, slots)]) for part in parts]
        return res

    def thresholds(rel, name):
        t = []
        for l in lines(rel)[next(i for i, l in enumerate(lines(rel)) if l.startswith(name)):]:
            m = re.match(r"\s*db\s+(\d+)", l)
            if m:
                t.append(int(m.group(1)))
            elif t:
                break
        return [b - a for a, b in zip([0] + t, t)]

    grass_slots = thresholds("data/wild/probabilities.asm", "GrassMonProbTable")
    water_slots = thresholds("data/wild/probabilities.asm", "WaterMonProbTable")
    rows = {}  # map -> [row]

    def add(m, row):
        if m in maps and G.get("keep_row", lambda m, row: True)(m, row):
            rows.setdefault(m, []).append(row)

    def timed(tables):
        """[morn, day, nite] -> ROMDocs "g": parts that share a table are grouped, as ROMDocs does."""
        g = []
        for label, t in zip(["Morning", "Day", "Night"], tables):
            same = next((x for x in g if x[1] == t), None)
            if same:
                same[0].append(label)
            else:
                g.append([[label], t])
        return g

    for region in ("johto", "kanto", "orange"):
        for m, t in wild_tables(f"data/wild/{region}_grass.asm", grass_slots, True).items():
            add(m, {"sub": "", "m": "Walk", "hm": "None", "g": timed(t)})
        for m, t in wild_tables(f"data/wild/{region}_water.asm", water_slots, False).items():
            add(m, {"sub": "", "m": "Surf", "hm": "Surf", "d": t[0], "n": "same"})
    for m, t in wild_tables("data/wild/swarm_grass.asm", grass_slots, True).items():
        add(m, {"sub": "", "m": "Swarm", "hm": "None", "g": timed(t)})
    for m, t in wild_tables("data/wild/swarm_water.asm", water_slots, False).items():
        add(m, {"sub": "Surfing", "m": "Swarm", "hm": "Surf", "d": t[0], "n": "same"})

    # fishing: a bite picks the first entry whose threshold the 0-255 roll is at or under (engine/events/fish.asm)
    groups = [re.match(r"\.(\w+)_Old", args(l, "fishgroup")[2]).group(1) for l in lines("data/wild/fish.asm") if args(l, "fishgroup") and len(args(l, "fishgroup")) == 5]
    group_c = enum("constants/map_data_constants.asm", "FISHGROUP_SHORE")
    group_name = {c: groups[v] for c, v in group_c.items() if c.startswith("FISHGROUP_") and v < len(groups)}
    fish = shared(lines("data/wild/fish.asm"), r"^\.(\w+_(?:Old|Good|Super)):", "fishentry")
    for l in lines("data/wild/fishmon_maps.asm"):
        a = args(l, "fishmon_map")
        if a and a[0] in maps:
            by_time = []  # species 0 (an older engine): Corsola in the morning and day, Staryu at night (.TimeEncounter)
            for time_mon in ("CORSOLA", "STARYU"):
                rods = []
                for rod in ("Old", "Good", "Super"):
                    prev, t = -1, []
                    for e in fish[group_name[a[1]] + "_" + rod]:
                        thr = value(e[0])
                        t.append((mon([time_mon] if e[1] == "0" else e[1:-1]), (thr - prev) * 100 / 256, level(e[-1])))
                        prev = thr
                    rods.append([rod.upper() + " ROD", table(t)])
                by_time.append({"fish": rods})
            row = {"sub": "", "m": "Fish", "hm": "Old / Good / Super Rod"}
            add(a[0], {**row, "d": by_time[0], "n": "same"} if by_time[0] == by_time[1] else
                {**row, "g": [[["Morning", "Day"], by_time[0]], [["Night"], by_time[1]]]})

    # headbutt trees (a normal and a rare table each) and Rock Smash rocks
    sets = shared(lines("data/wild/treemons.asm"), r"^(TreeMonSet_\w+):", "tree_mon")
    set_c = enum("constants/pokemon_data_constants.asm", "TREEMON_SET_CITY")
    set_labels = labels("data/wild/treemons.asm", "TreeMons")

    def tree_tables(label):
        out, t = [], []
        for x in sets[label] + [None]:
            if x is None and t:
                out.append(table(t))
                t = []
            elif x:
                t.append((mon(x[1:-1]), value(x[0]), level(x[-1])))
        return out
    on_rocks = False
    for l in lines("data/wild/treemon_maps.asm"):
        on_rocks = on_rocks or l.startswith("RockMonMaps")
        a = args(l, "treemon_map")
        if not a:
            continue
        t = tree_tables(set_labels[set_c[a[1]]])
        if on_rocks:
            add(a[0], {"sub": "", "m": "Rock Smash", "hm": "Rock Smash", "d": t[0], "n": "same"})
        else:
            add(a[0], {"sub": "Normal trees", "m": "Headbutt", "hm": "Headbutt", "d": t[0], "n": "same"})
            add(a[0], {"sub": "Rare trees", "m": "Headbutt", "hm": "Headbutt", "d": t[1], "n": "same"})

    # hidden grottoes: the Pokémon slots' weights (data/events/hidden_grottoes/probabilities.asm), in the map that opens it
    weights = [int(x) for x in re.findall(r"db\s+(\d+), \$\d", "\n".join(lines("data/events/hidden_grottoes/probabilities.asm")))]
    grotto_map = {}
    for c, mp in maps.items():
        if os.path.isfile(os.path.join(SRC, mp["file"])):
            for g in re.findall(r"HIDDENGROTTO_\w+", "\n".join(map_lines(c))):
                grotto_map.setdefault(g, c)
    grotto, cur = {}, None
    for l in lines("data/events/hidden_grottoes/grottoes.asm"):
        m = re.match(r"^; (HIDDENGROTTO_\w+)", l)
        if m:
            cur = m.group(1)
            grotto[cur] = {"mons": []}
        elif cur and args(l, "db") and len(args(l, "db")) == 3:
            grotto[cur]["lv"] = level(args(l, "db")[2])
        elif cur and args(l, "dp"):
            grotto[cur]["mons"].append(mon(args(l, "dp")))
    for g, d in grotto.items():
        t = [(n, w * 100 / sum(weights[:len(d["mons"])]), d["lv"]) for n, w in zip(d["mons"], weights)]
        add(grotto_map.get(g), {"sub": "", "m": "Hidden Grotto", "hm": "None", "d": table(t), "n": "same"})

    # Bug-Catching Contest
    contest = [args(l, "contest_mon") for l in lines("data/wild/bug_contest_mons.asm") if args(l, "contest_mon") and len(args(l, "contest_mon")) == 4]
    add("NATIONAL_PARK_BUG_CONTEST", {"sub": "", "m": "Bug Contest", "hm": "None", "n": "same",
                                      "d": table([(mon([sp]), int(p), (int(lo), int(hi))) for p, sp, lo, hi in contest])})

    # gifts and one-time battles written plainly in map scripts
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        if not os.path.isfile(os.path.join(SRC, mp["file"])):
            continue
        src = map_lines(c)
        for j, l in enumerate(src):
            for cmd, note in (("givepoke", "Received"), ("loadwildmon", "One-time battle")):
                a = args(l, cmd)
                if a and a[0] in species and "catchtutorial" not in src[j + 1]:  # not Route 29's catching demo
                    form = a[1] if len(a) > 2 and not re.match(r"\d|LEVEL_FROM", a[1]) else None
                    lv = level(a[2] if form else a[1])
                    found = [mon([a[0]] + ([form] if form else [])), f"L{lv[0]}" if lv[0] == lv[1] else f"L{lv[0]}-{lv[1]}", note]
                    if c not in rows or not any(r["m"] == "Static" for r in rows[c]):
                        add(c, {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"})
                    st = next(r for r in rows[c] if r["m"] == "Static")
                    if found not in st["d"]:
                        st["d"].append(found)

    # areas: one per landmark, in the game's landmark order; a map other than the landmark's own is its "sub"
    def sub_of(c, lm):
        c = G.get("map_key", str)(c)
        rest = c[len(lm) + 1:] if c.startswith(lm + "_") else "" if c == lm else c
        return " ".join(w if re.fullmatch(r"B?\d+F", w) else w.capitalize() for w in rest.split("_") if w)
    areas = {}
    for c in sorted(rows, key=lambda c: (lm_c[maps[c]["lm"]], maps[c]["order"])):
        lm = maps[c]["lm"]
        area = areas.setdefault(lm, {"name": landmark[lm], "kind": KIND.get(maps.get(lm, maps[c])["env"], "land"), "rows": []})
        sub = sub_of(c, lm)
        for r in rows[c]:
            r["sub"] = " ".join(x for x in (sub, r["sub"]) if x)
            area["rows"].append(r)
    DATA = list(areas.values())
    for a in DATA:
        if all(r["m"] in ("Surf", "Fish") for r in a["rows"]):
            a["kind"] = "water"
    area_index = {a["name"]: i for i, a in enumerate(DATA)}

    # ---------- items ----------
    ITEMS, ITIMG, ikey = [], [], {}
    attrs = [args(l, "item_attribute") for l in lines("data/items/attributes.asm") if args(l, "item_attribute") and len(args(l, "item_attribute")) == 6]
    idesc = strings("data/items/descriptions.asm")
    item_desc = [join(idesc[l]) for l in labels("data/items/descriptions.asm", "ItemDescriptions")]
    key_desc = [join(idesc[l]) for l in labels("data/items/descriptions.asm", "KeyItemDescriptions")]
    pockets = enum("constants/item_data_constants.asm", "ITEM")
    icon_path, pending = {}, []
    for l in lines("gfx/items.asm"):
        pending += re.findall(r"^(\w+):", l)
        m = re.search(r'INCBIN "(gfx/items/\w+)\.2bpp', l)
        if m:
            icon_path.update((x, m.group(1)) for x in pending)
            pending = []

    def icon(label, pal):
        if label not in icon_path or not os.path.isfile(os.path.join(SRC, icon_path[label] + ".png")):
            return None
        _, _, rows_ = png_shades(icon_path[label] + ".png")
        ITIMG.append(base64.b64encode(png(rows_, pal[0], pal[1])).decode())
        return len(ITIMG) - 1

    def add_item(k, n, c, d, im, pr=0, mv=None):
        it = {"k": k, "n": n, "c": c, "d": d, "loc": []}
        if pr:
            it["pr"] = pr
        if mv:
            it["mv"] = mv
        if im is not None:
            it["im"] = im
        ITEMS.append(it)
        return it

    item_pal = rgb("gfx/items/items.pal")
    item_icons = labels("data/items/icon_pointers.asm", "ItemIconPointers")
    assert len(attrs) == len(item_desc) == len(item_c), (len(attrs), len(item_desc), len(item_c))
    for c, v in sorted(item_c.items(), key=lambda x: x[1]):
        a = attrs[v - 1]
        ikey[c] = add_item(c.lower().replace("_", "-"), item_name[c], pockets[a[3]] - 1, item_desc[v - 1],
                           icon(item_icons[v], item_pal[2 * v:2 * v + 2]), value(a[0]))
    tm_pal = rgb("gfx/items/tm_hm_types.pal")
    tm_icon = None
    for n in range(1, max(kinds) + 1):
        if kinds[n] == "mt":
            continue
        mv = tm_moves[n - 1]
        t = list(types).index(next(c for c, nm in type_names.items() if nm == MV[mkey[mv]]["t"]))
        im = icon("TMHMIcon", tm_pal[2 * t:2 * t + 2]) if 2 * t + 1 < len(tm_pal) else None
        ikey[("TM_" if kinds[n] == "tm" else "HM_") + tm_const[n]] = add_item(tm_label(n).lower(), f"{tm_label(n)} {mname[mv]}", 3, MV[mkey[mv]]["d"], im, mv=mkey[mv])
    key_pal = rgb("gfx/items/key_items.pal")
    key_icons = labels("data/items/icon_pointers.asm", "KeyItemIconPointers")
    for c, v in sorted(key_c.items(), key=lambda x: x[1]):
        k = c.lower().replace("_", "-")
        ikey["KEY:" + c] = add_item(k if k not in [i["k"] for i in ITEMS] else "key-" + k, key_name[c], 5, key_desc[v - 1],
                                    icon(key_icons[v], key_pal[2 * (v - 1):2 * v]))
    for c, v in sorted(apri_c.items(), key=lambda x: x[1]):
        ikey["APRICORN:" + c] = add_item(c.lower().replace("_", "-"), apri_name[c], 6, "", None)

    def found(item, c, how, note=""):
        it = ikey.get(item) or ikey.get("KEY:" + item) or ikey.get("APRICORN:" + item)
        if it is None or c not in maps:
            return False
        name_ = landmark[maps[c]["lm"]]
        place = [name_, area_index.get(name_, -1), how, note]
        if how != "s" or place not in it["loc"]:  # a town's two clerks are one shop here
            it["loc"].append(place)
        return True

    mart_c = enum("constants/mart_constants.asm", G.get("first_mart", "MART_CHERRYGROVE"), r"DEF NUM_MARTS")
    mart_labels = labels("data/items/marts.asm", "Marts")
    mart_items, cur = {}, None
    for l in lines("data/items/marts.asm"):
        m = re.match(r"^(\w+):", l)
        if m:
            cur = m.group(1)
            mart_items[cur] = []
        elif cur and re.match(r"\s*dbw?\s+[A-Z]", l):
            a = [x.strip() for x in code(l).split(None, 1)[1].split(",")]
            note = (f"{a[1]} BP" if cur.startswith("Battle") else f"¥{int(a[1]):,}") if len(a) > 1 else ""
            mart_items[cur].append((a[0], note))
    unknown_items = set()
    for c, mp in sorted(maps.items(), key=lambda x: x[1]["order"]):
        if not os.path.isfile(os.path.join(SRC, mp["file"])):
            continue
        for l in map_lines(c):
            for cmd, at in (("itemball_event", 2), ("keyitemball_event", 2), ("tmhmball_event", 2)):
                a = args(l, cmd)
                if a:
                    qty = int(a[3]) if cmd == "itemball_event" and re.fullmatch(r"\d+", a[3]) else 1
                    if not found(a[at], c, "g", f"×{qty}" if qty > 1 else ""):
                        unknown_items.add(a[at])
            a = args(l, "bg_event")
            if a and len(a) > 2 and a[2].startswith("BGEVENT_ITEM"):
                m = re.match(r"BGEVENT_ITEM\s*\+\s*(\w+)", a[2])
                if m and not found(m.group(1), c, "h"):
                    unknown_items.add(m.group(1))
            a = args(l, "fruittree_event")
            if a:
                found(a[3], c, "b")
            for cmd in ("verbosegiveitem", "giveitem", "verbosegivekeyitem", "givekeyitem", "verbosegivetmhm", "givetmhm"):
                a = args(l, cmd)
                if a and a[0] not in ("ITEM_FROM_MEM", "USE_SCRIPT_VAR"):
                    qty = int(a[1]) if len(a) > 1 and re.fullmatch(r"\d+", a[1]) else 1
                    if not found(a[0], c, "n", f"×{qty}" if qty > 1 else ""):
                        unknown_items.add(a[0])
            for mart in re.findall(r"\b(MART_\w+)", code(l)):
                if mart in mart_c and mart_c[mart] < len(mart_labels):
                    for item, note in mart_items[mart_labels[mart_c[mart]]]:
                        if not found(item, c, "s", note):
                            unknown_items.add(item)
    if unknown_items:
        print("items placed in maps but not in the item tables:", sorted(unknown_items))

    # ---------- the page's other constants ----------
    hours = {n: value_of(n) for n in ("MORN_HOUR", "DAY_HOUR", "EVE_HOUR", "NITE_HOUR")}
    eve = re.search(r"GetTimeOfDayNotEve:.*?cp (\d+) percent", "\n".join(lines("engine/overworld/wildmons.asm")), re.S).group(1)
    clock = lambda h, mm: f"{h % 12 or 12}:{mm} {'AM' if h % 24 < 12 else 'PM'}"
    span = lambda a, b: f"{clock(a, '00')} – {clock((b - 1) % 24, '59')}"
    evening = span(hours["EVE_HOUR"], hours["NITE_HOUR"])
    DAYPARTS = [["Morning", span(hours["MORN_HOUR"], hours["DAY_HOUR"])],
                ["Day", f"{span(hours['DAY_HOUR'], hours['EVE_HOUR'])}, plus {eve}% of {evening}"],
                ["Night", f"{span(hours['NITE_HOUR'], hours['MORN_HOUR'])}, plus {100 - int(eve)}% of {evening}"]]

    ATLASDATA, ATLASIMGS = pc_atlas.build(sys.modules[__name__], {
        "maps": maps, "landmark": landmark, "rows": rows, "sub_of": sub_of, "level": level, "mon": mon, "species": species,
        "item_of": lambda c: ikey.get(c) or ikey.get("KEY:" + c) or ikey.get("APRICORN:" + c), "lm_index": lm_c, "map_lines": map_lines,
        **(G.get("atlas") or {"kanto_from": landmark_start("KANTO_LANDMARK"), "orange_from": landmark_start("SHAMOUTI_LANDMARK")})})
    return {"DX": DX, "DATA": DATA, "ATLASDATA": ATLASDATA, "ATLASIMGS": ATLASIMGS, "MV": MV, "EDGES": EDGES, "SPR": SPR, "IM": IM, "PL": PL,
            "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
            "ITEMS": ITEMS, "ITCATS": ITCATS, "ITIMG": ITIMG, "DAYPARTS": DAYPARTS, "HACKNAME": "Polished Crystal", "REGION": "",
            "KINDL": KINDL, "METHODS": METHODS, "CREDIT": CREDIT, "PACKDATE": PACKDATE, "PACKREV": PACKREV}


def base_stats(rel):
    """A species' base stats file -> its fields as written: s (hp atk def sat sdf spe), t, ca, ex, held, gender, hatch,
    ab, growth, eggs, ev (ROMDocs' order), tm (the moves on its tmhm line)."""
    stmts = [(c.split()[0], c[len(c.split()[0]):].strip()) for c in map(code, lines(rel)) if c]
    cmds = [c for c, _ in stmts]
    assert cmds[:11] == ["bst", "db", "db", "db", "db", "dn", "abilities_for", "db", "dn", "ev_yield", "tmhm"], (rel, cmds)
    a = [x.strip() for x in stmts[0][1].split(",")]
    s = [int(x) for x in a[1:7]]  # hp atk def sat sdf spe: ROMDocs' order already
    assert int(a[0]) == sum(s), rel
    part = lambda j: [x.strip() for x in stmts[j][1].split(",")]
    ev = [0] * 6
    for x in stmts[9][1].split(","):
        amount, stat = x.split()
        ev[STATS.index(stat)] = int(amount)
    gender, hatch = part(5)
    return {"s": s, "t": part(1), "ca": stmts[2][1], "ex": stmts[3][1], "held": part(4), "gender": gender, "hatch": hatch,
            "ab": part(6)[1:], "growth": stmts[7][1], "eggs": part(8), "ev": ev, "tm": [x for x in part(10) if x]}


def evos_attacks(mkey):
    """{label: {"evo": [evo_data args], "lv": [[level, move key]]}} from data/pokemon/evos_attacks.asm."""
    blocks, cur = {}, None
    for l in lines("data/pokemon/evos_attacks.asm"):
        a = args(l, "evos_attacks")
        if a:
            cur = a[0] + "EvosAttacks"
            blocks[cur] = {"evo": [], "lv": []}
        elif cur and re.match(r"\s*\w+EvosAttacks:", l):  # a second label on the learnset: same moves, no evolution
            blocks[l.strip()[:-1]] = {"evo": [], "lv": blocks[cur]["lv"]}
        elif cur and args(l, "evo_data"):
            blocks[cur]["evo"].append(args(l, "evo_data"))
        elif cur and args(l, "learnset"):
            lv, mv = args(l, "learnset")
            blocks[cur]["lv"].append([int(lv), mkey[mv]])
    return blocks


def landmark_start(name):
    """The first landmark of a region: `DEF KANTO_LANDMARK EQU const_value` sits before its first const."""
    n = -1
    for l in lines("constants/landmark_constants.asm"):
        c = code(l)
        if c.startswith("const_def"):
            n = 0
        elif c.startswith("const ") and n >= 0:
            n += 1
        elif c.startswith("DEF " + name + " "):
            return n
    raise KeyError(name)


def value_of(name):
    """A DEF NAME EQU number from constants/."""
    for f in sorted(os.listdir(os.path.join(SRC, "constants"))):
        for l in lines("constants/" + f):
            m = re.match(r"\s*DEF\s+" + name + r"\s+EQU\s+(\S+)", l)
            if m:
                return value(m.group(1))
    raise KeyError(name)


def shared(src, label, cmd):
    """{label: [args of each `cmd` line, None for a `db -1` end]}: labels written one after another share the
    lines that follow them (.Lake_Old: .River_Old: then the entries)."""
    out, pending, filled = {}, [], False
    for l in src:
        m = re.match(label, l)
        if m:
            if filled:
                pending, filled = [], False
            pending.append(m.group(1))
            out[m.group(1)] = []
            continue
        a = args(l, cmd)
        if pending and (a or re.match(r"\s*db -1", l)):
            filled = True
            for p in pending:
                out[p].append(a)
    return out


def check(c):
    """Self-check against facts read by hand from the source."""
    bulba = next(e for e in c["DX"] if e["k"] == "bulbasaur")
    assert bulba["no"] == 1 and bulba["t"] == ["grass", "poison"] and bulba["s"] == [45, 49, 49, 65, 65, 45], bulba
    assert bulba["ca"] == 45 and bulba["ev"] == [0, 0, 0, 1, 0, 0] and bulba["g"] == {"f": 12.5} and bulba["cy"] == 20
    assert ["Overgrow", "Chlorophyll", "Effect Spore"] == [a[0] for a in bulba["ab"]] and bulba["ab"][2][2] == 1
    pika = next(e for e in c["DX"] if e["k"] == "pikachu")
    assert pika["s"] == [40, 60, 40, 60, 50, 100] and [a[0] for a in pika["ab"]] == ["Static", "Lightning Rod"], pika["s"]
    assert next(e for e in c["DX"] if e["k"] == "mismagius")["no"] == 255
    assert {"a": "bulbasaur", "b": "ivysaur", "t": "Lv. 16", "mg": 0} in c["EDGES"]
    tm01 = next(i for i in c["ITEMS"] if i["k"] == "tm01")
    assert tm01["n"] == "TM01 DynamicPunch" and c["MV"][tm01["mv"]]["n"] == "DynamicPunch", tm01
    r29 = next(a for a in c["DATA"] if a["name"] == "Route 29")
    walk = next(r for r in r29["rows"] if r["m"] == "Walk")
    assert {p for labels, _ in walk["g"] for p in labels} == {"Morning", "Day", "Night"}
    for _, t in walk["g"]:
        assert sum(e[1] for e in t) == 100, t
    for a in c["DATA"]:
        for r in a["rows"]:
            for t in ([t for _, t in r["g"]] if "g" in r else [r["d"]] if isinstance(r["d"], list) else [x for _, x in r["d"]["fish"]]):
                if r["m"] != "Static":
                    assert abs(sum(e[1] for e in t) - 100) < 0.6, (a["name"], r, t)
    atlas = {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}
    nbt, r29 = atlas[("New Bark Town", None)], atlas[("Route 29", None)]
    assert nbt["region"] == "Johto" and (nbt["w"], nbt["h"]) == (12 * 32, 9 * 32)  # NEW_BARK_TOWN is 12 x 9 blocks
    assert r29["world"][0] + r29["w"] == nbt["world"][0] and r29["world"][1] == nbt["world"][1]  # connection west, offset 0
    assert ["item", 48 * 16 + 8, 2 * 16 + 8, "potion", [], "g", ""] in r29["pins"]  # itemball_event 48, 2, POTION
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert all(any(a["name"] == m["name"] for a in c["DATA"]) for m in atlas.values() if m["wl"])
    assert len(c["ATLASIMGS"]) == len(atlas)
    potion = next(i for i in c["ITEMS"] if i["k"] == "potion")
    assert potion["pr"] == 200 and any(l[2] == "s" for l in potion["loc"]), potion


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
