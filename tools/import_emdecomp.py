#!/usr/bin/env python3
"""Builds a guide pack from an Emerald hack rebuilt from pret/pokeemerald's source with an engine of its own (a "decomp"
hack without pokeemerald-expansion's RHHEXP header), by reading its ROM.

  python3 tools/import_emdecomp.py runandbun   # data-src/roms/runandbun.gba -> data-src/packs/run-and-bun/
  python3 -I tools/make_pack.py data-src/packs/run-and-bun data-src/packs-out

Its code is compiled anew, so no table is where vanilla Emerald's code points (tools/import_frrom.py's way), and its
engine has its own structs (an early pokeemerald-expansion's, a hack's own), so tools/import_exrom.py's layouts don't fit
either. Each table is found by what it holds, as tools/import_frdecomp.py does for FireRed decomps: a name table by two
names a field apart, a struct table by known entries (Bulbasaur's stats after the empty entry 0, the power of moves 1
to 10), a pointer table by where its first entries point; the map, wild, trainer and region map tables by their shape
(tools/import_romatlas.py, tools/import_exrom.py). Each address is printed. Where a struct's fields are is the hack's
(HACKS "layout": read by hand from known species and moves, see each LAYOUT). The Pokédex is built here; the maps,
wild tables, items' places, trainers and Atlas by import_frrom.world().
"""
import base64, hashlib, os, re, struct, sys

import import_exrom as X
import import_frrom as F
import import_romatlas as A
import import_romdocs

# Run and Bun's structs (an early pokeemerald-expansion's battle engine), read from its ROM:
#  species: 36 bytes. 0-5 HP, Atk, Def, Spe, SpA, SpD; 6-7 types (Game Freak's numbers, 18 Fairy); 8 catch rate; 10 exp
#    yield (u16); 12 EV yield (u16 bits, as Emerald's: 0 in every species); 14, 16 held items; 18 gender; 19 egg cycles;
#    20 friendship; 21 growth; 22-23 egg groups; 24, 26, 28 abilities (u16; 28 the hidden one); 31 body colour; 32 flags
#    (1 legendary, 2 mythical, 4 Mega, 0x10 Alolan, 0x20 Galarian, 0x40 Hisuian); 34 weight
#  move: 20 bytes. 0 effect (u16), 2 power (u16), 4 type, 5 accuracy, 6 PP, 7 effect chance, 8 target, 10 priority,
#    12 flags, 16 split (0 physical, 1 special, 2 status)
#  names: species 11 bytes, moves 17 (the long names; a 13-byte table cuts them), abilities 17
#  learnsets: {u16 move, u16 level}, ended by move 0xFFFF; teachable moves (TMs and tutors) a u16 list per species,
#    ended by 0xFFFF, in a pointer table right after the learnsets' (as pokeemerald-expansion 1.8 on has them)
#  evolutions: 10 of {method, parameter, target, 0} a species; methods as pokeemerald-expansion 1.10's (EVOS_110), then
#    0xFFFF Mega Evolution (holding the item), 0xFFFE by a move (Rayquaza), 0xFFFD Primal Reversion
#  Pokédex entries: 36 bytes, category 0 (13), height 14, weight 16, description 20
#  trainers: Gen 3's struct Trainer, with party members of 44 bytes (RUNANDBUN "trainers")
RUNANDBUN = {"species": 36, "types": (6, 7), "catch": 8, "exp": 10, "ev": 12, "items": (14, 16), "gender": 18, "cycles": 19,
             "friend": 20, "growth": 21, "eggs": (22, 23), "abilities": (24, 26, 28), "color": 31, "flags": 32,
             "flag_bits": {1: "legendary", 2: "mythical", 4: "mega", 0x10: "alolan", 0x20: "galarian", 0x40: "hisuian"},
             "move": 20, "power": (2, 2), "type": 4, "acc": 5, "pp": 6, "chance": 7, "split": 16,
             "nlen": 11, "mlen": 17, "alen": 17, "learn": "pairs", "teach": "lists", "ntm": 100,
             "evo": (10, 8), "evos": X.EVOS_110, "forms": {0xFFFF: "mega", 0xFFFE: "mega-move", 0xFFFD: "primal"},
             "dex": (0x24, 13, 14, 16, 20), "fairy": 18,
             # Gen 3's 40-byte struct Trainer, its party members 44 bytes: EVs 0-5?, IVs 13-18, level 25, species 26, held
             # item 28, moves 30 (Calvin: Poochyena 5, Lillipup 6, Rookidee 6). Offsets from the name (import_romatlas)
             "trainers": {"stride": 40, "party": 32, "size": 28, "class": -3, "pic": -1, "mon": (44, 26, 25)}}

# Emerald's own structs (pret/pokeemerald), for a hack that kept them: its Pokédex is read by import_frrom.build()
VANILLA = {"vanilla": True, "species": 28, "move": 12, "power": (1, 1), "nlen": 11, "mlen": 13, "alen": 13, "learn": "packed",
           "teach": "bits", "ntm": 50, "evo": (5, 8), "dex": (0x20, 12, 12, 14, 16)}

HACKS = {
    "runandbun": {"slug": "run-and-bun", "name": "Run and Bun", "sha1": "cceadcd453d36e120b9a4e01e71f4003cf463716",
                  "credit": "Pokédex, encounters, items, maps and sprites read from the Run and Bun ROM (by dekzeh), "
                            "using the pret Emerald decompilation and pokeemerald-expansion's source for its formats.",
                  "date": "2026-12-03", "rev": 0, "region": "Hoenn", "layout": RUNANDBUN},  # the Thor file's date: the ROM shows no version
    "emeraldextendedcut": {"slug": "emerald-extended-cut", "name": "Emerald Extended Cut", "sha1": "1cba867852e3ce5d8b04e1534cabe49344296ad5",
                           "credit": "Pokédex, encounters, items, maps and sprites read from the Emerald Extended Cut ROM, "
                                     "using the pret Emerald decompilation for its formats.",
                           "date": "2026-12-03", "rev": 0, "region": "Hoenn", "layout": VANILLA, "split_regions": True,  # the Thor file's date: the ROM shows no version or author
                           # its map sections: Emerald's (Hoenn), FireRed's (Kanto, then the Sevii Islands') with Johto's routes in
                           # some of FireRed's Sevii slots, then Johto's towns and dungeons after Emerald's; its own places
                           # (Crossgate Town, Routes 98-100, The Moon...) go with the maps they join
                           "regions": [("Johto", [(0x63, 0x65), (0x9A, 0x9F), (0xA8, 0xA9), (0xAB, 0xAF), (0xB7, 0xB8), (0xBB, 0xC3), (0xD7, 0xF7)]),
                                       ("Kanto", [(0x58, 0x8F)]),
                                       ("Sevii Islands", [(0x8F, 0xC5)])]},
}


class Rom(A.Rom):
    def __init__(self, path, hack):
        self.d = open(path, "rb").read()
        self.at, self.game, self.rev = {}, "e", 0
        gf = self.d[0x108:0x120]  # Game Freak's header: Emerald's, or a hack's own name for it (Quetzal's)
        assert gf.startswith(b"pokemon ") and not gf.startswith(b"pokemon red version"), f"{path}: not built on Emerald"
        assert not any(self.d[o:o + 6] == b"RHHEXP" for o in (0x1FC, 0x204)), f"{path}: pokeemerald-expansion: tools/import_exrom.py"
        self.L = hack["layout"]
        self.fairy = self.L.get("fairy")
        self.split_regions = hack.get("split_regions", False)  # import_frrom.world(): one overview per region
        if self.L.get("vanilla"):  # import_frrom.build()'s Emerald tables: its own sizes
            self.ITEM, self.TUTORS, self.DEX = F.Rom.ITEM, None, None


def aligned(r, pat, align=4):
    return [m.start() for m in re.finditer(re.escape(pat), r.d) if m.start() % align == 0]


def refs(r, o):
    return aligned(r, struct.pack("<I", o + 0x08000000))


def one(name, xs):
    xs = list(dict.fromkeys(xs))
    assert len(xs) == 1, f"{name}: {[hex(x) for x in xs]}"
    return xs[0]


def name_table(r, first, second, size):
    """Where a table of size-byte names starts whose entry 1 is first and entry 2 second, in capitals or as written."""
    out = []
    for a, b in dict.fromkeys(((first, second), (first.upper(), second.upper()))):
        for m in re.finditer(re.escape(A.enc(a) + b"\xff"), r.d):
            if r.d[m.start() + size:m.start() + size + len(b) + 1] == A.enc(b) + b"\xff":
                out.append(m.start() - size)
    return out


def text_ptr(r, s, near):
    """The aligned pointer to text starting with s (as written or in capitals) nearest the offset near."""
    out = []
    for v in dict.fromkeys((s, s.upper())):
        for m in re.finditer(re.escape(A.enc(v)), r.d):
            out += refs(r, m.start())
    assert out, f"no pointer to {s!r}"
    return min(out, key=lambda o: abs(o - near))


def sprite_run(r, o, tag, size=None):
    """How many {LZ77 data, (size,) tag + n} records in a row start at o (8 bytes each; a trainer's picture may be of
    two frames, twice the size)."""
    n = 0
    while r.ok(o + 8 * n + 8) and r.ptr(o + 8 * n) is not None and r.d[r.ptr(o + 8 * n)] == 0x10 \
            and r.u16(o + 8 * n + 4 + 2 * (size is not None)) == tag + n and (size is None or r.u16(o + 8 * n + 4) in (size, 2 * size)):
        n += 1
    return n


def find_tables(r):
    """r.at: every table the Pokédex and import_frrom.world() read, found by its content; r.nspecies, r.nmoves..."""
    at, L = r.at, r.L
    at["species_names"] = one("species_names", name_table(r, "Bulbasaur", "Ivysaur", L["nlen"]))
    r.nspecies = F.count_names(r, at["species_names"], L["nlen"])
    at["move_names"] = one("move_names", name_table(r, "Pound", "Karate Chop", L["mlen"]))
    r.nmoves = F.count_names(r, at["move_names"], L["mlen"])
    at["ability_names"] = one("ability_names", name_table(r, "Stench", "Drizzle", L["alen"]))
    r.nabilities = F.count_names(r, at["ability_names"], L["alen"])
    at["type_names"] = next(x + 7 for x in name_table(r, "Normal", "Fight", 7) if A.is_text(r, x + 21))  # entry 0 Normal
    # species info: entry 0 empty, Bulbasaur 45/49/49/45/65/65, Grass/Poison (Game Freak's 12, 3)
    S = L["species"]
    at["species_info"] = one("species_info", [o - S for o in aligned(r, bytes.fromhex("2d31312d41410c03")) if not any(r.d[o - S:o])])
    # moves: entry 0 empty, then the powers of Pound, Karate Chop, Double Slap, Comet Punch, Mega Punch, Pay Day, Fire,
    # Ice and Thunder Punch, Scratch
    M, (po, pz) = L["move"], L["power"]
    power = lambda o: r.u16(o + po) if pz == 2 else r.d[o + po]
    pw = [40, 50, 15, 18, 80, 40, 75, 75, 75, 40]
    at["moves"] = one("moves", [o - M - po for o in aligned(r, bytes([40]), 1) if o - M - po >= 0 and (o - M - po) % 4 == 0
                                and not any(r.d[o - M - po:o - po]) and all(power(o - po + M * k) == p for k, p in enumerate(pw))])
    at["move_descs"] = text_ptr(r, "Pounds the foe with", at["move_names"])
    at["ability_descs"] = text_ptr(r, "No special ability.", at["ability_names"])
    # items: Emerald's 44-byte struct Item (name at 0, its id at 14), found by Master Ball's record, its id telling the table's start
    for v in ("Master Ball", "MASTER BALL"):
        for m in re.finditer(re.escape(A.enc(v) + b"\xff"), r.d):
            if r.u16(m.start() + 14) < 16 and A.is_name(r, m.start() + 44) and A.is_name(r, m.start() - 44):
                at["items"] = m.start() - 44 * r.u16(m.start() + 14)
    assert "items" in at, "no item table"
    # past the last item whose id is its index, over gaps of up to 64 (import_frrom.build() reads r.nitems)
    own = lambda i: A.is_name(r, at["items"] + 44 * i) and r.u16(at["items"] + 44 * i + 14) == i
    r.nitems, i = 1, 1
    while i < r.nitems + 64:
        r.nitems, i = (i + 1, i + 1) if own(i) else (r.nitems, i + 1)
    # item icons: the longest run of {LZ77 icon of 3 x 3 tiles, LZ77 palette}
    def icon(o):
        i, p = r.ptr(o), r.ptr(o + 4)
        return i is not None and p is not None and r.d[i] == 0x10 and r.u32(i) >> 8 == 0x120 and r.d[p] == 0x10
    best = (0, 0)
    for m in re.finditer(rb"(?:...[\x08\x09]){64,}", r.d, re.S):
        o = m.start() + (-m.start()) % 4
        while o < m.end() - 8:
            k = 0
            while icon(o + 8 * k):
                k += 1
            best = max(best, (k, o))
            o += 8 * k + 4
    assert best[0] >= 300, best
    at["item_icons"] = best[1]
    # learnsets: the pointer table whose entries 0 and 1 both point to Bulbasaur's moves, which start with Tackle at 1,
    # and that the code points to (forms sharing a species' moves are two pointers alike too)
    tackle = struct.pack("<HH", 33, 1) if L["learn"] == "pairs" else struct.pack("<H", 1 << 9 | 33)
    at["learnsets"] = one("learnsets", [p - 4 for o in aligned(r, tackle, 2) for p in refs(r, o) if r.ptr(p - 4) == o and refs(r, p - 4)])
    if L["teach"] == "lists":  # right after, entries 0 and 1 alike again; the species count is where it starts (the
        # names table may hold more: Run and Bun's 1234th, "-")
        at["teach"] = one("teach", [o for o in range(at["learnsets"] + 4 * (r.nspecies - 8), at["learnsets"] + 4 * (r.nspecies + 8), 4)
                                    if r.ptr(o) is not None and r.ptr(o) == r.ptr(o + 4) and r.ptr(o - 4) != r.ptr(o)])
        r.nspecies = (at["teach"] - at["learnsets"]) // 4
    if L["teach"] == "bits":
        find_teach_bits(r)
    # TM and HM moves: the 8 HMs (Cut, Fly, Surf, Strength, Flash, Rock Smash, Waterfall, Dive) after the TMs, the
    # table's start one the code points to
    hms = aligned(r, struct.pack("<8H", 15, 19, 57, 70, 148, 249, 127, 291), 2)
    at["tm_moves"] = one("tm_moves", [h - 2 * L["ntm"] for h in hms if refs(r, h - 2 * L["ntm"])])
    # egg moves: 20000 + species, then its moves; Bulbasaur's first, Charmander's (20004) next, ended by 0xFFFF
    def eggs_ok(o):
        v = struct.unpack_from("<20H", r.d, o)
        return v[0] == 20001 and 20004 in v and all(x < r.nmoves or 20000 < x < 22000 for x in v[:v.index(20004)])
    at["egg_moves"] = one("egg_moves", [o for o in aligned(r, b"\x21\x4e", 2) if eggs_ok(o)])
    # evolutions: n entries a species; Bulbasaur to Ivysaur (2) at Lv. 16 (4), Ivysaur to Venusaur (3) at 32
    n, z = L["evo"]
    at["evolutions"] = one("evolutions", [o - n * z for o in aligned(r, bytes.fromhex("040010000200"))
                                          if not any(r.d[o - n * z:o]) and r.d[o + n * z:o + n * z + 6] == bytes.fromhex("040020000300")])
    # national Pokédex numbers ([species - 1]): of the tables starting 1, 2, 3..., the one giving the most species their
    # national number, by name (Emerald's species after Celebi aren't in national order; a hack's regional Pokédex,
    # Extended Cut's, may start 1, 2, 3... too)
    known = {"Treecko": 252, "Torchic": 255, "Mudkip": 258, "Wurmple": 265, "Rayquaza": 384, "Jirachi": 385, "Deoxys": 386,
             "Turtwig": 387, "Snivy": 495, "Chespin": 650, "Rowlet": 722, "Grookey": 810}
    sp_of = {F.tidy(r.text(at["species_names"] + L["nlen"] * sp, L["nlen"])).lower(): sp for sp in range(r.nspecies - 1, 0, -1)}
    known = {sp_of[n.lower()]: no for n, no in known.items() if n.lower() in sp_of}
    cands = aligned(r, struct.pack("<20H", *range(1, 21)), 2)
    at["dex_num"] = max(cands, key=lambda o: sum(r.u16(o + 2 * (sp - 1)) == no for sp, no in known.items()))
    assert sum(r.u16(at["dex_num"] + 2 * (sp - 1)) == no for sp, no in known.items()) == len(known), "no national Pokédex numbers"
    # Pokédex entries: entry 1's category "Seed", entry 4's "Lizard"
    dz = L["dex"][0]
    at["dex_entries"] = one("dex_entries", [m.start() - dz for v in ("Seed", "SEED") for m in re.finditer(re.escape(A.enc(v) + b"\xff"), r.d)
                                            if r.d[m.start() + 3 * dz:m.start() + 3 * dz + 7] in (A.enc("Lizard") + b"\xff", A.enc("LIZARD") + b"\xff")])
    # sprites: {LZ77 data, 0x800, species} sheets for species 0, 1, 2... (two of them: the front pictures, of two frames
    # (0x1000 bytes), and the back ones), the palettes {LZ77 data, species} and the shiny ones (tags from 500 or 5000)
    sheets = [m.start() for m in re.finditer(rb"...[\x08\x09]\x00\x08\x00\x00...[\x08\x09]\x00\x08\x01\x00", r.d, re.S) if m.start() % 4 == 0]
    # (vanilla Emerald's third, gMonStillFrontPicTable, of one frame, is the one the code points to least)
    mons = [o for o in sheets if sprite_run(r, o, 0, 0x800) >= r.nspecies - 1]
    frames = lambda o: r.u32(r.ptr(o + 8)) >> 8
    at["front_pics"] = max(mons, key=lambda o: (frames(o), len(refs(r, o))))
    at["back_pics"] = max((o for o in mons if o != at["front_pics"] and frames(o) == 0x800), key=lambda o: len(refs(r, o)))
    pals = [m.start() for m in re.finditer(rb"...[\x08\x09]\x00\x00..", r.d, re.S) if m.start() % 4 == 0 and r.d[r.ptr(m.start()) or 0] == 0x10]
    at["palettes"] = one("palettes", [o for o in pals if sprite_run(r, o, 0) >= r.nspecies - 1])
    at["shiny_palettes"] = one("shiny_palettes", [o for t in (500, 5000) for o in aligned(r, struct.pack("<H", t))
                                                  if r.ptr(o - 4) is not None and sprite_run(r, o - 4, t) >= r.nspecies - 1])
    at["shiny_palettes"] -= 4
    # trainer pictures: a sheet table of fewer pictures with their palettes right after it
    pics = [(sprite_run(r, o, 0, 0x800), o) for o in sheets if o not in mons]
    pics = [(k, o) for k, o in pics if sprite_run(r, o + 8 * k, 0) >= k]
    if pics:
        k, at["trainer_pics"] = max(pics)
        at["trainer_pals"] = at["trainer_pics"] + 8 * k
    # the world: map groups, wild headers, metatile behaviours' flags, region map names, trainers and their classes
    at["map_groups"] = A.find_map_groups(r)
    at["wild"], size, _ = X.find_wild(r)
    assert size == 20, f"wild headers of {size} bytes: Emerald's 20 only"
    at["tile_flags"] = X.find_tile_flags(r)
    at["region_map"], n = X.find_region_map(r)
    # map section names: every entry, across one with no name (Extended Cut's 0xEE, between Johto's places)
    r.place = {s: X.tidy_name(r.text(r.ptr(at["region_map"] + 8 * s + 4), 40)) for s in range(n) if r.ptr(at["region_map"] + 8 * s + 4) is not None}
    found = A.find_trainers(r)
    assert found, "no trainers"
    at["trainers"], at["trainer_count"] = found
    if "trainers" in L:  # the hack's party members: import_romatlas.Rom.trainer_info() by the layout, from trainer 0's name
        r.layout = dict(L["trainers"])
        at["trainers"] += 4
    cls = A.name_list(r, "HIKER", "TEAM AQUA")
    if cls:
        at["trainer_class_names"] = {k: X.tidy_name(v) for k, v in cls.items()}
    # the new game's first map: WarpToTruck's SetWarpDestination(group, num, ...): push {lr}; sub sp, #4; movs r3, #1; negs
    # r3, r3; str r3, [sp]; movs r0, #group; movs r1, #num; adds r2, r3, #0; bl; bl; add sp, #4; pop {r0}; bx r0 (Emerald's
    # InsideOfTruck, 25.40; Extended Cut's 34.40)
    pat = rb"\x00\xb5\x81\xb0\x01\x23\x5b\x42\x00\x93(.)\x20(.)\x21\x1a\x1c.[\xf0-\xf7].[\xf8-\xff].[\xf0-\xf7].[\xf8-\xff]\x01\xb0\x01\xbc\x00\x47"
    r.start = one("WarpToTruck", [m.group(1)[0] << 8 | m.group(2)[0] for m in re.finditer(pat, r.d, re.S)])
    r.start = (r.start >> 8, r.start & 0xFF)
    for k, v in at.items() if not L.get("vanilla") else ():  # (import_frrom.build() prints them)
        print(f"  {k:20s} {v + 0x08000000:#09x}" if isinstance(v, int) and k != "trainer_count" else f"  {k:20s} {v if isinstance(v, int) else len(v)}")
    print(f"  {r.nspecies - 1} species, {r.nmoves - 1} moves, {r.nabilities - 1} abilities")


def find_teach_bits(r):
    """Emerald's TM and tutor tables: gTMHMLearnsets (8 bytes of flags a species, entry 0 empty; Bulbasaur's and Ivysaur's
    as vanilla Emerald has them, else the run of entries with flags only for the 58 TMs and HMs in which Bulbasaur's are
    Ivysaur's and Ivysaur's Venusaur's), gTutorMoves (Mega Punch, Swords Dance... 30 moves) and sTutorLearnsets right
    after it (4 bytes a species; 8 with more than 32 tutors)."""
    at = r.at
    v = F.Rom(os.path.join(F.ROMS, "emerald.gba"))
    bulba = v.d[v.at["tm_compat"] + 8:v.at["tm_compat"] + 24]
    cands = [o - 8 for o in aligned(r, bulba) if not any(r.d[o - 8:o])]
    if not cands:
        q = lambda o: int.from_bytes(r.d[o:o + 8], "little")
        for o in range(0, len(r.d) - 8 * r.nspecies, 4):
            if r.d[o + 8] and not any(r.d[o:o + 8]) and q(o + 8) & ~q(o + 16) == 0 and q(o + 16) & ~q(o + 24) == 0 \
                    and all(q(o + 8 * k) >> 58 == 0 for k in range(1, r.nspecies)) and bin(q(o + 8)).count("1") >= 8:
                cands.append(o)
    at["tm_compat"] = one("tm_compat", cands)
    tut = aligned(r, struct.pack("<15H", 5, 14, 25, 34, 38, 68, 69, 102, 118, 135, 138, 86, 153, 157, 164), 2)
    at["tutor_moves"] = one("tutor_moves", tut)
    n = 0  # as many as come before the zeros padding it (a hack's more: Extended Cut's 33), 2, 4 or 8 bytes of flags a species
    while r.u16(at["tutor_moves"] + 2 * n):
        n += 1
    size = 2 if n <= 16 else 4 if n <= 32 else 8
    at["tutor_compat"] = at["tutor_moves"] + 2 * n + (-(at["tutor_moves"] + 2 * n)) % min(size, 4)
    assert not any(r.d[at["tutor_compat"]:at["tutor_compat"] + size]) and any(r.d[at["tutor_compat"] + size:at["tutor_compat"] + 2 * size]), "no tutor learnsets"
    r.TUTORS = (n, size)


def pokedex(r):
    """DX, MV, EDGES, SPR, IM, PL, ITEMS, ITIMG; name_of {species: name}, ikey {item: ITEMS entry}, place {mapsec: name}."""
    at, L = r.at, r.L
    type_of = lambda i: "fairy" if i == r.fairy else F.TYPES[i] if i < len(F.TYPES) else r.name(at["type_names"] + 7 * i, 7).lower()
    place = r.place

    # ---------- moves ----------
    MV, (po, pz) = {}, L["power"]
    for i in range(1, r.nmoves):
        o, n = at["moves"] + L["move"] * i, r.name(at["move_names"] + L["mlen"] * i, L["mlen"])
        if n in ("-", ""):
            continue
        power, chance, t = r.u16(o + po) if pz == 2 else r.d[o + po], r.d[o + L["chance"]], type_of(r.d[o + L["type"]])
        MV[f"m{i}"] = {"n": n, "t": t, "k": "pso"[r.d[o + L["split"]]] if r.d[o + L["split"]] < 3 else "o",
                       "p": "—" if power <= 1 else str(power), "a": "—" if r.d[o + L["acc"]] == 0 else str(r.d[o + L["acc"]]),
                       "pp": r.d[o + L["pp"]], "d": r.text(r.ptr(at["move_descs"] + 4 * (i - 1))),
                       "x": f"{chance}% chance of the extra effect." if chance and chance < 100 else ""}
    ab_name = {i: r.name(at["ability_names"] + L["alen"] * i, L["alen"]) for i in range(r.nabilities)}
    ab_desc = {i: r.text(r.ptr(at["ability_descs"] + 4 * i)) for i in range(r.nabilities)}

    # ---------- items ----------
    it0, nitems = at["items"], r.nitems
    tm_moves = [r.u16(at["tm_moves"] + 2 * i) for i in range(L["ntm"] + 8)]
    item_name = {i: r.name(it0 + 44 * i, 14) for i in range(1, nitems)}
    # each pocket number's category (F.ITCATS), by items known to be in each
    known = {"Poké Ball": 2, "Great Ball": 2, "Potion": 0, "Antidote": 0, "Oran Berry": 4, "Pecha Berry": 4, "TM01": 3, "TM02": 3,
             "Mach Bike": 1, "Acro Bike": 1, "Town Map": 1}
    votes = {}
    for i, n in item_name.items():
        if n in known:
            votes.setdefault(r.d[it0 + 44 * i + 26], []).append(known[n])
    cat_of = {p: max(set(v), key=v.count) for p, v in votes.items()}
    ITEMS, ITIMG, ikey, icon_of, tm_of = [], [], {}, {}, {}
    for i, n in item_name.items():
        o = it0 + 44 * i
        if n in ("????????", "") or n.startswith("?"):
            continue
        tm, mv_key = re.fullmatch(r"(TM|HM)(\d+)", n), None
        if tm:
            mv = tm_moves[int(tm.group(2)) - 1 + (L["ntm"] if tm.group(1) == "HM" else 0)]
            if not mv:  # a TM slot the hack leaves unused (Run and Bun's TM51 to TM100)
                continue
            mv_key, n = f"m{mv}", f"{n} {MV[f'm{mv}']['n']}"
            tm_of[mv] = n.split()[0]
        it = {"k": F.key_of(n.split()[0] if tm else n), "n": n, "c": cat_of.get(r.d[o + 26], 0),
              "d": r.text(r.ptr(o + 20)) if r.ptr(o + 20) else "", "loc": []}
        if any(x["k"] == it["k"] for x in ITEMS):
            it["k"] += f"-{i}"
        if r.u16(o + 16):
            it["pr"] = r.u16(o + 16)
        if mv_key:
            it["mv"] = mv_key
        ic, pal = r.ptr(at["item_icons"] + 8 * i), r.ptr(at["item_icons"] + 8 * i + 4)
        if ic is not None and pal is not None and r.d[ic] == 0x10 and r.d[pal] == 0x10:
            if (ic, pal) not in icon_of:
                icon_of[(ic, pal)] = len(ITIMG)
                ITIMG.append(base64.b64encode(F.png(24, 24, F.tiled(r.lz77(ic), 3, 3), r.colors(pal, compressed=True))).decode())
            it["im"] = icon_of[(ic, pal)]
        ITEMS.append(it)
        ikey[i] = it
    print(f"  {len(ITEMS)} items, {len(tm_of)} TMs and HMs, pockets {cat_of}")

    # ---------- Pokédex ----------
    si, S, dexnum = at["species_info"], L["species"], at["dex_num"]
    nevo, zevo = L["evo"]
    evo_entries = lambda sp: [(r.u16(q), r.u16(q + 2), r.u16(q + 4)) for q in range(at["evolutions"] + nevo * zevo * sp,
                                                                                    at["evolutions"] + nevo * zevo * (sp + 1), zevo) if r.u16(q)]
    abilities_of = lambda sp: [r.u16(si + S * sp + a) for a in L["abilities"]]
    species, seen_data, alias, flags_of = [], {}, {}, {}
    for sp in range(1, r.nspecies):
        o = si + S * sp
        n, no = r.name(at["species_names"] + L["nlen"] * sp, L["nlen"]), r.u16(dexnum + 2 * (sp - 1))
        if n in ("", "-", "?") or n.startswith("?") or not any(r.d[o:o + 6]) or r.ptr(at["palettes"] + 8 * sp) is None:
            continue
        fl = r.u16(o + L["flags"])
        flags_of[sp] = {f for bit, f in L["flag_bits"].items() if fl & bit}
        # a cosmetic form (Unown's letters, Vivillon's patterns): the same stats, types and abilities as one before it
        sig = (no, n, r.d[o:o + 8], tuple(abilities_of(sp)))
        if sig in seen_data:
            alias[sp] = seen_data[sig]
            continue
        seen_data[sig] = sp
        species.append((sp, no, n))
    # forms an item, a move or a battle makes (from the evolution table's form methods): Mega, Primal
    forms = L["forms"]
    form_of, form_edges = {}, []
    for sp, _, _ in species:
        for how, prm, to in evo_entries(sp):
            if how in forms:
                kind = forms[how]
                form_of[to] = (kind, item_name.get(prm, "") if kind != "mega-move" else "")
                text = {"mega": f"Mega Evolution, holding {item_name.get(prm, prm)}", "primal": f"Primal Reversion, holding {item_name.get(prm, prm)}",
                        "mega-move": f"Mega Evolution, knowing {MV.get(f'm{prm}', {}).get('n', prm)}"}[kind]
                form_edges.append((sp, to, text))
    egg_moves, p = {}, at["egg_moves"]
    while r.u16(p) != 0xFFFF:
        v = r.u16(p)
        if v > 20000:
            cur = egg_moves.setdefault(v - 20000, [])
        else:
            cur.append(f"m{v}")
        p += 2
    dz, catlen, dh, dw, dtx = L["dex"]
    ndex = F.count_names(r, at["dex_entries"], catlen, dz) - 1
    prefix = [("mega", "Mega"), ("primal", "Primal"), ("alolan", "Alolan"), ("galarian", "Galarian"), ("hisuian", "Hisuian")]
    DX, SPR, IM, PL, key, name_of, used, first = [], {}, [], [], {}, {}, set(), {}
    for sp, no, n in species:
        o = si + S * sp
        b = r.d[o:o + S]
        types = "/".join(type_of(x).title() for x in dict.fromkeys((b[L["types"][0]], b[L["types"][1]])))
        orig, fl = n, flags_of[sp] | ({form_of[sp][0].replace("mega-move", "mega")} if sp in form_of else set())
        pre = next((p for f, p in prefix if f in fl), None)
        if pre:
            xy = re.search(r"[\sa-z]([XY])$", form_of.get(sp, ("", ""))[1])  # Charizardite X, CharizarditeX
            n = f"{pre} {n}" + (f" {xy.group(1)}" if xy else "")
        elif (no, n) in first:  # another form under its species' name: by its types, else numbered
            n = f"{n} ({types})" if f"{n} ({types})" not in used and types != first[(no, n)] else \
                next(f"{n} (Form {j})" for j in range(2, 99) if f"{n} (Form {j})" not in used)
        if n in used:
            n = next(f"{n} (Form {j})" for j in range(2, 99) if f"{n} (Form {j})" not in used)
        first.setdefault((no, orig), types)
        used.add(n)
        k = F.key_of(n)
        key[sp], name_of[sp] = k, n
        ev = r.u16(o + L["ev"])
        abilities = []
        for j, a in enumerate(abilities_of(sp)):
            if a and a in ab_name and ab_name[a] not in [x[0] for x in abilities]:
                abilities.append([ab_name[a], ab_desc[a], 1 if j == 2 else 0])
        g = b[L["gender"]]
        e = {"k": k, "n": n, "no": no, "rn": 0, "mg": 1 if fl & {"mega", "primal"} else 0, "tg": "",
             "s": [b[0], b[1], b[2], b[4], b[5], b[3]], "ev": [(ev >> s) & 3 for s in (0, 2, 4, 8, 10, 6)],
             "t": list(dict.fromkeys(type_of(x) for x in (b[L["types"][0]], b[L["types"][1]]))), "ab": abilities,
             "g": {"none": True} if g == 255 else {"f": {0: 0, 31: 12.5, 63: 25, 127: 50, 191: 75, 254: 100}.get(g, round(g * 100 / 255, 1))},
             "eg": list(dict.fromkeys(F.EGG_GROUPS[b[x]] for x in L["eggs"] if 0 < b[x] < len(F.EGG_GROUPS))),
             "cy": b[L["cycles"]], "fr": b[L["friend"]], "ex": r.u16(o + L["exp"]), "ca": b[L["catch"]],
             "gr": F.GROWTH[b[L["growth"]]] if b[L["growth"]] < len(F.GROWTH) else "",
             "co": F.COLORS[b[L["color"]] & 0x7F] if (b[L["color"]] & 0x7F) < 10 else ""}
        d = at["dex_entries"] + dz * no if 0 < no <= ndex else None
        if d is not None:
            e.update({"cat": r.name(d, catlen), "h": r.u16(d + dh), "w": r.u16(d + dw), "tx": r.text(r.ptr(d + dtx)) if r.ptr(d + dtx) else ""})
        lv, p = [], r.ptr(at["learnsets"] + 4 * sp)
        while p is not None and r.u16(p) != 0xFFFF and len(lv) < 128:
            if f"m{r.u16(p)}" in MV:
                lv.append([r.u16(p + 2), f"m{r.u16(p)}"])
            p += 4
        e["lv"] = lv
        teach, p = [], r.ptr(at["teach"] + 4 * sp)
        while p is not None and r.u16(p) not in (0, 0xFFFF) and len(teach) < 512:
            teach.append(r.u16(p))
            p += 2
        teach = list(dict.fromkeys(teach))
        e["tm"] = [[t, f"m{m}"] for t, m in sorted(((tm_of[m], m) for m in teach if m in tm_of), key=lambda x: (x[0][:2] == "HM", x[0]))]
        e["tu"] = [f"m{m}" for m in teach if m not in tm_of and f"m{m}" in MV]
        e["eggm"] = egg_moves.get(sp, [])
        common, rare = (r.u16(o + x) for x in L["items"])
        if common and common == rare and common in item_name:
            e["hi"] = [[item_name[common], 100, ""]]
        elif common or rare:
            e["hi"] = [[item_name[x], pct, ""] for x, pct in ((common, 50), (rare, 5)) if x in item_name]
        DX.append(e)
        pal = r.colors(r.ptr(at["palettes"] + 8 * sp), compressed=True)
        shiny = r.colors(r.ptr(at["shiny_palettes"] + 8 * sp), compressed=True)
        SPR[k] = [len(IM), len(IM) + 1, len(PL)]
        for t in ("front_pics", "back_pics"):
            pic = r.ptr(at[t] + 8 * sp)
            if pic is None or r.d[pic] != 0x10:
                print(f"  {n}: {t[:-5]} picture isn't LZ77, left empty")
                IM.append(base64.b64encode(F.png(64, 64, [0] * 4096, pal)).decode())
                continue
            IM.append(base64.b64encode(F.png(64, 64, F.tiled(r.lz77(pic)[:0x800], 8, 8), pal)).decode())
        PL.append(b"".join(pal).hex() + "|" + b"".join(shiny).hex())
    DX.sort(key=lambda e: (e["no"] == 0, e["no"]))
    for sp, base in alias.items():  # a cosmetic form in a wild table or a party: as its species
        if base in name_of:
            key[sp], name_of[sp] = key[base], name_of[base]
    print(f"  {len(DX)} Pokémon (of {r.nspecies - 1} species slots, {len(alias)} cosmetic forms as their species)")

    # ---------- evolutions ----------
    EDGES, evos = [], L["evos"]
    for sp, _, _ in species:
        for how, prm, to in evo_entries(sp):
            if how in forms or to not in key or how >= len(evos) or (to in alias and key[to] == key[sp]):
                if how not in forms and to in key and how >= len(evos):
                    EDGES.append({"a": key[sp], "b": key[to], "t": f"Evolution method {how} ({prm})", "mg": 0})
                continue
            f = dict(p=prm, item=item_name.get(prm, prm), move=MV.get(f"m{prm}", {}).get("n", prm), species=name_of.get(prm, prm),
                     type=type_of(prm).title() if prm < 32 else prm, mapsec=place.get(prm, prm), nature=X.NATURES[prm] if prm < 25 else prm)
            EDGES.append({"a": key[sp], "b": key[to], "t": evos[how].format(**f), "mg": 0})
    for sp, to, text in form_edges:
        if sp in key and to in key:
            EDGES.append({"a": key[sp], "b": key[to], "t": text, "mg": 1})
    return {"DX": DX, "MV": MV, "EDGES": EDGES, "SPR": SPR, "IM": IM, "PL": PL, "ITEMS": ITEMS, "ITIMG": ITIMG}, name_of, ikey, place


def main(args):
    if len(args) != 1 or args[0] not in HACKS:
        sys.exit(__doc__)
    hack = HACKS[args[0]]
    path = os.path.join(F.ROMS, args[0] + ".gba")
    sha = hashlib.sha1(open(path, "rb").read()).hexdigest()
    if sha != hack["sha1"]:
        print(f"warning: {path} is not the ROM this was checked against (SHA-1 {sha})")
    r = Rom(path, hack)
    print(f"{path}: {r.d[0xA0:0xAC].decode('ascii', 'replace').strip(chr(0))}, a pokeemerald build")
    find_tables(r)
    if r.L.get("vanilla"):
        c = F.build(r, connected_first=True, kanto=hack.get("region", hack["name"]), regions=hack.get("regions"))
    else:
        c, name_of, ikey, place = pokedex(r)
        c.update(F.world(r, place, name_of, ikey, connected_first=True, kanto=hack.get("region", hack["name"]), regions=hack.get("regions")))
    c.update({"NAMEKEY": {e["n"]: e["k"] for e in c["DX"]}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in c["DX"]},
              "ITCATS": F.ITCATS, "KINDL": F.KINDL, "METHODS": F.METHODS, "DAYPARTS": [], "REGION": ""})
    globals()["check_" + args[0]](c)
    c.update({"HACKNAME": hack["name"], "CREDIT": hack["credit"], "PACKDATE": hack["date"], "PACKREV": hack.get("rev", 0)})
    import_romdocs.import_guide(hack["slug"], {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {sum(len(a['rows']) for a in c['DATA'])} encounter tables, "
          f"{len(c['ITEMS'])} items ({locs} with places), {len(c['SPR'])} sprite sets, {len(c['ITIMG'])} item icons, "
          f"{len(c['EDGES'])} evolutions")


def check_emeraldextendedcut(c):
    """Emerald Extended Cut: Emerald's 386 with its own maps: the truck at 34.40, Hoenn, Kanto, the Sevii Islands and
    Johto, 33 tutors, 4 items past Emerald's. Facts read by hand from the ROM (offsets as find_tables() prints them); its
    tables found on vanilla Emerald give vanilla's addresses."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == 386 and c["start"] == (34, 40) and dx["treecko"]["no"] == 252 and dx["treecko"]["cat"] == "Wood Gecko"
    assert dx["bulbasaur"]["lv"][:2] == [[1, "m33"], [4, "m45"]] and "m338" in dx["venusaur"]["tu"]  # Frenzy Plant, tutor 31
    assert {"Emerald", "Gs Ball", "Wish Star", "Giant Hook"} <= {i["n"] for i in c["ITEMS"]}
    r101 = next(a for a in c["DATA"] if a["name"] == "Route 101")["rows"][0]
    assert r101["d"][:2] == [["Wurmple", 45, "L2-3"], ["Poochyena", 45, "L2-3"]], r101
    ad = c["ATLASDATA"]
    party = {p[3]: ad["trainers"][p[6]] for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"}
    assert party["Leader Roxanne"]["mons"] == [["Geodude", 15], ["Larvitar", 16], ["Nosepass", 17]] and party["Leader Roxanne"]["pic"] is not None
    assert party["Leader Falkner"]["mons"][0] == ["Doduo", 36] and "Leader Brock" in party
    assert {m.get("region") for m in ad["maps"]} >= {"Hoenn", "Johto", "Kanto", "Sevii Islands"}
    assert {"Littleroot Town", "Newbark Town", "Pallet Town", "Crossgate Town"} <= {m["name"] for m in ad["maps"]}
    print("  Emerald Extended Cut checks passed")


def check_runandbun(c):
    """Run and Bun: facts read by hand from the ROM (offsets as find_tables() prints them)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    b = dx["bulbasaur"]
    assert b["s"] == [45, 49, 49, 65, 65, 45] and b["t"] == ["grass", "poison"] and b["ex"] == 64
    assert [a[0] for a in b["ab"]] == ["Overgrow", "Chlorophyll"] and b["ab"][1][2] == 1, b["ab"]
    assert b["lv"][:2] == [[1, "m33"], [1, "m45"]] and b["cat"] == "Seed"
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("venusaur", "mega-venusaur")] == "Mega Evolution, holding Venusaurite"
    assert edges[("kyogre", "primal-kyogre")].startswith("Primal Reversion") and not any("method" in t for t in edges.values())
    assert dx["hisuian-samurott"]["t"] == ["water", "dark"] and dx["alolan-rattata"]["no"] == 19 and not any(any(e["ev"]) for e in c["DX"])
    assert {"TM01 Struggle Bug", "HM08 Dive"} <= {i["n"] for i in c["ITEMS"]} and not any(i["n"].startswith("TM51") for i in c["ITEMS"])
    r101 = next(a for a in c["DATA"] if a["name"] == "Route 101")["rows"][0]
    assert r101["m"] == "Walk" and r101["d"][:2] == [["Bunnelby", 30, "L2-3"], ["Lillipup", 20, "L2-3"]], r101
    ad = c["ATLASDATA"]
    party = {p[3]: ad["trainers"][p[6]] for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"}
    assert party["Youngster Calvin"]["mons"] == [["Poochyena", 5], ["Lillipup", 6], ["Rookidee", 6]]
    assert party["Leader Roxanne"]["mons"][0] == ["Bisharp", 23] and party["Leader Roxanne"]["pic"] is not None
    assert {"Littleroot Town", "Route 101", "Rustboro City", "Ever Grande City"} <= {m["name"] for m in ad["maps"]}
    print("  Run and Bun checks passed")


if __name__ == "__main__":
    main(sys.argv[1:])
